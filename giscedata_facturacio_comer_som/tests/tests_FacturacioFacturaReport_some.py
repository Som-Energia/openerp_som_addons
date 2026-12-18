# -*- coding: utf-8 -*-
from __future__ import absolute_import

import mock
import os
from destral import testing
from destral.transaction import Transaction
from mako.lookup import TemplateLookup
from mako.template import Template
from yamlns import namespace as ns
from yamlns.testutils import assertNsEqual
from datetime import datetime, timedelta
from decimal import Decimal
from .. import giscedata_facturacio_report


class Tests_FacturacioFacturaReport_base(testing.OOTestCase):
    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user

        self.r_obj = self.model("giscedata.facturacio.factura.report")
        self.factura_obj = self.model("giscedata.facturacio.factura")
        self.polissa_obj = self.model("giscedata.polissa")
        self.partner_obj = self.model("res.partner")
        self.par_add_obj = self.model("res.partner.address")
        self.linia_f_obj = self.model("giscedata.facturacio.factura.linia")
        self.partner_bank_obj = self.model("res.partner.bank")
        self.payment_type_obj = self.model("payment.type")

    def tearDown(self):
        self.txn.stop()

    def model(self, model_name):
        return self.openerp.pool.get(model_name)

    def get_fixture(self, model, reference):
        imd_obj = self.model("ir.model.data")
        return imd_obj.get_object_reference(self.txn.cursor, self.txn.user, model, reference)[1]

    def bf(self, f_id):
        return self.factura_obj.browse(self.cursor, self.uid, f_id)

    def bfp(self, f_id):
        fac = self.factura_obj.browse(self.cursor, self.uid, f_id)
        pol = self.polissa_obj.browse(self.cursor, self.uid, fac.polissa_id.id)
        return {"fact": fac, "pol": pol}

    def setup_langs(self):
        lang_obj = self.model("res.lang")
        lang_obj.create(self.cursor, self.uid, {"name": "cas", "code": "es_ES"})
        lang_obj.create(self.cursor, self.uid, {"name": "cat", "code": "ca_ES"})

    def assertYamlfy(self, result):
        self.assertTrue(len(list((ns.loads(ns(result).dump()).keys()))) >= 0)


class Tests_FacturacioFacturaReport_social_tariff(Tests_FacturacioFacturaReport_base):
    phrase = u"Preu energia amb descompte social aplicat [€/kWh]"

    def setUp(self):
        super(Tests_FacturacioFacturaReport_social_tariff, self).setUp()
        self.fact = self.bf(self.get_fixture("giscedata_facturacio", "factura_0001"))
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid
        self.mapping = self.polissa_obj.mapping_tarifa_social(self.cursor, self.uid)
        self.ordinary_id = self.get_fixture(
            "som_indexada", "pricelist_periodes_20td_peninsula")
        self.social_id = self.get_fixture("som_tarifa_social", "tarifa_20TD_SOM_SOCIAL")
        self.company_category = self.get_fixture("som_polissa", "categ_tarifa_empresa")
        self.social_category = self.get_fixture("som_tarifa_social", "categ_tarifa_social")
        self.date_context = {"date": self.fact.data_final}

    @mock.patch.object(giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
                       "get_atr_price", return_value=0.1)
    def test_social_component_data_uses_historical_detector(self, atr_price):
        # This legacy invoice has no period-formatted meter readings.
        self.r_obj.readings_cache[self.fact.id] = [{} for unused in range(19)]
        self.addCleanup(self.r_obj.del_readings_data, self.fact)
        self.linia_f_obj.write(
            self.cursor, self.uid, [line.id for line in self.fact.linies_energia], {
                "name": "P1", "data_desde": self.fact.data_inici,
                "data_fins": self.fact.data_final,
            })
        historical = self.historical_policy(self.social_id, self.ordinary_id)
        mod_ids = self.polissa_obj._get_modcon_date(
            self.cursor, self.uid, historical.id, self.fact.data_final)
        results = []
        for price, expected in [(self.social_id, True), (self.ordinary_id, False)]:
            self.model("giscedata.polissa.modcontractual").write(
                self.cursor, self.uid, mod_ids, {"llista_preu": price})
            pol = self.polissa_obj.browse(
                self.cursor, self.uid, historical.id, context=self.date_context)
            summary = self.r_obj.get_component_invoice_summary_td_data(self.fact, pol)
            energy = self.r_obj.get_sub_component_invoice_details_td_energy_data(
                self.fact, pol, {})
            flags = self.r_obj.get_component_flags_data(self.fact, pol)
            self.assertEqual(summary["is_social_tariff"], expected)
            self.assertEqual(energy["is_social_tariff"], expected)
            self.assertEqual(flags["is_social_tariff"], expected)
            self.assertEqual(summary["total_energy"], 28.0)
            self.assertTrue(energy["energy_lines_data"])
            del summary["is_social_tariff"]
            del energy["is_social_tariff"]
            results.append((summary, energy))
        self.assertEqual(results[0], results[1])

    def render_component(self, name, **kwargs):
        path = os.path.join(os.path.dirname(__file__), "..", "report", "components", name)
        translate = kwargs.pop("translate", lambda text: text)
        format_lang = kwargs.pop("format_lang", lambda value, **kw: (
            format(value, "f") if isinstance(value, Decimal) else str(value)))
        addons = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        lookup = TemplateLookup(directories=[path, addons])
        return lookup.get_template(name + ".mako").render(
            _=translate, formatLang=format_lang,
            addons_path="/addons", **kwargs)

    def test_social_catalogs_and_spanish_energy_render(self):
        from babel.messages.pofile import read_po
        path = os.path.join(os.path.dirname(__file__), "..", "i18n")
        with open(os.path.join(path, "giscedata_facturacio_comer_som.pot"), "rb") as source:
            pot = read_po(source)
        with open(os.path.join(path, "es_ES.po"), "rb") as source:
            spanish = read_po(source)
        self.assertIn(self.phrase, pot)
        translation = u"Precio de la energía con descuento social aplicado [€/kWh]"
        self.assertEqual(spanish[self.phrase].string, translation)
        line = ns(origin="real", date_from="01/01/2026", date_to="31/01/2026",
                  total=28, P1=dict(quantity=140, price_unit_multi=0.2, price_subtotal=28))
        data = ns(auvi_energy_lines_data=[], energy_lines_data=[line],
                  showing_periods=["P1"], header_multi=3, iva_column=False,
                  indexed=False, mag_line_data=False, adjustment_services=False,
                  is_social_tariff=True)
        result = self.render_component(
            "invoice_details_td_energy", id=data,
            translate=lambda text: translation if text == self.phrase else text)
        self.assertIn(translation, result)
        self.assertNotIn(self.phrase, result)

    def test_summary_social_and_ordinary_and_cached_payload(self):
        data = ns(total_power=12, total_energy=28, has_exces_potencia=False,
                  has_autoconsum=False, inductive_is_visible=False,
                  capacitive_is_visible=False, total_bosocial2023=0, iese=1,
                  total_rent=2, total_boe17_2021=0, total_altres=0,
                  total_bosocial=0, impostos={}, has_flux_solar_discount=False,
                  donatiu=0, total_amount=43)
        for social in [None, False, True]:
            if social is not None:
                data.is_social_tariff = social
            result = self.render_component("invoice_summary_td", invs=data)
            label = (u"Electricitat utilitzada amb descompte social aplicat"
                     if social else u"Electricitat utilitzada")
            self.assertIn(label + u"</td>", result)
            self.assertIn("28 &euro;", result)
            self.assertIn("43 &euro;", result)

    def test_summary_social_spanish_catalog_and_render(self):
        from babel.messages.pofile import read_po
        path = os.path.join(os.path.dirname(__file__), "..", "i18n")
        with open(os.path.join(path, "giscedata_facturacio_comer_som.pot"), "rb") as source:
            pot = read_po(source)
        with open(os.path.join(path, "es_ES.po"), "rb") as source:
            spanish = read_po(source)
        phrase = u"Electricitat utilitzada amb descompte social aplicat"
        translation = u"Electricidad utilizada con descuento social aplicado"
        self.assertIn(phrase, pot)
        self.assertEqual(spanish[phrase].string, translation)
        data = ns(total_power=12, total_energy=28, has_exces_potencia=False,
                  has_autoconsum=False, inductive_is_visible=False,
                  capacitive_is_visible=False, total_bosocial2023=0, iese=1,
                  total_rent=2, total_boe17_2021=0, total_altres=0,
                  total_bosocial=0, impostos={}, has_flux_solar_discount=False,
                  donatiu=0, total_amount=43, is_social_tariff=True)
        result = self.render_component(
            "invoice_summary_td", invs=data,
            translate=lambda text: spanish[text].string if text in spanish else text)
        self.assertIn(translation + u"</td>", result)
        self.assertIn("28 &euro;", result)
        self.assertIn("43 &euro;", result)

    def test_energy_social_period_indexed_and_cached_payload(self):
        line = ns(origin="real", date_from="01/01/2026", date_to="31/01/2026",
                  total=28, P1=dict(quantity=140, price_unit_multi=0.2, price_subtotal=28))
        for indexed in [False, True]:
            for social in [None, False, True]:
                data = ns(auvi_energy_lines_data=[line], energy_lines_data=[line],
                          showing_periods=["P1"], header_multi=6, iva_column=False,
                          indexed=indexed, mag_line_data=False, adjustment_services=False)
                if social is not None:
                    data.is_social_tariff = social
                result = self.render_component("invoice_details_td_energy", id=data)
                self.assertEqual(self.phrase in result, social is True)
                if not social:
                    label = (u"Preu mitjà de l'energia" if indexed else u"Preu energia")
                    self.assertIn(label + u" [€/kWh]", result)
                self.assertIn(u"Electricitat utilitzada [kWh]", result)
                self.assertIn(u"Preu energia AV [€/kWh]", result)
                self.assertIn("140", result)
                self.assertIn("28", result)
                self.assertNotIn("*", result)

    def test_social_discount_note_known_unknown_zero_and_precision(self):
        line = ns(origin="real", date_from="01/01/2026", date_to="31/01/2026",
                  total=28, P1=dict(quantity=140, price_unit_multi=0.2, price_subtotal=28))
        for amount in [None, "0", "0.0278", "0.000000001"]:
            data = ns(auvi_energy_lines_data=[], energy_lines_data=[line],
                      showing_periods=["P1"], header_multi=3, iva_column=False,
                      indexed=False, mag_line_data=False,
                      adjustment_services=ns(total=0, iva=21, is_generation_adjustment=False),
                      is_social_tariff=True, social_discount_eur_kwh=amount)
            result = self.render_component("invoice_details_td_energy", id=data)
            self.assertEqual(result.count("<tr"), 4)
            self.assertNotIn(u"se li ha deduït", result)
            info = ns(
                has_mag=False, has_autoconsum=True, adjustment_services=ns(total=0),
                social_discount_eur_kwh=amount)
            if amount is None:
                del info["social_discount_eur_kwh"]
            result += self.render_component("invoice_details_info_td", id_info=info)
            self.assertIn(self.phrase, result)
            self.assertIn(u"Serveis d'Ajust segons preu REE", result)
            self.assertIn("(2)", result)
            if amount is None:
                self.assertNotIn("(3)", result)
                self.assertNotIn(u"se li ha deduït", result)
            else:
                self.assertIn("<sup>(3)</sup>", result)
                self.assertIn(
                    u"Al preu de l’energia reflectit en aquesta línia se li ha deduït "
                    u"el descompte social que actualment correspon a un import de "
                    + amount + u" €/kWh.", result)
                self.assertEqual(result.count("(3)"), 2)
                self.assertGreater(result.index(u"(3) Al preu"), result.index("(2)"))

    def test_social_marker_is_in_price_row_total_column(self):
        import re

        line = ns(origin="real", date_from="01/01/2026", date_to="31/01/2026",
                  total=60, iva=21,
                  P1=dict(quantity=100, price_unit_multi=0.1, price_subtotal=10),
                  P2=dict(quantity=100, price_unit_multi=0.2, price_subtotal=20),
                  P3=dict(quantity=100, price_unit_multi=0.3, price_subtotal=30))
        for iva in [False, True]:
            for social, amount in [(True, "0.0278"), (True, "0"), (True, None),
                                   (False, "0.0278"), (None, None)]:
                data = ns(auvi_energy_lines_data=[], energy_lines_data=[line],
                          showing_periods=["P1", "P2", "P3"], header_multi=3,
                          iva_column=iva, indexed=False, mag_line_data=False,
                          adjustment_services=False)
                if social is not None:
                    data.is_social_tariff = social
                    data.social_discount_eur_kwh = amount
                result = self.render_component("invoice_details_td_energy", id=data)
                rows = re.findall(r"<tr[^>]*>(.*?)</tr>", result, re.S)
                self.assertEqual(len(rows), 3)
                cells = re.findall(r"<td[^>]*>(.*?)</td>", rows[1], re.S)
                self.assertEqual(len(cells), 5 + int(iva))
                self.assertNotIn("(3)", cells[0])
                self.assertEqual([cell.strip() for cell in cells[1:4]],
                                 ["0.1", "0.2", "0.3"])
                expected = "<sup>(3)</sup>" if social and amount is not None else ""
                self.assertEqual(cells[4].strip(), expected)
                if iva:
                    self.assertEqual(cells[5].strip(), "")
                self.assertEqual(result.count("(3)"), int(bool(expected)))
                self.assertNotIn("(3)", rows[2])
                self.assertIn("60", rows[2])

    def test_social_note_catalog_and_localized_spanish_precision(self):
        from babel.messages.pofile import read_po
        path = os.path.join(os.path.dirname(__file__), "..", "i18n")
        with open(os.path.join(path, "giscedata_facturacio_comer_som.pot"), "rb") as source:
            pot = read_po(source)
        with open(os.path.join(path, "es_ES.po"), "rb") as source:
            spanish = read_po(source)
        note = (u"Al preu de l’energia reflectit en aquesta línia se li ha deduït "
                u"el descompte social que actualment correspon a un import de %s €/kWh.")
        translated = (u"Al precio de la energía reflejado en esta línea se le ha deducido "
                      u"el descuento social que actualmente corresponde a un importe "
                      u"de %s €/kWh.")
        self.assertIn(note, pot)
        self.assertEqual(spanish[note].string, translated)
        lang_obj = self.model("res.lang")
        lang_id = lang_obj.create(self.cursor, self.uid, {
            "name": "Spanish report test", "code": "es_ES",
            "decimal_point": ",", "thousands_sep": ".", "grouping": "[3,0]",
        })
        lang = lang_obj.browse(self.cursor, self.uid, lang_id)

        def format_lang(value, digits=2):
            return lang.format("%." + str(digits) + "f", value, grouping=True)

        result = self.render_component(
            "invoice_details_info_td",
            id_info=ns(has_mag=False, has_autoconsum=True, adjustment_services=ns(total=0),
                       social_discount_eur_kwh="0.000000001"),
            translate=lambda text: spanish[text].string if text in spanish else text,
            format_lang=format_lang)
        self.assertIn(translated % "0,000000001", result)
        self.assertIn("(1)", result)
        self.assertIn("(2)", result)

    def test_generic_flags_zero_to_four_order(self):
        sources = ["data:image/png;base64," + value for value in ["AA==", "AQ==", "Ag==", "Aw=="]]
        for count in range(5):
            data = ns(flag_images=[dict(src=src) for src in sources[:count]])
            result = self.render_component("flags", flags=data)
            self.assertEqual(result.count("<img "), count)
            positions = [result.index('src="' + src + '"') for src in sources[:count]]
            self.assertEqual(positions, sorted(positions))
            self.assertNotIn('src=""', result)
            self.assertNotIn('src="False"', result)

    def setup_discount_rules(self, indexed=False):
        self.price_obj = self.model("product.pricelist")
        self.version_obj = self.model("product.pricelist.version")
        self.item_obj = self.model("product.pricelist.item")
        if indexed:
            ordinary = "pricelist_indexada_20td_peninsula_2024"
            social = "tarifa_indexada_20TD_peninsula_social"
            self.ordinary_id = self.get_fixture("som_indexada", ordinary)
            self.social_id = self.get_fixture("som_tarifa_social", social)
            product_id = self.get_fixture(
                "giscedata_facturacio_indexada", "product_factor_k")
        else:
            product_id = self.get_fixture(
                "giscedata_polissa", "p1_e_tarifa_20TD_product_product")
        self.product = self.model("product.product").browse(
            self.cursor, self.uid, product_id)
        versions = self.version_obj.search(self.cursor, self.uid, [
            ("pricelist_id", "in", [self.social_id, self.ordinary_id])],
            context={"active_test": False})
        self.version_obj.unlink(self.cursor, self.uid, versions)
        self.versions = {}
        for price_id in [self.ordinary_id, self.social_id]:
            self.versions[price_id] = self.version_obj.create(self.cursor, self.uid, {
                "name": "Historical report test", "pricelist_id": price_id,
                "date_start": "2016-01-01", "date_end": "2016-12-31",
            })
        self.base_rule = self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": self.versions[self.ordinary_id],
            "product_id": product_id, "base": -3, "base_price": 0.02 if indexed else 0.2,
            "sequence": 5, "min_quantity": 1,
        })
        self.social_rule = self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": self.versions[self.social_id],
            "product_id": product_id, "base": -1,
            "base_pricelist_id": self.ordinary_id, "price_discount": -0.37,
            "sequence": 5, "min_quantity": 1,
        })
        return ns(
            llista_preu=self.price_obj.browse(self.cursor, self.uid, self.social_id),
            mode_facturacio="index" if indexed else "atr", coeficient_k=0,
            tarifa=self.model("giscedata.polissa.tarifa").browse(
                self.cursor, self.uid, self.get_fixture("giscedata_polissa", "tarifa_20TD")))

    def discount_amount(self, pol):
        return self.r_obj.get_social_discount_eur_kwh(self.fact, pol)

    def test_discount_orm_later_generic_in_both_pricelists(self):
        pol = self.setup_discount_rules()
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {
            "sequence": 21, "base_price": 0.257,
        })
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {
            "sequence": 21, "price_discount": -0.137,
        })
        for price_id in [self.social_id, self.ordinary_id]:
            self.item_obj.create(self.cursor, self.uid, {
                "price_version_id": self.versions[price_id],
                "base": -3, "base_price": 1, "sequence": 9999,
                "min_quantity": 1,
            })
        actual = self.price_obj.price_get(
            self.cursor, self.uid, [self.social_id], self.product.id, 1,
            context={"date": self.fact.data_final})[self.social_id]
        self.assertAlmostEqual(actual, 0.257 * (1 - 0.137))
        self.assertEqual(self.discount_amount(pol), "0.035209")

    def test_discount_orm_fixed_social_surcharge(self):
        pol = self.setup_discount_rules()
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {
            "sequence": 21, "base_price": 0.257,
        })
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {
            "sequence": 21, "price_discount": 0, "price_surcharge": -0.03247,
        })
        for price_id in [self.social_id, self.ordinary_id]:
            self.item_obj.create(self.cursor, self.uid, {
                "price_version_id": self.versions[price_id],
                "base": -3, "base_price": 1, "sequence": 9999,
                "min_quantity": 1,
            })
        actual = self.price_obj.price_get(
            self.cursor, self.uid, [self.social_id], self.product.id, 1,
            context={"date": self.fact.data_final})[self.social_id]
        self.assertAlmostEqual(actual, 0.22453)
        self.assertEqual(self.discount_amount(pol), "0.03247")

    def test_discount_orm_fixed_indexed_and_manual_k(self):
        pol = self.setup_discount_rules(indexed=True)
        self.assertEqual(self.discount_amount(pol), "0.0074")
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {
            "price_discount": 0, "price_surcharge": -0.003,
        })
        actual = self.price_obj.price_get(
            self.cursor, self.uid, [self.social_id], self.product.id, 1,
            context={"date": self.fact.data_final})[self.social_id]
        self.assertAlmostEqual(actual, 0.017)
        self.assertEqual(self.discount_amount(pol), "0.003")
        pol.coeficient_k = 19.31
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_fixed_surcharge_rejects_ambiguous_adjustments(self):
        pol = self.setup_discount_rules()
        for values in [
            {"price_discount": 0, "price_surcharge": 0.01},
            {"price_discount": -0.1, "price_surcharge": -0.01},
            {"price_discount": 0.1, "price_surcharge": 0},
            {"price_discount": 0, "price_surcharge": -0.3},
            {"price_discount": 0, "price_surcharge": -0.01, "price_round": 0.01},
            {"price_discount": 0, "price_surcharge": -0.01, "price_min_margin": 0.01},
            {"price_discount": 0, "price_surcharge": -0.01, "price_max_margin": 0.01},
        ]:
            self.item_obj.write(self.cursor, self.uid, self.social_rule, {
                "price_discount": 0, "price_surcharge": 0, "price_round": 0,
                "price_min_margin": 0, "price_max_margin": 0,
            })
            self.item_obj.write(self.cursor, self.uid, self.social_rule, values)
            self.assertIsNone(self.discount_amount(pol))
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {
            "price_discount": 0, "price_surcharge": -0.01,
            "price_min_margin": 0, "price_max_margin": 0,
        })
        self.assertEqual(self.discount_amount(pol), "0.01")
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {"price_surcharge": -0.01})
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_fixed_surcharge_normalizes_uom(self):
        pol = self.setup_discount_rules()
        source = self.product.uom_id
        mwh = self.model("product.uom").create(self.cursor, self.uid, {
            "name": "MWh fixed report test", "category_id": source.category_id.id,
            "factor": source.factor / 1000.0, "rounding": 0.000001,
        })
        self.model("product.product").write(
            self.cursor, self.uid, self.product.id, {"uom_id": mwh})
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {"base_price": 257})
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {
            "price_discount": 0, "price_surcharge": -32.47,
        })
        self.assertEqual(self.discount_amount(pol), "0.03247")

    def test_discount_orm_fixed_and_percentage_historical_versions(self):
        pol = self.setup_discount_rules()
        self.version_obj.write(self.cursor, self.uid, self.versions[self.social_id], {
            "date_end": "2016-06-30",
        })
        later = self.version_obj.create(self.cursor, self.uid, {
            "name": "Fixed social discount", "pricelist_id": self.social_id,
            "date_start": "2016-07-01", "date_end": "2016-12-31",
        })
        self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": later, "product_id": self.product.id, "base": -1,
            "base_pricelist_id": self.ordinary_id, "price_discount": 0,
            "price_surcharge": -0.03247, "sequence": 5, "min_quantity": 1,
        })
        for start, end, expected in [
            ("2016-05-01", "2016-05-31", "0.074"),
            ("2016-07-01", "2016-07-31", "0.03247"),
            ("2016-06-01", "2016-07-31", None),
        ]:
            fact = ns(data_inici=start, data_final=end)
            self.assertEqual(self.r_obj.get_social_discount_eur_kwh(fact, pol), expected)

    def test_discount_orm_generic_precedence_in_each_pricelist(self):
        pol = self.setup_discount_rules()
        for price_id in [self.social_id, self.ordinary_id]:
            generic = self.item_obj.create(self.cursor, self.uid, {
                "price_version_id": self.versions[price_id],
                "base": -3, "base_price": 1, "sequence": 6,
                "min_quantity": 1,
            })
            self.assertEqual(self.discount_amount(pol), "0.074")
            for sequence in [5, 1]:
                self.item_obj.write(self.cursor, self.uid, generic, {"sequence": sequence})
                self.assertIsNone(self.discount_amount(pol))
            self.item_obj.unlink(self.cursor, self.uid, generic)

    def test_discount_orm_qualified_potential_competitor_is_unknown(self):
        pol = self.setup_discount_rules()
        qualified = self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": self.versions[self.social_id],
            "product_tmpl_id": self.product.product_tmpl_id.id,
            "base": -3, "base_price": 1, "sequence": 1, "min_quantity": 1,
        })
        self.assertIsNone(self.discount_amount(pol))
        self.item_obj.write(self.cursor, self.uid, qualified, {"sequence": 6})
        self.assertEqual(self.discount_amount(pol), "0.074")

    def test_discount_orm_other_product_qualified_rule_does_not_compete(self):
        pol = self.setup_discount_rules()
        other = self.get_fixture("giscedata_facturacio_indexada", "product_factor_k")
        self.assertNotEqual(other, self.product.id)
        self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": self.versions[self.social_id],
            "product_id": other, "product_tmpl_id": self.product.product_tmpl_id.id,
            "base": -3, "base_price": 1, "sequence": 1, "min_quantity": 1,
        })
        self.assertEqual(self.discount_amount(pol), "0.074")

    def test_discount_orm_periods_uses_p1_base_and_variable_fraction(self):
        pol = self.setup_discount_rules()
        self.assertEqual(self.discount_amount(pol), "0.074")
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {"price_discount": -0.25})
        self.assertEqual(self.discount_amount(pol), "0.05")
        actual = self.price_obj.price_get(
            self.cursor, self.uid, [self.social_id], self.product.id, 1,
            context={"date": self.fact.data_final})[self.social_id]
        self.assertAlmostEqual(actual, 0.15)

    def test_discount_orm_indexed_normalizes_coefficient_not_twice(self):
        pol = self.setup_discount_rules(indexed=True)
        self.assertEqual(self.discount_amount(pol), "0.0074")
        pol.coeficient_k = 19.31
        self.assertIsNone(self.discount_amount(pol))
        pol.llista_preu = self.price_obj.browse(self.cursor, self.uid, self.ordinary_id)
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_historical_version_not_latest(self):
        pol = self.setup_discount_rules()
        future = self.version_obj.create(self.cursor, self.uid, {
            "name": "Future discount", "pricelist_id": self.social_id,
            "date_start": "2026-01-01",
        })
        self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": future, "product_id": self.product.id,
            "base": -1, "base_pricelist_id": self.ordinary_id,
            "price_discount": -0.9, "sequence": 1, "min_quantity": 1,
        })
        self.assertEqual(self.discount_amount(pol), "0.074")

    def test_discount_orm_validates_ordinary_base_pricelist_chain(self):
        pol = self.setup_discount_rules()
        currency = pol.llista_preu.currency_id.id
        third = self.price_obj.create(self.cursor, self.uid, {
            "name": "Report literal base", "type": "sale", "currency_id": currency,
        })
        version = self.version_obj.create(self.cursor, self.uid, {
            "name": "Historical base", "pricelist_id": third,
            "date_start": "2016-01-01", "date_end": "2016-12-31",
        })
        self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": version, "product_id": self.product.id,
            "base": -3, "base_price": 0.2, "sequence": 1, "min_quantity": 1,
        })
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {
            "base": -1, "base_pricelist_id": third,
        })
        self.assertEqual(self.discount_amount(pol), "0.074")

    def test_discount_orm_zero_and_small_positive_are_not_unknown(self):
        pol = self.setup_discount_rules()
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {"price_discount": 0})
        self.assertEqual(self.discount_amount(pol), "0")
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {"price_discount": -0.0001})
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {"base_price": 0.000001})
        self.assertEqual(self.discount_amount(pol), "0.0000000001")

    def test_discount_orm_unsupported_adjustments_and_absent_rule_are_unknown(self):
        pol = self.setup_discount_rules()
        for field in ["price_round", "price_surcharge", "price_min_margin", "price_max_margin"]:
            self.item_obj.write(self.cursor, self.uid, self.social_rule, {field: 0.01})
            self.assertIsNone(self.discount_amount(pol))
            self.item_obj.write(self.cursor, self.uid, self.social_rule, {field: 0})
        self.item_obj.unlink(self.cursor, self.uid, self.social_rule)
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_rule_precedence_and_ambiguous_ties(self):
        pol = self.setup_discount_rules()
        other = self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": self.versions[self.social_id],
            "product_id": self.product.id, "base": -1,
            "base_pricelist_id": self.ordinary_id, "price_discount": -0.5,
            "sequence": 10, "min_quantity": 1,
        })
        self.assertEqual(self.discount_amount(pol), "0.074")
        self.item_obj.write(self.cursor, self.uid, other, {"sequence": 5})
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_version_change_inside_invoice_is_unknown(self):
        pol = self.setup_discount_rules()
        self.version_obj.write(
            self.cursor, self.uid, self.versions[self.ordinary_id],
            {"date_end": self.fact.data_inici})
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_generic_rule_and_discounted_social_base_are_unknown(self):
        pol = self.setup_discount_rules()
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {"product_id": False})
        self.assertIsNone(self.discount_amount(pol))
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {
            "product_id": self.product.id,
            "base_pricelist_id": self.get_fixture(
                "som_tarifa_social", "tarifa_20TD_SOM_INSULAR_SOCIAL"),
        })
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_quantity_tiers_are_unknown(self):
        pol = self.setup_discount_rules()
        self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": self.versions[self.social_id],
            "product_id": self.product.id, "base": -1,
            "base_pricelist_id": self.ordinary_id, "price_discount": -0.5,
            "sequence": 1, "min_quantity": 10,
        })
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_base_chain_never_includes_another_social_price(self):
        pol = self.setup_discount_rules()
        other_social = self.get_fixture(
            "som_tarifa_social", "tarifa_20TD_SOM_INSULAR_SOCIAL")
        version = self.version_obj.create(self.cursor, self.uid, {
            "name": "Already reduced", "pricelist_id": other_social,
            "date_start": "2016-01-01", "date_end": "2016-12-31",
        })
        self.item_obj.create(self.cursor, self.uid, {
            "price_version_id": version, "product_id": self.product.id,
            "base": -3, "base_price": 0.15, "sequence": 1, "min_quantity": 1,
        })
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {
            "base": -1, "base_pricelist_id": other_social,
        })
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_periods_normalizes_engine_uom(self):
        pol = self.setup_discount_rules()
        source = self.product.uom_id
        mwh = self.model("product.uom").create(self.cursor, self.uid, {
            "name": "MWh report test", "category_id": source.category_id.id,
            "factor": source.factor / 1000.0, "rounding": 0.000001,
        })
        self.model("product.product").write(
            self.cursor, self.uid, self.product.id, {"uom_id": mwh})
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {"base_price": 200})
        self.assertEqual(self.discount_amount(pol), "0.074")
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {"base_price": 0.000001})
        self.assertEqual(self.discount_amount(pol), "0.00000000037")

    def test_discount_orm_invalid_base_and_unrelated_uom_are_unknown(self):
        pol = self.setup_discount_rules()
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {"base": -4})
        self.assertIsNone(self.discount_amount(pol))
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {
            "base": -3, "base_price": -0.2,
        })
        self.assertIsNone(self.discount_amount(pol))
        self.item_obj.write(self.cursor, self.uid, self.base_rule, {"base_price": 0.2})
        unit = self.get_fixture("product", "product_uom_unit")
        self.model("product.product").write(
            self.cursor, self.uid, self.product.id, {"uom_id": unit, "uom_po_id": unit})
        self.assertIsNone(self.discount_amount(pol))

    def test_discount_orm_known_amount_is_read_only(self):
        pol = self.setup_discount_rules()
        before = self.item_obj.read(
            self.cursor, self.uid, [self.social_rule, self.base_rule])
        invoice_before = self.factura_obj.read(self.cursor, self.uid, self.fact.id)
        self.assertEqual(self.discount_amount(pol), "0.074")
        self.assertEqual(self.item_obj.read(
            self.cursor, self.uid, [self.social_rule, self.base_rule]), before)
        self.assertEqual(self.factura_obj.read(
            self.cursor, self.uid, self.fact.id), invoice_before)

    @mock.patch.object(giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
                       "get_atr_price", return_value=0.1)
    def test_discount_orm_both_component_payloads_share_proven_amount(self, atr_price):
        pol = self.setup_discount_rules()
        pol.id = self.fact.polissa_id.id
        pol.te_autoconsum = self.fact.polissa_id.te_autoconsum
        self.r_obj.readings_cache[self.fact.id] = [{} for unused in range(19)]
        self.addCleanup(self.r_obj.del_readings_data, self.fact)
        self.linia_f_obj.write(
            self.cursor, self.uid, [line.id for line in self.fact.linies_energia], {
                "name": "P1", "data_desde": self.fact.data_inici,
                "data_fins": self.fact.data_final,
            })
        energy = self.r_obj.get_sub_component_invoice_details_td_energy_data(
            self.fact, pol, {})
        info = self.r_obj.get_component_invoice_details_info_td_data(self.fact, pol)
        self.assertEqual(energy["social_discount_eur_kwh"], "0.074")
        self.assertEqual(info["social_discount_eur_kwh"], "0.074")
        self.assertTrue(energy["energy_lines_data"])
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {
            "price_discount": 0, "price_surcharge": -0.03247,
        })
        energy = self.r_obj.get_sub_component_invoice_details_td_energy_data(
            self.fact, pol, {})
        info = self.r_obj.get_component_invoice_details_info_td_data(self.fact, pol)
        self.assertEqual(energy["social_discount_eur_kwh"], "0.03247")
        self.assertEqual(info["social_discount_eur_kwh"], "0.03247")
        self.item_obj.write(self.cursor, self.uid, self.social_rule, {"price_discount": -0.1})
        energy = self.r_obj.get_sub_component_invoice_details_td_energy_data(
            self.fact, pol, {})
        info = self.r_obj.get_component_invoice_details_info_td_data(self.fact, pol)
        self.assertIsNone(energy["social_discount_eur_kwh"])
        self.assertIsNone(info["social_discount_eur_kwh"])
        self.linia_f_obj.write(
            self.cursor, self.uid, [line.id for line in self.fact.linies_energia], {
                "name": "P1 GkWh",
            })
        info = self.r_obj.get_component_invoice_details_info_td_data(
            self.bf(self.fact.id), pol)
        self.assertIsNone(info["social_discount_eur_kwh"])

    def historical_policy(self, historical_price, current_price, categories=None):
        pol = self.fact.polissa_id
        self.polissa_obj.write(self.cursor, self.uid, [pol.id], {
            "llista_preu": current_price,
            "category_id": [(6, 0, categories or [])],
        }, context={"skip_cnt_llista_preu_compatible": True})
        self.model("giscedata.polissa.modcontractual").create(self.cursor, self.uid, {
            "polissa_id": pol.id,
            "llista_preu": historical_price,
            "tarifa": pol.tarifa.id,
            "data_inici": "2016-01-01",
            "data_final": "2016-12-31",
            "cups": pol.cups.id,
            "tipus": "mod",
            "name": "1",
            "tensio_normalitzada": 1,
            "potencia": 1,
            "tensio": 220,
            "tipus_subseccio": "00",
            "distribuidora": 1,
            "tipo_pago": 1,
            "notificacio": "titular",
            "trafo": 0.0,
            "facturacio": 2,
            "facturacio_potencia": "icp",
            "potencies_periode": "P1: 3.4 P2: 3.4",
            "titular": pol.titular.id,
            "pagador": pol.titular.id,
        })
        historical = self.polissa_obj.browse(
            self.cursor, self.uid, pol.id, context=self.date_context)
        self.assertEqual(historical.llista_preu.id, historical_price)
        current = self.polissa_obj.read(self.cursor, self.uid, pol.id, ["llista_preu"])
        self.assertEqual(current["llista_preu"][0], current_price)
        return historical

    def test_social_dependency_installs_owner_data_and_mapping(self):
        mapping = self.polissa_obj.mapping_tarifa_social(self.cursor, self.uid)
        self.assertEqual(len(mapping), 5)
        social_id = self.get_fixture("som_tarifa_social", "tarifa_20TD_SOM_SOCIAL")
        self.assertIn(social_id, mapping.values())
        category_id = self.get_fixture("som_tarifa_social", "categ_tarifa_social")
        category = self.model("giscedata.polissa.category").read(
            self.cursor, self.uid, category_id, ["code"])
        self.assertEqual(category["code"], "TARIFA_SOCIAL")

    def test_ordinary_pricelist_without_categories_is_not_social(self):
        pol = self.historical_policy(self.ordinary_id, self.ordinary_id)
        mod_id = self.polissa_obj._get_modcon_date(
            self.cursor, self.uid, pol.id, self.fact.data_final)
        self.assertEqual(len(self.mapping), 5)
        for price_id in self.mapping:
            self.model("giscedata.polissa.modcontractual").write(
                self.cursor, self.uid, [mod_id], {"llista_preu": price_id})
            historical = self.polissa_obj.browse(
                self.cursor, self.uid, pol.id, context=self.date_context)
            self.assertEqual(historical.llista_preu.id, price_id)
            self.assertIs(self.r_obj.get_is_social_tariff(self.fact, historical), False)

    def test_all_canonical_social_pricelists_qualify(self):
        references = [
            "tarifa_20TD_SOM_SOCIAL", "tarifa_20TD_SOM_INSULAR_SOCIAL",
            "tarifa_indexada_20TD_peninsula_social", "tarifa_indexada_20TD_balears_social",
            "tarifa_indexada_20TD_canaries_social",
        ]
        social_ids = [self.get_fixture("som_tarifa_social", ref) for ref in references]
        self.assertEqual(set(social_ids), set(self.mapping.values()))
        pol = self.historical_policy(self.social_id, self.ordinary_id)
        mod_id = self.polissa_obj._get_modcon_date(
            self.cursor, self.uid, pol.id, self.fact.data_final)
        for price_id in social_ids:
            self.model("giscedata.polissa.modcontractual").write(
                self.cursor, self.uid, [mod_id], {"llista_preu": price_id})
            historical = self.polissa_obj.browse(
                self.cursor, self.uid, pol.id, context=self.date_context)
            self.assertEqual(historical.llista_preu.id, price_id)
            self.assertIs(self.r_obj.get_is_social_tariff(self.fact, historical), True)

    def test_current_social_pricelist_does_not_leak_into_old_invoice(self):
        pol = self.historical_policy(self.ordinary_id, self.social_id)
        self.assertIs(self.r_obj.get_is_social_tariff(self.fact, pol), False)

    def test_current_business_categories_apply_to_historical_invoice(self):
        pol = self.historical_policy(self.ordinary_id, self.ordinary_id)
        for categories, expected in [
                ([self.company_category], False),
                ([self.social_category], False),
                ([self.company_category, self.social_category], True),
                ([], False)]:
            self.polissa_obj.write(self.cursor, self.uid, [pol.id], {
                "category_id": [(6, 0, categories)],
            })
            self.assertIs(self.r_obj.get_is_social_tariff(self.fact, pol), expected)

    def test_social_pricelist_does_not_require_business_category(self):
        pol = self.historical_policy(
            self.social_id, self.ordinary_id, [self.social_category])
        self.assertIs(self.r_obj.get_is_social_tariff(self.fact, pol), True)

    def test_missing_pricelist_does_not_qualify(self):
        pol = self.historical_policy(self.ordinary_id, self.ordinary_id)
        mod_id = self.polissa_obj._get_modcon_date(
            self.cursor, self.uid, pol.id, self.fact.data_final)
        self.model("giscedata.polissa.modcontractual").write(
            self.cursor, self.uid, [mod_id], {"llista_preu": False})
        historical = self.polissa_obj.browse(
            self.cursor, self.uid, pol.id, context=self.date_context)
        self.assertFalse(historical.llista_preu)
        self.assertIs(self.r_obj.get_is_social_tariff(self.fact, historical), False)

    def test_detector_preserves_policy_invoice_and_date_context(self):
        pol = self.historical_policy(
            self.ordinary_id, self.social_id, [self.company_category, self.social_category])
        fields = ["llista_preu", "category_id", "write_date"]
        before = self.polissa_obj.read(self.cursor, self.uid, pol.id, fields)
        invoice_fields = ["llista_preu", "data_final", "write_date"]
        invoice_before = self.factura_obj.read(
            self.cursor, self.uid, self.fact.id, invoice_fields)

        self.assertIs(self.r_obj.get_is_social_tariff(self.fact, pol), True)

        self.assertEqual(self.polissa_obj.read(self.cursor, self.uid, pol.id, fields), before)
        self.assertEqual(self.factura_obj.read(
            self.cursor, self.uid, self.fact.id, invoice_fields), invoice_before)
        self.assertEqual(self.date_context, {"date": self.fact.data_final})
        self.assertEqual(pol.llista_preu.id, self.ordinary_id)


class Tests_FacturacioFacturaReport_fill_and_find(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    def test__get_report_data__simple_list(self, get_auvi_data_mock_function):
        f_id1 = self.get_fixture("giscedata_facturacio", "factura_0001")
        f_id2 = self.get_fixture("giscedata_facturacio", "factura_0002")
        ctxt = {"allow_list": ["logo", "company"], "not_testing_old_polissa": True}
        get_auvi_data_mock_function.return_value = False

        result = self.r_obj.get_report_data(
            self.cursor, self.uid, [self.bf(f_id1), self.bf(f_id2)], ctxt
        )

        self.assertTrue(f_id1 in result.keys())
        self.assertTrue("logo" in result[f_id1])
        self.assertTrue("company" in result[f_id1])

        self.assertTrue(f_id2 in result.keys())
        self.assertTrue("logo" in result[f_id2])
        self.assertTrue("company" in result[f_id2])

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    def test__get_report_data__cross_test_1_sample(self, get_auvi_data_mock_function):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        ctxt = {"allow_list": ["logo", "company"], "not_testing_old_polissa": True}
        get_auvi_data_mock_function.return_value = False

        result1 = self.r_obj.get_components_data(self.cursor, self.uid, [f_id], ctxt)
        result2 = self.r_obj.get_report_data(self.cursor, self.uid, [self.bf(f_id)], ctxt)

        assertNsEqual(self, result1, result2)

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    def test__get_report_data__cross_test_more_sample(self, get_auvi_data_mock_function):
        f_id1 = self.get_fixture("giscedata_facturacio", "factura_0001")
        f_id2 = self.get_fixture("giscedata_facturacio", "factura_0002")
        ctxt = {"allow_list": ["logo", "company"], "not_testing_old_polissa": True}
        get_auvi_data_mock_function.return_value = False

        result1 = self.r_obj.get_components_data(self.cursor, self.uid, [f_id1, f_id2], ctxt)
        result2 = self.r_obj.get_report_data(
            self.cursor, self.uid, [self.bf(f_id1), self.bf(f_id2)], ctxt
        )

        assertNsEqual(self, result1, result2)

    def test__find_all_components_data__detect_some_of_them(self):
        methods = self.r_obj.find_all_components_data()

        self.assertTrue("logo" in methods.keys())
        self.assertEquals(methods["logo"].__name__, "get_component_logo_data")
        self.assertEquals(methods["logo"].im_class.__name__, "giscedata.facturacio.factura.report")

        self.assertTrue("company" in methods.keys())
        self.assertEquals(methods["company"].__name__, "get_component_company_data")
        self.assertEquals(
            methods["company"].im_class.__name__, "giscedata.facturacio.factura.report"
        )

        for name, method in methods.items():
            self.assertEquals(method.im_class.__name__, "giscedata.facturacio.factura.report")

    @mock.patch.object(giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "cleanup_data")
    def test__fill_all_components_data__test_some_of_them(self, cleanup_data_function_mock):

        cleanup_data_function_mock.return_value = False

        def returnA(fac, pol):
            return {"A": "resultA", "Z": "resultZ"}

        def returnB(fac, pol):
            return {"B": "resultB"}

        def returnC(fac, pol):
            return {"C": [1, 2, 3, 4, 5, 6, 7, 42]}

        methods = {
            "MethodA": returnA,
            "MethodB": returnB,
            "MethodC": returnC,
        }

        result = self.r_obj.fill_all_components_data(methods, None, None, None)
        assertNsEqual(
            self,
            result,
            """
        MethodA:
          A: resultA
          Z: resultZ
        MethodB:
          B: resultB
        MethodC:
          C:
            - 1
            - 2
            - 3
            - 4
            - 5
            - 6
            - 7
            - 42
        """,
        )


class Tests_FacturacioFacturaReport_logo_component(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    def test__som_report_comp_logo__no_soci(self, get_auvi_data_mock_function):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        get_auvi_data_mock_function.return_value = False

        result = self.r_obj.get_component_logo_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {"logo": "logo_som2.png", "has_agreement_partner": False, "has_auvi": False},
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    def test__som_report_comp_logo__no_energetica(self, get_auvi_data_mock_function):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        get_auvi_data_mock_function.return_value = False

        p_id = self.get_fixture("base", "res_partner_agrolait")
        self.partner_obj.write(self.cursor, self.uid, p_id, {"ref": "S12345"})
        self.polissa_obj.write(self.cursor, self.uid, f.polissa_id.id, {"soci": p_id})

        result = self.r_obj.get_component_logo_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {"logo": "logo_som2.png", "has_agreement_partner": False, "has_auvi": False})

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    def test__som_report_comp_logo__energetica(self, get_auvi_data_mock_function):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        get_auvi_data_mock_function.return_value = False

        p_id = self.get_fixture("base", "res_partner_agrolait")
        self.partner_obj.write(self.cursor, self.uid, p_id, {"ref": "S019753"})
        self.polissa_obj.write(self.cursor, self.uid, f.polissa_id.id, {"soci": p_id})

        result = self.r_obj.get_component_logo_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "logo": "logo_som2.png",
                "has_agreement_partner": True,
                "logo_agreement_partner": "logo_S019753.png",
                "has_auvi": False,
            },
        )


class Tests_FacturacioFacturaReport_company_component(Tests_FacturacioFacturaReport_base):
    def test__som_report_comp_company__base(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_company_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "cif": u"A31896889",
                "city": u"Gerompont",
                "email": 'Fabien.Pinckaers@tinysprl.com',
                "name": u"Tiny sprl",
                "street": u"Chaussee de Namur 40",
                "zip": u"1367",
            },
        )

    def test__som_report_comp_company__som(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        p_id = f.company_id.partner_id.id
        a_id = f.company_id.partner_id.address[0].id

        self.partner_obj.write(
            self.cursor,
            self.uid,
            p_id,
            {
                "name": "Som Energia, SCCL",
                "vat": "ESF55091367",
            },
        )
        self.par_add_obj.write(
            self.cursor,
            self.uid,
            a_id,
            {
                "phone": "872202550",
                "street": "generated",
                "nv": "Pic de Peguera",
                "pnp": "11",
                "es": "A",
                "pu": "8",
                "pt": "2",
                "tv": None,
                "city": "Girona",
                "zip": "17003",
                "email": "info@somenergia.coop",
            },
        )

        result = self.r_obj.get_component_company_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "cif": u"F55091367",
                "city": u"Girona",
                "email": u"info@somenergia.coop",
                "name": u"Som Energia, SCCL",
                "street": u"Pic de Peguera, 11 ESC. A 2 8",
                "zip": u"17003",
            },
        )


class Tests_FacturacioFacturaReport_gdo_component(Tests_FacturacioFacturaReport_base):
    def _test__som_report_comp_gdo__2019_es(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        p_id = f.partner_id.id

        self.setup_langs()

        self.partner_obj.write(self.cursor, self.uid, p_id, {"lang": "es_ES"})

        result = self.r_obj.get_component_gdo_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "wind_power": 359390,
                "photovoltaic": 75672,
                "hydraulics": 30034,
                "biogas": 7194,
                "total": 472290,
                "lang": u"es",
                "graph": "gdo_graf_es.png",
            },
        )

    def _test__som_report_comp_gdo__2019_cat(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        p_id = f.partner_id.id

        self.setup_langs()

        self.partner_obj.write(self.cursor, self.uid, p_id, {"lang": "ca_ES"})

        result = self.r_obj.get_component_gdo_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "wind_power": 359390,
                "photovoltaic": 75672,
                "hydraulics": 30034,
                "biogas": 7194,
                "total": 472290,
                "lang": u"ca",
                "graph": "gdo_graf_ca.png",
            },
        )


class Tests_FacturacioFacturaReport_flags_component(Tests_FacturacioFacturaReport_base):
    def setUp(self):
        super(Tests_FacturacioFacturaReport_flags_component, self).setUp()
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh")
    def test__som_report_comp_flags_no_ghwk_no_auto(
        self, te_gkwh_mock_function, te_autoconsum_mock_function
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        p_id = f.partner_id.id

        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, p_id, {"lang": "es_ES"})
        te_gkwh_mock_function.return_value = False
        te_autoconsum_mock_function.return_value = False

        result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_autoconsum": False,
                "autoconsum_flag": "flag-auto-es.png",
                "autoconsum_banner": False,
                "is_gkwh": False,
                "gkwh_flag": "flag-GkWh_es.png",
                "gkwh_banner": False,
                "is_social_tariff": False,
                "social_banner": False,
                "flag_images": [],
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh")
    def test__som_report_comp_flags_no_ghwk_auto_ca(
        self, te_gkwh_mock_function, te_autoconsum_mock_function
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        p_id = f.partner_id.id

        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, p_id, {"lang": "ca_ES"})
        te_gkwh_mock_function.return_value = False
        te_autoconsum_mock_function.return_value = True

        result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_autoconsum": True,
                "autoconsum_flag": "flag-auto_ca.png",
                "autoconsum_banner": False,
                "is_gkwh": False,
                "gkwh_flag": "flag-GkWh_ca.png",
                "gkwh_banner": False,
                "is_social_tariff": False,
                "social_banner": False,
                "flag_images": [{"src": "/giscedata_facturacio_comer_som/report/components/flags/flag-auto_ca.png"}],  # noqa: E501
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh")
    def test__som_report_comp_flags_no_ghwk_auto_es(
        self, te_gkwh_mock_function, te_autoconsum_mock_function
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        p_id = f.partner_id.id

        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, p_id, {"lang": "es_ES"})
        te_gkwh_mock_function.return_value = False
        te_autoconsum_mock_function.return_value = True

        result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_autoconsum": True,
                "autoconsum_flag": "flag-auto-es.png",
                "autoconsum_banner": False,
                "is_gkwh": False,
                "gkwh_flag": "flag-GkWh_es.png",
                "gkwh_banner": False,
                "is_social_tariff": False,
                "social_banner": False,
                "flag_images": [{"src": "/giscedata_facturacio_comer_som/report/components/flags/flag-auto-es.png"}],  # noqa: E501
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh")
    def test__som_report_comp_flags_ghwk_no_auto(
        self, te_gkwh_mock_function, te_autoconsum_mock_function
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        partner_id = f.partner_id.id

        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, partner_id, {"lang": "es_ES"})
        te_gkwh_mock_function.return_value = True
        te_autoconsum_mock_function.return_value = False

        result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_autoconsum": False,
                "autoconsum_flag": "flag-auto-es.png",
                "autoconsum_banner": False,
                "is_gkwh": True,
                "gkwh_flag": "flag-GkWh_es.png",
                "gkwh_banner": False,
                "is_social_tariff": False,
                "social_banner": False,
                "flag_images": [{"src": "/giscedata_facturacio_comer_som/report/components/flags/flag-GkWh_es.png"}],  # noqa: E501
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh")
    def test__som_report_comp_flags_ghwk_auto_ca(
        self, te_gkwh_mock_function, te_autoconsum_mock_function
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        partner_id = f.partner_id.id

        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, partner_id, {"lang": "ca_ES"})
        te_gkwh_mock_function.return_value = True
        te_autoconsum_mock_function.return_value = True

        result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_autoconsum": True,
                "autoconsum_flag": "flag-auto_ca.png",
                "autoconsum_banner": False,
                "is_gkwh": True,
                "gkwh_flag": "flag-GkWh_ca.png",
                "gkwh_banner": False,
                "is_social_tariff": False,
                "social_banner": False,
                "flag_images": [
                    {"src": "/giscedata_facturacio_comer_som/report/components/flags/flag-auto_ca.png"},  # noqa: E501
                    {"src": "/giscedata_facturacio_comer_som/report/components/flags/flag-GkWh_ca.png"},  # noqa: E501
                ],
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh")
    def test__som_report_comp_flags_ghwk_auto_es(
        self, te_gkwh_mock_function, te_autoconsum_mock_function
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        partner_id = f.partner_id.id

        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, partner_id, {"lang": "es_ES"})
        te_gkwh_mock_function.return_value = True
        te_autoconsum_mock_function.return_value = True

        result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_autoconsum": True,
                "autoconsum_flag": "flag-auto-es.png",
                "autoconsum_banner": False,
                "is_gkwh": True,
                "gkwh_flag": "flag-GkWh_es.png",
                "gkwh_banner": False,
                "is_social_tariff": False,
                "social_banner": False,
                "flag_images": [
                    {"src": "/giscedata_facturacio_comer_som/report/components/flags/flag-auto-es.png"},  # noqa: E501
                    {"src": "/giscedata_facturacio_comer_som/report/components/flags/flag-GkWh_es.png"},  # noqa: E501
                ],
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum", return_value=True)
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh", return_value=True)
    def test_unsupported_flag_locale_preserves_legacy_fallbacks(self, gkwh, auto):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        prefix = "/giscedata_facturacio_comer_som/report/components/flags/"
        for lang in ["en_US", "zz_ZZ"]:
            with mock.patch.object(giscedata_facturacio_report, "get_lang_partner",
                                   return_value=lang):
                result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
            auto_flag = "flag_auto_little_{}.png".format(lang[:2])
            self.assertEqual(result["autoconsum_flag"], auto_flag)
            self.assertEqual(result["gkwh_flag"], "flag_gkwh_little.png")
            self.assertEqual(result["flag_images"], [
                {"src": prefix + auto_flag},
                {"src": prefix + "flag_gkwh_little.png"},
            ])

    def create_flag_banner(self, code, image, **values):
        banner_obj = self.model("report.banner")
        fields = {
            "name": code,
            "code": code,
            "res_model": "giscedata.facturacio.factura",
            "start_date": "1900-01-01",
            "image_mongo": image,
        }
        fields.update(values)
        return banner_obj.create(self.cursor, self.uid, fields)

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum", return_value=True)
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh", return_value=True)
    def test_social_static_locale_fallback_renders_existing_asset(self, gkwh, auto):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.bf(f_id)
        self.setup_langs()
        social_id = self.get_fixture("som_tarifa_social", "tarifa_20TD_SOM_SOCIAL")
        component_path = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "..", "report", "components", "flags"))
        addons_path = os.path.abspath(os.path.join(component_path, "..", "..", "..", ".."))
        template = TemplateLookup(directories=[component_path]).get_template("flags.mako")
        prefix = "/giscedata_facturacio_comer_som/report/components/flags/"
        ordinary_id = self.get_fixture("som_indexada", "pricelist_periodes_20td_peninsula")
        for lang, suffix, auto_flag in [
                ("ca_ES", "ca", "flag-auto_ca.png"),
                ("es_ES", "es", "flag-auto-es.png")]:
            self.partner_obj.write(self.cursor, self.uid, fact.partner_id.id, {"lang": lang})
            self.polissa_obj.write(self.cursor, self.uid, [fact.polissa_id.id], {
                "llista_preu": social_id,
            }, context={"skip_cnt_llista_preu_compatible": True})
            expected = [prefix + auto_flag,
                        prefix + "flag-GkWh_{}.png".format(suffix),
                        prefix + "flag-dte-social_{}.png".format(suffix)]
            result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
            self.assertEqual([item["src"] for item in result["flag_images"]], expected)
            self.assertFalse(result["social_banner"])
            html = template.render(flags=ns(result), addons_path=addons_path)
            self.assertEqual(html.count("<img "), 3)
            positions = [html.index('src="' + addons_path + src + '"') for src in expected]
            self.assertEqual(positions, sorted(positions))
            for src in expected:
                self.assertTrue(os.path.isfile(addons_path + src), src)
            self.polissa_obj.write(self.cursor, self.uid, [fact.polissa_id.id], {
                "llista_preu": ordinary_id, "category_id": [(6, 0, [])],
            }, context={"skip_cnt_llista_preu_compatible": True})
            ordinary = self.r_obj.get_component_flags_data(**self.bfp(f_id))
            html = template.render(flags=ns(ordinary), addons_path=addons_path)
            self.assertEqual(html.count("<img "), 2)
            self.assertNotIn("flag-dte-social", html)

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum", return_value=True)
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh", return_value=True)
    def test_social_banner_coexists_and_missing_image_has_no_slot(self, gkwh, auto):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.bf(f_id)
        social_id = self.get_fixture("som_tarifa_social", "tarifa_20TD_SOM_SOCIAL")
        ordinary_id = self.get_fixture("som_indexada", "pricelist_periodes_20td_peninsula")
        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, fact.partner_id.id, {"lang": "es_ES"})
        self.create_flag_banner("invoice_flag_autoconsum_ca", "Y2E=")
        self.create_flag_banner("invoice_flag_autoconsum_es", "ZXM=")
        self.create_flag_banner("invoice_flag_gkwh", "/9j/4AAQ")
        self.polissa_obj.write(self.cursor, self.uid, [fact.polissa_id.id], {
            "llista_preu": social_id,
        }, context={"skip_cnt_llista_preu_compatible": True})
        missing_path = os.path.join(
            os.path.dirname(giscedata_facturacio_report.__file__),
            "report", "components", "flags", "flag-dte-social_es.png")
        real_isfile = os.path.isfile

        def isfile_except_social(path):
            return False if path == missing_path else real_isfile(path)

        with mock.patch.object(os.path, "isfile", side_effect=isfile_except_social) as isfile:
            missing = self.r_obj.get_component_flags_data(**self.bfp(f_id))
            isfile.assert_any_call(missing_path)
        self.assertTrue(missing["is_social_tariff"])
        self.assertEqual(len(missing["flag_images"]), 2)
        self.assertFalse(missing["social_banner"])
        for lang, image in [("ca_ES", "c29jaWFsY2E="), ("es_ES", "c29jaWFsZXM=")]:
            self.create_flag_banner("invoice_flag_social", image,
                                    domain="[('lang_partner', '=', '{}')]".format(lang))
        component_path = os.path.join(
            os.path.dirname(__file__), "..", "report", "components", "flags")
        template = TemplateLookup(directories=[component_path]).get_template("flags.mako")
        missing_html = template.render(flags=ns(missing), addons_path="/addons")
        self.assertEqual(missing_html.count("<img "), 2)
        self.assertNotIn("flag-dte-social", missing_html)
        for src in ["data:image/png;base64,ZXM=", "data:image/jpeg;base64,/9j/4AAQ"]:
            self.assertIn('src="' + src + '"', missing_html)
        for lang, image, social_image in [("ca_ES", "Y2E=", "c29jaWFsY2E="),
                                          ("es_ES", "ZXM=", "c29jaWFsZXM=")]:
            self.partner_obj.write(self.cursor, self.uid, fact.partner_id.id, {"lang": lang})
            result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
            expected = ["data:image/png;base64," + image,
                        "data:image/jpeg;base64,/9j/4AAQ",
                        "data:image/png;base64," + social_image]
            self.assertEqual([item["src"] for item in result["flag_images"]], expected)
            html = template.render(flags=ns(result), addons_path="/addons")
            self.assertEqual(html.count("<img "), 3)
            self.assertIn('src="' + expected[2] + '"', html)
            positions = [html.index('src="' + src + '"') for src in expected]
            self.assertEqual(positions, sorted(positions))
            self.assertNotIn("flag-dte-social", html)
        self.polissa_obj.write(self.cursor, self.uid, [fact.polissa_id.id], {
            "llista_preu": ordinary_id, "category_id": [(6, 0, [])],
        }, context={"skip_cnt_llista_preu_compatible": True})
        ordinary = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertFalse(ordinary["social_banner"])
        self.assertEqual(len(ordinary["flag_images"]), 2)

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum", return_value=False)
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh", return_value=False)
    def test_social_missing_locale_asset_has_no_image_or_slot(self, gkwh, auto):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.bf(f_id)
        social_id = self.get_fixture("som_tarifa_social", "tarifa_20TD_SOM_SOCIAL")
        self.polissa_obj.write(self.cursor, self.uid, [fact.polissa_id.id], {
            "llista_preu": social_id,
        }, context={"skip_cnt_llista_preu_compatible": True})
        component_path = os.path.join(
            os.path.dirname(__file__), "..", "report", "components", "flags")
        template = TemplateLookup(directories=[component_path]).get_template("flags.mako")
        real_isfile = os.path.isfile
        for lang in ["es_ES", "zz_ZZ"]:
            missing_path = os.path.join(
                os.path.dirname(giscedata_facturacio_report.__file__),
                "report", "components", "flags", "flag-dte-social_{}.png".format(lang[:2]))

            def isfile_except_social(path):
                return False if path == missing_path else real_isfile(path)

            with mock.patch.object(giscedata_facturacio_report, "get_lang_partner",
                                   return_value=lang):
                with mock.patch.object(os.path, "isfile",
                                       side_effect=isfile_except_social) as isfile:
                    result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
                    isfile.assert_any_call(missing_path)
            self.assertTrue(result["is_social_tariff"])
            self.assertFalse(result["social_banner"])
            self.assertEqual(result["flag_images"], [])
            html = template.render(flags=ns(result), addons_path="/addons")
            self.assertEqual(html.count("<img "), 0)
            self.assertNotIn("<div", html)

    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum", return_value=True)
    @mock.patch.object(giscedata_facturacio_report, "te_gkwh", return_value=True)
    def test_flags_use_configured_images_and_language(self, gkwh_mock, auto_mock):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.bf(f_id)
        self.setup_langs()
        self.partner_obj.write(self.cursor, self.uid, fact.partner_id.id, {"lang": "ca_ES"})
        self.create_flag_banner("invoice_flag_autoconsum_ca", "iVBORw0KGgo=")
        self.create_flag_banner("invoice_flag_autoconsum_es", "aW1hZ2U=")
        self.create_flag_banner("invoice_flag_gkwh", "/9j/4AAQ")

        result = self.r_obj.get_component_flags_data(**self.bfp(f_id))
        self.assertEquals(result["autoconsum_banner"], "data:image/png;base64,iVBORw0KGgo=")
        self.assertEquals(result["gkwh_banner"], "data:image/jpeg;base64,/9j/4AAQ")
        self.assertYamlfy(result)

    def test_flag_banner_rejects_unrelated_default_and_html(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.bf(f_id)
        self.create_flag_banner("other", "aW1hZ2U=", default=True)
        self.assertFalse(self.r_obj.get_flag_banner(fact, "invoice_flag_gkwh"))
        self.create_flag_banner("invoice_flag_gkwh", False, html="<p>Not an image</p>")
        self.assertFalse(self.r_obj.get_flag_banner(fact, "invoice_flag_gkwh"))

    def test_flag_banner_applies_dates_and_invoice_domain(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.bf(f_id)
        banner_id = self.create_flag_banner(
            "invoice_flag_gkwh", "aW1hZ2U=", start_date="2999-01-01"
        )
        self.assertFalse(self.r_obj.get_flag_banner(fact, "invoice_flag_gkwh"))
        banner_obj = self.model("report.banner")
        banner_obj.write(self.cursor, self.uid, [banner_id], {"default": True})
        self.assertFalse(self.r_obj.get_flag_banner(fact, "invoice_flag_gkwh"))
        banner_obj.write(self.cursor, self.uid, [banner_id], {
            "start_date": "1900-01-01", "domain": "[('id', '=', -1)]",
        })
        self.assertFalse(self.r_obj.get_flag_banner(fact, "invoice_flag_gkwh"))
        banner_obj.write(self.cursor, self.uid, [banner_id], {
            "domain": "[('id', '=', %d)]" % f_id,
        })
        self.assertEquals(
            self.r_obj.get_flag_banner(fact, "invoice_flag_gkwh"),
            "data:image/png;base64,aW1hZ2U=",
        )

    def test_flag_template_uses_banner_and_existing_fallback(self):
        component_path = os.path.join(
            os.path.dirname(__file__), "..", "report", "components", "flags"
        )
        lookup = TemplateLookup(directories=[component_path])
        template = lookup.get_template("flags.mako")
        flags = ns({
            "is_autoconsum": True,
            "is_gkwh": True,
            "autoconsum_flag": "flag_auto_little_ca.png",
            "gkwh_flag": "flag_gkwh_little.png",
            "autoconsum_banner": "data:image/png;base64,aW1hZ2U=",
            "gkwh_banner": False,
        })
        result = template.render(flags=flags, addons_path="/addons")
        self.assertIn('src="data:image/png;base64,aW1hZ2U="', result)
        self.assertIn('/flags/flag_gkwh_little.png', result)
        self.assertEqual(result.count('<img '), 2)

        legacy_flags = ns({
            "is_autoconsum": True,
            "is_gkwh": False,
            "autoconsum_flag": "flag_auto_little_ca.png",
            "gkwh_flag": "flag_gkwh_little.png",
        })
        legacy_result = template.render(flags=legacy_flags, addons_path="/addons")
        self.assertIn('/flags/flag_auto_little_ca.png', legacy_result)
        self.assertEqual(legacy_result.count('<img '), 1)


class Tests_FacturacioFacturaReport_renovation_date(Tests_FacturacioFacturaReport_base):
    def test_get_renovation_date__leap_year_29_2_2016_2020(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2016-02-29", datetime(2020, 7, 14)
        )
        self.assertTrue(result == "2021-02-28")

    def test_get_renovation_date__leap_year_29_2_2020_2020(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2020-02-29", datetime(2020, 7, 14)
        )
        self.assertTrue(result == "2021-02-28")

    def test_get_renovation_date__leap_year_before_2020(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2016-09-08", datetime(2020, 7, 14)
        )
        self.assertTrue(result == "2020-09-08")

    def test_get_renovation_date__leap_year_after_2020(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2016-01-12", datetime(2020, 7, 14)
        )
        self.assertTrue(result == "2021-01-12")

    def test_get_renovation_date__leap_year_28_2_2020(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2020-02-28", datetime(2020, 7, 14)
        )
        self.assertTrue(result == "2021-02-28")

    def test_get_renovation_date__leap_year_29_2_and_leap_year_2020(self):
        result = giscedata_facturacio_report.get_renovation_date("2020-02-29", datetime(2020, 1, 1))
        self.assertTrue(result == "2020-02-29")

    def test_get_renovation_date__no_leap_year_before_2020(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2010-08-27", datetime(2020, 7, 14)
        )
        self.assertTrue(result == "2020-08-27")

    def test_get_renovation_date__no_leap_year_after_2020(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2010-01-27", datetime(2020, 7, 14)
        )
        self.assertTrue(result == "2021-01-27")

    def test_get_renovation_date__leap_year_29_2_2016_2022(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2016-02-29", datetime(2022, 3, 12)
        )
        self.assertTrue(result == "2023-02-28")

    def test_get_renovation_date__leap_year_29_2_2020_2022(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2020-02-29", datetime(2022, 3, 12)
        )
        self.assertTrue(result == "2023-02-28")

    def test_get_renovation_date__leap_year_before_2022(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2016-09-08", datetime(2022, 3, 12)
        )
        self.assertTrue(result == "2022-09-08")

    def test_get_renovation_date__leap_year_after_2022(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2016-01-12", datetime(2022, 3, 12)
        )
        self.assertTrue(result == "2023-01-12")

    def test_get_renovation_date__leap_year_28_2_2022(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2020-02-28", datetime(2022, 3, 12)
        )
        self.assertTrue(result == "2023-02-28")

    def test_get_renovation_date__leap_year_29_2_2022(self):
        result = giscedata_facturacio_report.get_renovation_date("2020-02-29", datetime(2022, 1, 1))
        self.assertTrue(result == "2022-02-28")

    def test_get_renovation_date__no_leap_year_before_2022(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2010-08-27", datetime(2022, 3, 12)
        )
        self.assertTrue(result == "2022-08-27")

    def test_get_renovation_date__no_leap_year_after_2022(self):
        result = giscedata_facturacio_report.get_renovation_date(
            "2010-01-27", datetime(2022, 3, 12)
        )
        self.assertTrue(result == "2023-01-27")


class Tests_FacturacioFacturaReport_contract_data_component(Tests_FacturacioFacturaReport_base):
    maxDiff = None

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "is_visible_readings_g_table"
    )
    @mock.patch.object(giscedata_facturacio_report, "get_renovation_date")
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum_collectiu")
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    def test_som_report_comp_contract_data_20A_no_auto(
        self,
        te_autoconsum_mock_function,
        te_autoconsum_collectiu_mock_function,
        get_renovation_date_mock_function,
        is_visible_readings_g_table_mock_function,
        get_auvi_data_mock_function,
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        is_visible_readings_g_table_mock_function.return_value = True
        get_renovation_date_mock_function.return_value = "2021-01-01"
        te_autoconsum_mock_function.return_value = False
        te_autoconsum_collectiu_mock_function.return_value = False
        get_auvi_data_mock_function.return_value = False

        result = self.r_obj.get_component_contract_data_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "power": 6.0,
                "autoconsum": u"00",
                "powers": [("P1", 6.0)],
                "renovation_date": "2021-01-01",
                "cups": u"ES1234000000000001JN0F",
                "tariff": u"2.0A",
                "invoicing_mode": u"atr",
                "pricelist": u"TARIFAS ELECTRICIDAD",
                "autoconsum_cau": "",
                "is_autoconsum_colectiu": False,
                "cups_direction": u"carrer inventat, 1 1 1 1 aclaridor 00001 (Poble de Prova)",  # noqa: E501
                "autoconsum_colectiu_repartiment": 100.0,
                "cnae": u"0111",
                "power_invoicing_type": True,
                "remote_managed_meter": True,
                "is_autoconsum": False,
                "start_date": "2016-01-01",
                "small_text": False,
                "is_auvi": False,
                "auvi_data": False,
                "is_recurrent_card_payment": False,
                "is_transfer_payment": False,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_auvi_data"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "is_visible_readings_g_table"
    )
    @mock.patch.object(giscedata_facturacio_report, "get_renovation_date")
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum_collectiu")
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    def test_som_report_comp_contract_data_20A_amb_auto(
        self,
        te_autoconsum_mock_function,
        te_autoconsum_collectiu_mock_function,
        get_renovation_date_mock_function,
        is_visible_readings_g_table_mock_function,
        get_auvi_data_mock_function,
    ):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        p_id = self.get_fixture("giscedata_polissa", "polissa_autoconsum_01")
        self.factura_obj.write(self.cursor, self.uid, f_id, {"polissa_id": p_id})

        is_visible_readings_g_table_mock_function.return_value = True
        get_renovation_date_mock_function.return_value = "2021-01-01"
        te_autoconsum_mock_function.return_value = True
        te_autoconsum_collectiu_mock_function.return_value = False
        get_auvi_data_mock_function.return_value = False

        result = self.r_obj.get_component_contract_data_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        dict_expected = {
            "power": 4.6,
            "autoconsum": u"21",
            "powers": [],
            "renovation_date": "2021-01-01",
            "cups": u"ES1234000000000001JN0F",
            "tariff": u"2.0A",
            "invoicing_mode": u"atr",
            "pricelist": u"TARIFAS ELECTRICIDAD",
            "autoconsum_cau": u"ES0318363477145938GEA000",
            "is_autoconsum_colectiu": False,
            "cups_direction": u"carrer inventat, 1 1 1 1 aclaridor 00001 (Poble de Prova)",  # noqa: E501
            "autoconsum_colectiu_repartiment": 100.0,
            "cnae": u"0111",
            "power_invoicing_type": False,
            "remote_managed_meter": True,
            "is_autoconsum": True,
            "start_date": "2012-01-01",
            "small_text": False,
            "is_auvi": False,
            "auvi_data": False,
            "is_recurrent_card_payment": False,
            "is_transfer_payment": False,
        }
        self.assertDictEqual(
            result,
            dict_expected,
        )


class Tests_FacturacioFacturaReport_readings_table(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    def test__som_report_comp_readings_tables__days_equal_zero(
        self, te_autoconsum_mock_function, get_readings_data_mock_function
    ):
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )
        te_autoconsum_mock_function.return_value = True

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "data_inici": "2020-09-10",
                "data_final": "2020-09-09",
            },
        )
        result = self.r_obj.get_component_readings_table_data(**self.bfp(f_id))
        fact = self.bf(f_id)
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "periodes_a": 1,
                "lectures_a": 5,
                "total_lectures_a": 13,
                "dies_factura": 0,
                "diari_factura_actual_eur": fact.total_energia * 1.0,
                "diari_factura_actual_kwh": fact.energia_kwh * 1.0,
                "has_autoconsum": True,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    def test__som_report_comp_readings_tables__days_equal_ten(
        self, te_autoconsum_mock_function, get_readings_data_mock_function
    ):
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )
        te_autoconsum_mock_function.return_value = False

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "data_inici": "2020-09-01",
                "data_final": "2020-09-10",
            },
        )

        result = self.r_obj.get_component_readings_table_data(**self.bfp(f_id))
        fact = self.bf(f_id)
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "periodes_a": 1,
                "lectures_a": 5,
                "total_lectures_a": 13,
                "dies_factura": 10,
                "diari_factura_actual_eur": fact.total_energia / 10.0,
                "diari_factura_actual_kwh": fact.energia_kwh / 10.0,
                "has_autoconsum": False,
            },
        )


class Tests_FacturacioFacturaReport_energy_consumption_graphic(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_historic_data"
    )
    def test__som_report_comp_ecg__days_equal_one(
        self, get_historic_data_mock_function, get_readings_data_mock_function
    ):
        get_historic_data_mock_function.return_value = (
            [
                {
                    "consum": 10,
                    "facturat": 10,
                    "data_ini": "2020-09-10",
                    "data_fin": "2020-09-10",
                    "mes": "2020/09",
                }
            ],
            2,
        )
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "data_inici": "2020-09-10",
            },
        )
        self.factura_obj.browse(self.cursor, self.uid, f_id)

        result = self.r_obj.get_component_energy_consumption_graphic_data(**self.bfp(f_id))
        fp = self.bfp(f_id)
        fact = fp["fact"]
        fp["pol"]

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "fact_id": fact.id,
                "total_historic_eur_dia": 10.0,
                "total_historic_kw_dia": 10.0,
                "historic_dies": 1.0,
                "total_any": 10,
                "historic_json": "2",
                "periodes_a": 1,
                "is_6X": False,
                "average_30_days": 0.0,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_historic_data"
    )
    def test__som_report_comp_ecg__days_equal_ten(
        self, get_historic_data_mock_function, get_readings_data_mock_function
    ):
        get_historic_data_mock_function.return_value = (
            [
                {
                    "consum": 10,
                    "facturat": 10,
                    "data_ini": "2020-10-01",
                    "data_fin": "2020-10-11",
                    "mes": "2020/10",
                }
            ],
            2,
        )
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "data_inici": "2019-09-01",
            },
        )
        self.factura_obj.browse(self.cursor, self.uid, f_id)

        result = self.r_obj.get_component_energy_consumption_graphic_data(**self.bfp(f_id))
        fp = self.bfp(f_id)
        fact = fp["fact"]
        fp["pol"]

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "fact_id": fact.id,
                "total_historic_eur_dia": 1.0,
                "total_historic_kw_dia": 1.0,
                "historic_dies": 10,
                "total_any": 10,
                "historic_json": "2",
                "periodes_a": 1,
                "is_6X": False,
                "average_30_days": 10.0 / 30,
            },
        )


class Tests_FacturacioFacturaReport_meters(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    def test__som_report_comp_meters__without_readings(self, get_readings_data_mock_function):
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            [],
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_meters_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "location": "down",
                "show_component": False,
                "periodes_a": 1,
                "lectures_a": [],
                "total_lectures_a": 13,
                "lectures_real_a": 9,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    def test__som_report_comp_meters__without_real_readings_down(
        self, get_readings_data_mock_function
    ):

        lectures_a = {0: {0: [0, 1, 2, 3, 4, 5, 6, "casa"]}}
        lectures_real_a = {0: [1, 2]}
        get_readings_data_mock_function.return_value = (
            [1, 2, 3],
            2,
            3,
            4,
            lectures_a,
            6,
            7,
            8,
            lectures_real_a,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_meters_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "location": "down",
                "show_component": True,
                "periodes_a": [1, 2, 3],
                "lectures_a": lectures_a,
                "total_lectures_a": 13,
                "lectures_real_a": lectures_real_a,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    def test__som_report_comp_meters__without_real_readings_up(
        self, get_readings_data_mock_function
    ):

        lectures_a = {0: {0: [0, 1, 2, 3, 4, 5, 6, "casa"]}}
        lectures_real_a = {0: [1, 2]}
        get_readings_data_mock_function.return_value = (
            [1, 2],
            2,
            3,
            4,
            lectures_a,
            6,
            7,
            8,
            lectures_real_a,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_meters_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "location": "up",
                "show_component": True,
                "periodes_a": [1, 2],
                "lectures_a": lectures_a,
                "total_lectures_a": 13,
                "lectures_real_a": lectures_real_a,
            },
        )


class Tests_FacturacioFacturaReport_emergency_complaints(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_distri_phone"
    )
    def test__som_report_comp_emergency_complaints__no_agreement_partner(
        self, get_distri_phone_mock_funtion, get_readings_data_mock_function
    ):
        get_readings_data_mock_function.return_value = (
            [1, 2],
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )
        get_distri_phone_mock_funtion.return_value = "123456789"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)

        p_id = self.get_fixture("base", "res_partner_agrolait")
        self.partner_obj.write(self.cursor, self.uid, p_id, {"ref": "S12345"})
        self.polissa_obj.write(
            self.cursor,
            self.uid,
            f.polissa_id.id,
            {
                "ref_dist": "ref_dist",
            },
        )

        result = self.r_obj.get_component_emergency_complaints_data(**self.bfp(f_id))

        self.assertYamlfy(result)

        self.assertEquals(
            result,
            {
                "location": "up",
                "is_6X": False,
                "distri_name": "Agrolait",
                "distri_contract": u"ref_dist",
                "distri_phone": "123.456.789",
                "has_agreement_partner": False,
                "agreement_partner_name": False,
                "is_energetica": False,
                "comer_phone": u"(+32).81.81.37.00",
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_distri_phone"
    )
    def test__som_report_comp_emergency_complaints__agreement_partner(
        self, get_distri_phone_mock_funtion, get_readings_data_mock_function
    ):
        get_readings_data_mock_function.return_value = (
            [1, 2],
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )
        get_distri_phone_mock_funtion.return_value = "123456789"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)

        p_id = self.get_fixture("base", "res_partner_agrolait")
        self.partner_obj.write(self.cursor, self.uid, p_id, {"ref": "S019753"})
        self.polissa_obj.write(
            self.cursor, self.uid, f.polissa_id.id, {"ref_dist": "ref_dist", "soci": p_id}
        )

        result = self.r_obj.get_component_emergency_complaints_data(**self.bfp(f_id))

        self.assertYamlfy(result)

        self.assertEquals(
            result,
            {
                "location": "up",
                "is_6X": False,
                "distri_name": u"Agrolait",
                "distri_contract": u"ref_dist",
                "distri_phone": "123.456.789",
                "has_agreement_partner": True,
                "agreement_partner_name": u"Agrolait",
                "is_energetica": True,
                "comer_phone": u"(+32).81.81.37.00",
            },
        )


class Tests_FacturacioFacturaReport_invoice_details_power(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "get_total_excess_power_consumed",
    )
    def test__som_report_comp_invoice_details_power__without_linies_potencia(
        self, get_total_excess_power_consumed_mock_function, get_tarifa_elect_atr_mock_function
    ):

        get_total_excess_power_consumed_mock_function.return_value = [0.0, False]
        get_tarifa_elect_atr_mock_function.return_value = "res_id"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        linies_potencia = []

        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "data_inici": "2019-09-01",
                "linies_potencia": linies_potencia,
            },
        )
        self.factura_obj.browse(self.cursor, self.uid, f_id)

        result = self.r_obj.get_component_invoice_details_power_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "power_lines": [],
                "atr_power_lines": {},
                "is_6X": False,
                "total_exces_consumida": 0.0,
                "is_power_tolls_visible": False,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "get_total_excess_power_consumed",
    )
    def test__som_report_comp_invoice_details_power__with_linies_potencia(
        self,
        get_total_excess_power_consumed_mock_function,
        get_atr_price_mock_function,
        get_tarifa_elect_atr_mock_function,
    ):

        get_total_excess_power_consumed_mock_function.return_value = [10.0, False]
        get_atr_price_mock_function.return_value = 10.0
        get_tarifa_elect_atr_mock_function.return_value = "res_id"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0004")

        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "potencia")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {
                "data_desde": "2017-09-01",
            },
        )

        self.factura_obj.browse(self.cursor, self.uid, f_id)

        result = self.r_obj.get_component_invoice_details_power_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "power_lines": [
                    {
                        "multi": 1.0,
                        "name": u"linia_0004",
                        "days_per_year": 365,
                        "price_subtotal": 11.49,
                        "atr_price": 10.0,
                        "quantity": 100.0,
                    }
                ],
                "is_power_tolls_visible": False,
                "total_exces_consumida": 10.0,
                "is_6X": False,
                "atr_power_lines": {
                    u"li": {
                        "atrprice_subtotal": 0.0,
                        "price": 10.0,
                        "multi": 1.0,
                        "days_per_year": 365,
                        "quantity": 100.0,
                    }
                },
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "get_total_excess_power_consumed",
    )
    def test__som_report_comp_invoice_details_power__with_linies_potencia_leap_year(
        self,
        get_total_excess_power_consumed_mock_function,
        get_atr_price_mock_function,
        get_tarifa_elect_atr_mock_function,
    ):

        get_total_excess_power_consumed_mock_function.return_value = [10.0, False]
        get_atr_price_mock_function.return_value = 10.0
        get_tarifa_elect_atr_mock_function.return_value = "res_id"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0004")

        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "potencia")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {
                "data_desde": "2012-09-01",
            },
        )

        self.factura_obj.browse(self.cursor, self.uid, f_id)

        result = self.r_obj.get_component_invoice_details_power_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "power_lines": [
                    {
                        "multi": 1.0,
                        "name": u"linia_0004",
                        "days_per_year": 366,
                        "price_subtotal": 11.49,
                        "atr_price": 10.0,
                        "quantity": 100.0,
                    }
                ],
                "is_power_tolls_visible": False,
                "total_exces_consumida": 10.0,
                "is_6X": False,
                "atr_power_lines": {
                    u"li": {
                        "atrprice_subtotal": 0.0,
                        "price": 10.0,
                        "multi": 1.0,
                        "days_per_year": 366,
                        "quantity": 100.0,
                    }
                },
            },
        )


class Tests_FacturacioFacturaReport_invoice_details_energy(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_real_energy_lines"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    def test__som_report_comp_invoice_details_energy__without_energy_lines(
        self, get_tarifa_elect_atr_mock_function, get_real_energy_lines_mock_function
    ):

        get_tarifa_elect_atr_mock_function.return_value = "res_id"
        get_real_energy_lines_mock_function.return_value = []

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        l_ids = self.linia_f_obj.search(self.cursor, self.uid, [("tipus", "=", "energia")])
        self.linia_f_obj.write(self.cursor, self.uid, l_ids, {"tipus": "potencia"})

        result = self.r_obj.get_component_invoice_details_energy_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {"energy_lines": [], "atr_energy_lines": {}, "is_new_tariff_message_visible": False},
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_lines_in_extralines"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_gkwh_owner"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    def test__som_report_comp_invoice_details_energy__with_energy_lines(
        self,
        get_tarifa_elect_atr_mock_function,
        get_atr_price_mock_function,
        get_gkwh_owner_mock_function,
        get_lines_in_extralines_mock_function,
    ):

        get_tarifa_elect_atr_mock_function.return_value = "res_id"
        get_atr_price_mock_function.return_value = 10.0
        get_gkwh_owner_mock_function.return_value = "noms_i_cognoms"
        get_lines_in_extralines_mock_function.return_value = []

        f_id = self.get_fixture("giscedata_facturacio", "factura_0008")

        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "energia")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {
                "data_desde": "2012-09-01",
            },
        )

        result = self.r_obj.get_component_invoice_details_energy_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "energy_lines": [
                    {
                        "name": u"P1",
                        "quantity": 5000.0,
                        "price_unit_multi": 0.108728,
                        "price_subtotal": 543.64,
                        "gkwh_owner": "noms_i_cognoms",
                    }
                ],
                "atr_energy_lines": {
                    u"P1": {"atrprice_subtotal": 0.0, "price": 10.0, "quantity": 5000.0}
                },
                "is_new_tariff_message_visible": False,
            },
        )


class Tests_FacturacioFacturaReport_invoice_details_generation(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "get_autoconsum_excedents_product_id",
    )
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    def test__som_report_comp_invoice_details_generation__without_generation_lines(
        self, te_autoconsum_mock_function, get_autoconsum_excedents_product_id_mock_function
    ):
        te_autoconsum_mock_function.return_value = False
        get_autoconsum_excedents_product_id_mock_function.return_value = 1

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_invoice_details_generation_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "generation_lines": [],
                "has_autoconsum": False,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "get_autoconsum_excedents_product_id",
    )
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    def test__som_report_comp_invoice_details_generation__with_generation_lines_without_auto(
        self, te_autoconsum_mock_function, get_autoconsum_excedents_product_id_mock_function
    ):
        te_autoconsum_mock_function.return_value = False
        get_autoconsum_excedents_product_id_mock_function.return_value = 1

        f_id = self.get_fixture("giscedata_facturacio", "factura_0008")
        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "lloguer")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {
                "data_desde": "2012-09-01",
                "tipus": "generacio",
            },
        )

        result = self.r_obj.get_component_invoice_details_generation_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "generation_lines": [
                    {
                        "is_visible": True,
                        "name": u"P1",
                        "price_subtotal": 3.0,
                        "price_unit_multi": 0.05,
                        "quantity": 60.0,
                    }
                ],
                "has_autoconsum": False,
            },
        )


class Tests_FacturacioFacturaReport_invoice_details_reactive(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    def test__som_report_comp_invoice_details_reactive__without_reactive_lines(
        self, get_tarifa_elect_atr_mock_function
    ):
        get_tarifa_elect_atr_mock_function.return_value = "res_id"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_invoice_details_reactive_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "reactive_lines": [],
                "is_visible": False,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    def test__som_report_comp_invoice_details_reactive__with_reactive_lines(
        self, get_tarifa_elect_atr_mock_function, get_atr_price_mock_function
    ):
        get_tarifa_elect_atr_mock_function.return_value = "res_id"
        get_atr_price_mock_function.return_value = 10.0

        f_id = self.get_fixture("giscedata_facturacio", "factura_0008")

        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "lloguer")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {
                "data_desde": "2012-09-01",
                "tipus": "reactiva",
            },
        )

        result = self.r_obj.get_component_invoice_details_reactive_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "reactive_lines": [
                    {
                        "atr_price": 10.0,
                        "atrprice_subtotal": 0.0,
                        "name": u"P1",
                        "price_subtotal": 3.0,
                        "price_unit_multi": 0.05,
                        "quantity": 60.0,
                    }
                ],
                "is_visible": True,
            },
        )


class Tests_FacturacioFacturaReport_invoice_details_other_concepts(
    Tests_FacturacioFacturaReport_base
):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_all_lines_in_extralines"
    )
    def test__som_report_comp_invoice_details_other_concepts__without_other_lines(
        self, get_all_lines_in_extralines_mock_function
    ):

        get_all_lines_in_extralines_mock_function.return_value = []
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fiscal_pos_obj = self.model("account.fiscal.position")
        fiscal_pos_ids = fiscal_pos_obj.search(self.cursor, self.uid, [], limit=1)

        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "fiscal_position": fiscal_pos_ids[0],
            },
        )

        result = self.r_obj.get_component_invoice_details_other_concepts_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "lloguer_lines": [],
                "bosocial_lines": [],
                "donatiu_lines": [],
                "compl_lines": [],
                "altres_lines": [],
                "iese_lines": [],
                "iva_lines": [],
                "igic_lines": [],
                "fiscal_position": False,
                "excempcio": None,
                "percentatges_exempcio_splitted": None,
                "percentatges_exempcio": None,
                "is_excempcio_IE_base": None,
                "donatiu": 0,
                "amount_total": 28.0,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_all_lines_in_extralines"
    )
    def test__som_report_comp_invoice_details_other_concepts__with_lloguer(
        self, get_all_lines_in_extralines_mock_function
    ):

        get_all_lines_in_extralines_mock_function.return_value = []
        f_id = self.get_fixture("giscedata_facturacio", "factura_0008")
        fiscal_pos_obj = self.model("account.fiscal.position")
        fiscal_pos_ids = fiscal_pos_obj.search(self.cursor, self.uid, [], limit=1)

        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "lloguer")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {
                "data_desde": "2012-09-01",
            },
        )

        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "fiscal_position": fiscal_pos_ids[0],
            },
        )

        result = self.r_obj.get_component_invoice_details_other_concepts_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "lloguer_lines": [
                    {
                        "quantity": 60.0,
                        "price_unit": 0.05,
                        "price_subtotal": 3.0,
                        "iva": "",
                    }
                ],
                "bosocial_lines": [],
                "compl_lines": [],
                "donatiu_lines": [],
                "altres_lines": [],
                "iese_lines": [],
                "iva_lines": [],
                "igic_lines": [],
                "fiscal_position": False,
                "excempcio": None,
                "percentatges_exempcio_splitted": None,
                "percentatges_exempcio": None,
                "is_excempcio_IE_base": None,
                "donatiu": 0,
                "amount_total": 547.36,
            },
        )


class Tests_FacturacioFacturaReport_invoice_details_comments(Tests_FacturacioFacturaReport_base):
    def test__som_report_comp_invoice_details_comments__without_comments(self):

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_invoice_details_comments_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "invoice_comment": None,
                "has_web": False,
                "web_distri": False,
                "language": 'es_ES',
                "distri_name": u"Agrolait",
            },
        )

    def test__som_report_comp_invoice_details_comments__with_comments(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)

        journal_id = f.journal_id.id
        journal_obj = self.model("account.journal")
        journal_obj.write(
            self.cursor,
            self.uid,
            journal_id,
            {
                "code": "RECUPERACION_IVA",
            },
        )

        self.factura_obj.write(
            self.cursor,
            self.uid,
            f_id,
            {
                "comment": "comment",
            },
        )

        result = self.r_obj.get_component_invoice_details_comments_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "invoice_comment": u"comment",
                "has_web": False,
                "web_distri": False,
                "language": 'es_ES',
                "distri_name": u"Agrolait",
            },
        )


class Tests_FacturacioFacturaReport_amount_destination(Tests_FacturacioFacturaReport_base):
    def test__som_report_comp_amount_destination__without_altres_lines(self):

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_amount_destination_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_visible": True,
                "factura_id": 1,
                "amount_total": 28.0,
                "total_lloguers": 0.0,
                "pie_total": 28.0,
                "pie_regulats": 0.0,
                "pie_impostos": 0.0,
                "pie_costos": 28.0,
                "rep_BOE": {"i": 39.44, "c": 40.33, "o": 20.23},
            },
        )

    def test__som_report_comp_amount_destination__with_altres_lines(self):

        f_id = self.get_fixture("giscedata_facturacio", "factura_0008")
        product_obj = self.model("product.product")
        product_id = product_obj.search(self.cursor, self.uid, [], limit=1)[0]

        product_obj.write(
            self.cursor,
            self.uid,
            product_id,
            {
                "default_code": "AAA",
            },
        )

        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "lloguer")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {"data_desde": "2012-09-01", "tipus": "altres", "product_id": product_id},
        )

        result = self.r_obj.get_component_amount_destination_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "is_visible": True,
                "factura_id": 14,
                "amount_total": 547.36,
                "total_lloguers": 0.0,
                "pie_total": 547.36,
                "pie_regulats": 3.0,
                "pie_impostos": 0.0,
                "pie_costos": 544.36,
                "rep_BOE": {"i": 39.44, "c": 40.33, "o": 20.23},
            },
        )


class Tests_FacturacioFacturaReport_reactive_readings_table(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "is_visible_reactive_and_maximeter",
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "is_visible_reactive"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    def test__som_report_comp_reactive_readings_table__with_readings(
        self,
        get_readings_data_mock_function,
        is_visible_reactive_mock_function,
        is_visible_reactive_and_maximeter_mock_function,
    ):
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )
        is_visible_reactive_mock_function.return_value = True
        is_visible_reactive_and_maximeter_mock_function.return_value = False

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_reactive_readings_table_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "visible_side_by_side": "",
                "is_visible": True,
                "periodes_r": 2,
                "lectures_r": 6,
                "lectures_real_r": 10,
                "total_lectures_r": 14,
            },
        )


class Tests_FacturacioFacturaReport_maximeter_readings_table(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "is_visible_reactive_and_maximeter",
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "is_visible_reactive"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    def test__som_report_comp_maximeter_readings_table__with_readings_without_exces_potencia(
        self,
        get_readings_data_mock_function,
        is_visible_reactive_mock_function,
        is_visible_reactive_and_maximeter_mock_function,
    ):
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )
        is_visible_reactive_mock_function.return_value = True
        is_visible_reactive_and_maximeter_mock_function.return_value = False

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_maximeter_readings_table_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "visible_side_by_side": "",
                "is_visible": True,
                "periodes_r": 2,
                "has_exces_potencia": 0,
                "exces_m": [],
                "periodes_m": [],
                "lectures_m": [],
                "fact_potencia": {},
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport,
        "is_visible_reactive_and_maximeter",
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "is_visible_reactive"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_readings_data"
    )
    def test__som_report_comp_maximeter_readings_table__with_readings_with_exces_potencia(
        self,
        get_readings_data_mock_function,
        is_visible_reactive_mock_function,
        is_visible_reactive_and_maximeter_mock_function,
    ):
        get_readings_data_mock_function.return_value = (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
        )
        is_visible_reactive_mock_function.return_value = True
        is_visible_reactive_and_maximeter_mock_function.return_value = False

        f_id = self.get_fixture("giscedata_facturacio", "factura_0008")

        l_ids = self.linia_f_obj.search(
            self.cursor, self.uid, [("factura_id", "=", f_id), ("tipus", "=", "lloguer")]
        )

        self.linia_f_obj.write(
            self.cursor,
            self.uid,
            l_ids,
            {
                "data_desde": "2012-09-01",
                "tipus": "exces_potencia",
            },
        )

        result = self.r_obj.get_component_maximeter_readings_table_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "visible_side_by_side": "",
                "is_visible": True,
                "periodes_r": 2,
                "has_exces_potencia": 1,
                "exces_m": [(60.0, 3.0)],
                "periodes_m": [u"P1"],
                "lectures_m": [(u"P1", 6.0, 0.0)],
                "fact_potencia": {u"P1": 6.928},
            },
        )


class Tests_FacturacioFacturaReport_invoice_info(Tests_FacturacioFacturaReport_base):
    def test__som_report_comp_invoice_info__without_agreement(self):

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        self.factura_obj.browse(self.cursor, self.uid, f_id)

        self.factura_obj.write(
            self.cursor, self.uid, f_id, {"date_due": "01/01/2016", "number": "0001/F"}
        )

        result = self.r_obj.get_component_invoice_info_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "has_agreement_partner": False,
                "amount_total": 28.0,
                "type": u"out_invoice",
                "number": u"0001/F",
                "ref": False,
                "ref_number": False,
                "date_invoice": "01/03/2016",
                "start_date": "01/01/2016",
                "end_date": "29/02/2016",
                "contract_number": u"0001C",
                "address": u"carrer inventat, 1 1 1 1 aclaridor 00001 (Poble de Prova)",
                "due_date": "01/01/2016",
            },
        )


class Tests_FacturacioFacturaReport_invoice_summary(Tests_FacturacioFacturaReport_base):
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_extra_energy_lines"
    )
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_extra_reactive_lines"
    )
    @mock.patch.object(giscedata_facturacio_report, "te_autoconsum")
    def test__som_report_comp_invoice_summary__only_energy(
        self, te_autoconsum_mock_function, get_extra_energy_lines_mock_function, get_extra_reactive_lines_mock_function  # noqa: E501
    ):
        te_autoconsum_mock_function.return_value = False
        get_extra_energy_lines_mock_function.return_value = []
        get_extra_reactive_lines_mock_function.return_value = []

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_component_invoice_summary_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "total_exces_consumida": 0.0,
                "has_exces_potencia": False,
                "total_energy": 28.0,
                "total_power": 0.0,
                "total_ractive": 0.0,
                "total_rent": 0.0,
                "total_amount": 28.0,
                "has_autoconsum": False,
                "autoconsum_total_compensada": 0,
                "impostos": {},
                "iese": 0,
                "donatiu": 0,
                "total_bosocial": 0,
                "total_altres": 0,
            },
        )


class Tests_FacturacioFacturaReport_partner_info(Tests_FacturacioFacturaReport_base):
    @classmethod
    def setUpClass(cls):
        addon_path = os.path.dirname(os.path.dirname(__file__))
        component_path = os.path.join(
            addon_path, "report", "components", "partner_info"
        )
        template_path = os.path.join(
            component_path, "partner_info.mako"
        )
        with open(template_path, "r") as template_file:
            cls.partner_info_template = Template(
                template_file.read(),
                lookup=TemplateLookup(directories=[component_path]),
                input_encoding="utf-8",
            )

    def render_partner_info(self, partner_info):
        partner_info.update({
            "pol_name": u"Test owner",
            "vat": u"12345678A",
        })
        return self.partner_info_template.render_unicode(
            pi=ns(partner_info),
            _=lambda value: value,
        )

    def test__som_report_comp_partner_info__recurrent_card(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        f.is_recurrent_card_payment = True
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid
        card_pol = mock.Mock(
            creditcard=mock.Mock(masked_number=u"4111 1111 1111 1234")
        )
        component_pol = mock.Mock()
        component_pol.payment_mode_id.bank_id.iban = u"ES00"
        component_pol.titular.name = u"Test"
        component_pol.titular.vat = u"ES00000000"
        component_pol.tipo_pago.code = "DOMICILIACIO"
        with mock.patch.object(
                self.polissa_obj, "browse", return_value=card_pol) as browse:
            result = self.r_obj.get_component_partner_info_data(f, component_pol)

        browse.assert_called_once_with(
            self.cursor, self.uid, f.polissa_id.id,
            context={"date": f.date_invoice}
        )
        self.assertTrue(result["is_recurrent_card_payment"])
        self.assertEquals(result["masked_card_number"], u"**** **** **** 1234")

    @mock.patch.object(giscedata_facturacio_report, "datetime")
    def test__get_recurrent_card_payment_data__without_invoice_date(self, datetime_mock):
        fact = mock.Mock(is_recurrent_card_payment=True, date_invoice=False)
        fact.polissa_id.id = 42
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid
        datetime_mock.today.return_value.strftime.return_value = "2026-03-09"
        pol = mock.Mock(creditcard=False)

        with mock.patch.object(self.polissa_obj, "browse", return_value=pol) as browse:
            result = self.r_obj.get_recurrent_card_payment_data(fact)

        browse.assert_called_once_with(
            self.cursor, self.uid, 42, context={"date": "2026-03-09"}
        )
        self.assertEquals(result, (True, u""))

    def test__som_report_comp_partner_info__masks_existing_card_format(self):
        result = self.r_obj.get_masked_card_number(u"411111******1234")

        self.assertEquals(result, u"**** **** **** 1234")

    def test__som_report_comp_partner_info__recurrent_card_template(self):
        output = self.render_partner_info({
            "is_out_refund": False,
            "is_recurrent_card_payment": True,
            "masked_card_number": u"**** 1234",
            "bank_name": u"evil bank",
            "cc_name": u"ES12 3456 7890 1234",
            "payment_type": u"COBRAMENT_RECURRENT_TARGETA",
        })

        self.assertIn(u"Targeta:", output)
        self.assertIn(u"**** 1234", output)
        self.assertIn(
            u"L'import d'aquesta factura es carregarà a la teva targeta. "
            u"El seu pagament queda justificat amb l'apunt bancari o "
            u"comprovant de la transacció.", output
        )
        self.assertNotIn(u"Entitat bancària:", output)
        self.assertNotIn(u"Núm. compte bancari:", output)
        self.assertNotIn(u"evil bank", output)
        self.assertNotIn(u"ES12 3456 7890 1234", output)
        self.assertNotIn(u"carregarà al teu compte", output)

    def test__som_report_comp_partner_info__recurrent_card_template_without_card(self):
        output = self.render_partner_info({
            "is_out_refund": False,
            "is_recurrent_card_payment": True,
            "masked_card_number": u"",
            "bank_name": u"evil bank",
            "cc_name": u"ES12 3456 7890 1234",
            "payment_type": u"COBRAMENT_RECURRENT_TARGETA",
        })

        self.assertIn(u"Targeta:", output)
        self.assertNotIn(u"evil bank", output)
        self.assertNotIn(u"ES12 3456 7890 1234", output)
        self.assertNotIn(u"carregarà al teu compte", output)

    def test__som_report_comp_partner_info__recurrent_card_template_hides_sensitive_values(self):
        output = self.render_partner_info({
            "is_out_refund": False,
            "is_recurrent_card_payment": True,
            "masked_card_number": u"**** 1234",
            "bank_name": u"",
            "cc_name": u"",
            "payment_type": u"COBRAMENT_RECURRENT_TARGETA",
            "pan": u"4111111111111111",
            "token": u"card-token-secret",
            "expiry": u"12/30",
        })

        self.assertIn(u"**** 1234", output)
        self.assertNotIn(u"4111111111111111", output)
        self.assertNotIn(u"card-token-secret", output)
        self.assertNotIn(u"12/30", output)

    def test__som_report_comp_partner_info__direct_debit_template(self):
        output = self.render_partner_info({
            "is_out_refund": False,
            "is_recurrent_card_payment": False,
            "masked_card_number": u"",
            "bank_name": u"evil bank",
            "cc_name": u"**** 1234",
            "payment_type": u"DOMICILIACIO",
        })

        self.assertIn(u"Entitat bancària:", output)
        self.assertIn(u"evil bank", output)
        self.assertIn(u"Núm. compte bancari:", output)
        self.assertIn(u"**** 1234", output)
        self.assertIn(u"carregarà al teu compte", output)
        self.assertNotIn(u"Targeta:", output)

    def test__som_report_comp_partner_info__transfer_template(self):
        output = self.render_partner_info({
            "is_out_refund": False,
            "is_recurrent_card_payment": False,
            "masked_card_number": u"",
            "bank_name": u"TRANSFERÈNCIA",
            "cc_name": u"ES12 3456 7890 1234",
            "payment_type": u"TRANSFERENCIA_CSB",
        })

        self.assertIn(u"Entitat bancària:", output)
        self.assertIn(u"TRANSFERÈNCIA", output)
        self.assertIn(u"Núm. compte bancari:", output)
        self.assertIn(u"ES12 3456 7890 1234", output)
        self.assertIn(u"transferència bancària al compte indicat", output)
        self.assertNotIn(u"Targeta:", output)

    def test__som_report_comp_partner_info__recurrent_card_without_card(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        f.is_recurrent_card_payment = True
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid

        with mock.patch.object(
                self.polissa_obj, "browse", return_value=mock.Mock(creditcard=False)):
            result = self.r_obj.get_recurrent_card_payment_data(f)

        self.assertEquals(result, (True, u""))

    def test__som_report_comp_partner_info(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        partner_bank_id = self.partner_bank_obj.search(self.cursor, self.uid, [], limit=1)[0]
        self.partner_bank_obj.write(
            self.cursor,
            self.uid,
            partner_bank_id,
            {
                "name": "evil bank",
                "iban": "ES12 3456 7890 1234 1234 1234",
            },
        )

        f = self.factura_obj.browse(self.cursor, self.uid, f_id)
        self.payment_type_obj.write(
            self.cursor, self.uid, f.polissa_id.tipo_pago.id, {"code": "TRANSFERENCIA_SBC"}
        )
        self.factura_obj.write(self.cursor, self.uid, f_id, {"partner_bank": partner_bank_id})

        result = self.r_obj.get_component_partner_info_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "pol_name": u"Gil, Pere",
                "vat": u"13900056Y",
                "is_out_refund": False,
                "payment_type": u"TRANSFERENCIA_SBC",
                "cc_name": u"**** **** **** **** **** 1234",
                "bank_name": u"",
                "is_recurrent_card_payment": False,
                "masked_card_number": u"",
            },
        )


class Tests_FacturacioFacturaReport_invoice_details_td(Tests_FacturacioFacturaReport_base):

    # TODO
    # get_matrix_show_periods
    # get_component_invoice_details_td_data
    # get_sub_component_invoice_details_td_power_data
    # get_sub_component_invoice_details_td_power_tolls_data
    # get_sub_component_invoice_details_td_power_charges_data
    # get_component_invoice_details_info_td_data

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    def test__get_sub_component_invoice_details_td_power_tolls_data_dummy(
        self, get_tarifa_elect_atr_mock_function
    ):
        get_tarifa_elect_atr_mock_function.return_value = "res_id"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_sub_component_invoice_details_td_power_tolls_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "showing_periods": ["P1", "P2", "P3", "P4", "P5", "P6"],
                "dies_any": 0,
                "dies": 0,
                "iva_column": False,
                "total": 0,
                "is_visible": False,
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_tarifa_elect_atr"
    )
    def test__get_sub_component_invoice_details_td_power_charges_data_dummy(
        self, get_tarifa_elect_atr_mock_function
    ):
        get_tarifa_elect_atr_mock_function.return_value = "res_id"

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        result = self.r_obj.get_sub_component_invoice_details_td_power_charges_data(
            discount={"is_visible": False}, **self.bfp(f_id)
        )

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "showing_periods": ["P1", "P2", "P3", "P4", "P5", "P6"],
                "dies_any": 0,
                "dies": 0,
                "header_multi": 2,
                "iva_column": False,
                "total": 0,
                "is_visible": False,
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "is_2XTD")
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_invoice_details_td_2_power_lines_2_periods_1_block(
        self, get_atr_price_mock_function, is_2XTD_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0
        is_2XTD_mock_function.return_value = True

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        fact_pol = self.bfp(f_id)
        result = self.r_obj.get_sub_component_invoice_details_td(
            fact_pol["fact"], fact_pol["pol"], fact_pol["fact"].linies_potencia
        )
        self.assertEquals(
            result,
            [
                {
                    "P1": {
                        "quantity": 1,
                        "atr_price": 10.0,
                        "price_subtotal": 1.0,
                        "price_unit_multi": 1.0,
                        "price_unit": 1.0,
                        "extra": 1.0,
                    },
                    "P2": {
                        "quantity": 1,
                        "atr_price": 10.0,
                        "price_subtotal": 1.0,
                        "price_unit_multi": 1.0,
                        "price_unit": 1.0,
                        "extra": 1.0,
                    },
                    "multi": 1.0,
                    "days_per_year": 365,
                    "total": 2.0,
                    "origin": "sense lectura",
                    "data": "2021-06-01",
                    "days": 30,
                    "date_from": "01/06/2021",
                    "date_to": "30/06/2021",
                    "date_to_d": "2021-06-30",
                    "iva": "",
                }
            ],
        )

    @mock.patch.object(giscedata_facturacio_report, "is_2XTD")
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_invoice_details_td_data_4_power_lines_2_periods_2_blocks(
        self, get_atr_price_mock_function, is_2XTD_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0
        is_2XTD_mock_function.return_value = True

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-31",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-31",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        result = self.r_obj.get_sub_component_invoice_details_td_power_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "header_multi": 6,
                "showing_periods": ["P1", "P2", "P3"],
                "iva_column": False,
                "power_lines_data": [
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P2": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1.0,
                        "days_per_year": 365,
                        "total": 2.0,
                        "origin": "sense lectura",
                        "data": "2021-05-01",
                        "days": 31,
                        "date_from": "01/05/2021",
                        "date_to": "31/05/2021",
                        "date_to_d": "2021-05-31",
                        "iva": "",
                    },
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P2": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1.0,
                        "days_per_year": 365,
                        "total": 2.0,
                        "origin": "sense lectura",
                        "data": "2021-06-01",
                        "days": 30,
                        "date_from": "01/06/2021",
                        "date_to": "30/06/2021",
                        "date_to_d": "2021-06-30",
                        "iva": "",
                    },
                ],
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "is_2XTD")
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_invoice_details_td_data_4_power_lines_2_periods_2_blocks_incomplete(
        self, get_atr_price_mock_function, is_2XTD_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0
        is_2XTD_mock_function.return_value = True

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-31",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        result = self.r_obj.get_sub_component_invoice_details_td_power_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "header_multi": 6,
                "showing_periods": ["P1", "P2", "P3"],
                "iva_column": False,
                "power_lines_data": [
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P2": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1.0,
                        "days_per_year": 365,
                        "total": 2.0,
                        "origin": "sense lectura",
                        "data": "2021-05-01",
                        "days": 61,
                        "date_from": "01/05/2021",
                        "date_to": "31/05/2021",
                        "date_to_d": "2021-05-31",
                        "iva": "",
                    },
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1.0,
                        "days_per_year": 365,
                        "total": 1.0,
                        "origin": "sense lectura",
                        "data": "2021-06-01",
                        "days": 30,
                        "date_from": "01/06/2021",
                        "date_to": "30/06/2021",
                        "date_to_d": "2021-06-30",
                        "iva": "",
                    },
                ],
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "is_2XTD")
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_invoice_details_td_data_4_power_lines_3_periods_2_blocks_incomplete(
        self, get_atr_price_mock_function, is_2XTD_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0
        is_2XTD_mock_function.return_value = True

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-31",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P3",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        result = self.r_obj.get_sub_component_invoice_details_td_power_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "header_multi": 6,
                "showing_periods": ["P1", "P2", "P3"],
                "iva_column": False,
                "power_lines_data": [
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P2": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P3": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1.0,
                        "days_per_year": 365,
                        "total": 3.0,
                        "origin": "sense lectura",
                        "data": "2021-05-01",
                        "days": 61,
                        "date_from": "01/05/2021",
                        "date_to": "31/05/2021",
                        "date_to_d": "2021-05-31",
                        "iva": "",
                    },
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1.0,
                        "days_per_year": 365,
                        "total": 1.0,
                        "origin": "sense lectura",
                        "data": "2021-06-01",
                        "days": 30,
                        "date_from": "01/06/2021",
                        "date_to": "30/06/2021",
                        "date_to_d": "2021-06-30",
                        "iva": "",
                    },
                ],
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "is_2XTD")
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_invoice_details_td_power_data_6_power_lines_6_periods_1_block(
        self, get_atr_price_mock_function, is_2XTD_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0
        is_2XTD_mock_function.return_value = False

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P3",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P4",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P5",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P6",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        result = self.r_obj.get_sub_component_invoice_details_td_power_data(**self.bfp(f_id))
        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "header_multi": 3,
                "showing_periods": ["P1", "P2", "P3", "P4", "P5", "P6"],
                "iva_column": False,
                "power_lines_data": [
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P2": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P3": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P4": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P5": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P6": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "iva": "",
                        "multi": 1,
                        "days_per_year": 365,
                        "total": 6.0,
                        "origin": "sense lectura",
                        "data": "2021-06-01",
                        "days": 30,
                        "date_from": "01/06/2021",
                        "date_to": "30/06/2021",
                        "date_to_d": "2021-06-30",
                    },
                ],
            },
        )

    @mock.patch.object(giscedata_facturacio_report, "is_2XTD")
    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_invoice_details_td_power_data_12_power_lines_6_periods_2_block(
        self, get_atr_price_mock_function, is_2XTD_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0
        is_2XTD_mock_function.return_value = False

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P3",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P4",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P5",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P6",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 0,
                "account_id": 1,
                "data_desde": "2021-05-01",
                "data_fins": "2021-05-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P1",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P2",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P3",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P4",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P5",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "P6",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": 1,
                "account_id": 1,
                "data_desde": "2021-06-01",
                "data_fins": "2021-06-30",
            },
        )

        result = self.r_obj.get_sub_component_invoice_details_td_power_data(**self.bfp(f_id))

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                "header_multi": 6,
                "showing_periods": ["P1", "P2", "P3", "P4", "P5", "P6"],
                "iva_column": False,
                "power_lines_data": [
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P2": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P3": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P4": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P5": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P6": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1,
                        "days_per_year": 365,
                        "total": 6.0,
                        "origin": "sense lectura",
                        "data": "2021-05-01",
                        "days": 30,
                        "date_from": "01/05/2021",
                        "date_to": "30/05/2021",
                        "date_to_d": "2021-05-30",
                        "iva": "",
                    },
                    {
                        "P1": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P2": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P3": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P4": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P5": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "P6": {
                            "extra": 1.0,
                            "price_unit": 1.0,
                            "price_subtotal": 1.0,
                            "price_unit_multi": 1.0,
                            "atr_price": 10.0,
                            "quantity": 1.0,
                        },
                        "multi": 1,
                        "days_per_year": 365,
                        "total": 6.0,
                        "origin": "sense lectura",
                        "data": "2021-06-01",
                        "days": 30,
                        "date_from": "01/06/2021",
                        "date_to": "30/06/2021",
                        "date_to_d": "2021-06-30",
                        "iva": "",
                    },
                ],
            },
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_expedient_data__no_f1(
        self, get_atr_price_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        data = self.bfp(f_id)
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid

        with self.assertRaises(Exception) as context:
            self.r_obj.get_sub_component_expedient_data(data['fact'], data['pol'], [])

        msg = u"No s'han trobats F1's d'expedient de anomalia/frau al generar pdf per"
        self.assertTrue(msg in context.exception.message)

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_expedient_data__find_the_f1_but_empty(
        self, get_atr_price_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0

        extra_obj = self.model("giscedata.facturacio.extra")
        f1_obj = self.model("giscedata.facturacio.importacio.linia")
        f1_extra_obj = self.model("giscedata.facturacio.importacio.linia.extra")

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.factura_obj.browse(
            self.cursor,
            self.uid,
            f_id
        )
        pol = self.polissa_obj.browse(
            self.cursor,
            self.uid,
            fact.polissa_id.id
        )

        origin = 'expedient de anomalia/frau 12345'
        expedient = "12345"

        extra_id = extra_obj.create(
            self.cursor,
            self.uid,
            {
                "polissa_id": pol.id,
                "factura_ids": [(6, 0, [f_id])],
                "factura_linia_ids": [],
                "price_unit": 123,
                "date_from": fact.data_inici,
                "date_to": fact.data_final,
            },
        )

        f1_id = f1_obj.search(self.cursor, self.uid, [])[0]
        f1_obj.write(
            self.cursor,
            self.uid,
            f1_id,
            {
                "cups_id": pol.cups.id,
                "invoice_number_text": origin,
                "type_factura": "C",
                "num_expedient": expedient,
            }
        )

        f1_extra_obj.create(
            self.cursor,
            self.uid,
            {
                "extra_id": extra_id,
                "linia_id": f1_id,
            },
        )

        data = self.bfp(f_id)
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid
        result = self.r_obj.get_sub_component_expedient_data(data['fact'], data['pol'], [])

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                'energy_lines_data': [],
                'tipus': '11',
                'expedient': expedient
            }
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_expedient_data__find_the_f1_wrong_type(
        self, get_atr_price_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0

        extra_obj = self.model("giscedata.facturacio.extra")
        f1_obj = self.model("giscedata.facturacio.importacio.linia")
        f1_extra_obj = self.model("giscedata.facturacio.importacio.linia.extra")

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.factura_obj.browse(
            self.cursor,
            self.uid,
            f_id
        )
        pol = self.polissa_obj.browse(
            self.cursor,
            self.uid,
            fact.polissa_id.id
        )

        origin = 'expedient de anomalia/frau 12345'
        expedient = "12345"

        l0_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "cosa rara",
                "quantity": 1.0,
                "price_subtotal": 10.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "lloguer",
                "product_id": 0,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l_ids = [l0_id]
        l_data = self.linia_f_obj.browse(
            self.cursor,
            self.uid,
            l_ids
        )

        extra_id = extra_obj.create(
            self.cursor,
            self.uid,
            {
                "polissa_id": pol.id,
                "factura_ids": [(6, 0, [f_id])],
                "factura_linia_ids": [(6, 0, l_ids)],
                "price_unit": 123,
                "date_from": fact.data_inici,
                "date_to": fact.data_final,
            },
        )

        f1_id = f1_obj.search(self.cursor, self.uid, [])[0]
        f1_obj.write(
            self.cursor,
            self.uid,
            f1_id,
            {
                "cups_id": pol.cups.id,
                "invoice_number_text": origin,
                "type_factura": "C",
                "num_expedient": expedient,
            }
        )

        f1_extra_obj.create(
            self.cursor,
            self.uid,
            {
                "extra_id": extra_id,
                "linia_id": f1_id,
            },
        )

        data = self.bfp(f_id)
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid

        with self.assertRaises(Exception) as context:
            self.r_obj.get_sub_component_expedient_data(data['fact'], data['pol'], l_data)

        msg = u"Factura amb linies complementaries de tipus desconegut"
        self.assertTrue(msg in context.exception.message)

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_expedient_data__energy_data(
        self, get_atr_price_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0

        prod_obj = self.model("product.product")
        extra_obj = self.model("giscedata.facturacio.extra")
        f1_obj = self.model("giscedata.facturacio.importacio.linia")
        f1_extra_obj = self.model("giscedata.facturacio.importacio.linia.extra")

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.factura_obj.browse(
            self.cursor,
            self.uid,
            f_id
        )
        pol = self.polissa_obj.browse(
            self.cursor,
            self.uid,
            fact.polissa_id.id
        )

        p1_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P1")])[0]
        p2_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P2")])[0]
        p3_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P3")])[0]
        p4_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P4")])[0]
        p5_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P5")])[0]
        p6_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P6")])[0]

        origin = 'expedient de anomalia/frau 12345'
        expedient = "12345"

        l1_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 1.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l2_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 2.0,
                "price_unit_multi": 2,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p2_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l3_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 3.0,
                "price_unit_multi": 3,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l4_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 4.0,
                "price_unit_multi": 4,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p4_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l5_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 5.0,
                "price_unit_multi": 5,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p5_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l6_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 6.0,
                "price_unit_multi": 6,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p6_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )

        l_ids = [l1_id, l2_id, l3_id, l4_id, l5_id, l6_id]
        l_data = self.linia_f_obj.browse(
            self.cursor,
            self.uid,
            l_ids
        )

        extra_id = extra_obj.create(
            self.cursor,
            self.uid,
            {
                "polissa_id": pol.id,
                "factura_ids": [(6, 0, [f_id])],
                "factura_linia_ids": [(6, 0, l_ids)],
                "price_unit": 123,
                "date_from": fact.data_inici,
                "date_to": fact.data_final,
            },
        )

        f1_id = f1_obj.search(self.cursor, self.uid, [])[0]
        f1_obj.write(
            self.cursor,
            self.uid,
            f1_id,
            {
                "cups_id": pol.cups.id,
                "invoice_number_text": origin,
                "type_factura": "C",
                "num_expedient": expedient,
            }
        )

        f1_extra_obj.create(
            self.cursor,
            self.uid,
            {
                "extra_id": extra_id,
                "linia_id": f1_id,
            },
        )

        data = self.bfp(f_id)
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid

        result = self.r_obj.get_sub_component_expedient_data(data['fact'], data['pol'], l_data)

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                'energy_lines_data': [
                    {
                        'P1': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 1.0,
                            'price_unit_multi': 1.0,
                            'tolls': 10.0,
                            'charges': 10.0,
                            'quantity': 1.0
                        },
                        'P2': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 4.0,
                            'price_unit_multi': 2.0,
                            'tolls': 20.0,
                            'charges': 20.0,
                            'quantity': 2.0
                        },
                        'P3': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 9.0,
                            'price_unit_multi': 3.0,
                            'tolls': 30.0,
                            'charges': 30.0,
                            'quantity': 3.0
                        },
                        'P4': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 16.0,
                            'price_unit_multi': 4.0,
                            'tolls': 40.0,
                            'charges': 40.0,
                            'quantity': 4.0
                        },
                        'P5': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 25.0,
                            'price_unit_multi': 5.0,
                            'tolls': 50.0,
                            'charges': 50.0,
                            'quantity': 5.0
                        },
                        'P6': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 36.0,
                            'price_unit_multi': 6.0,
                            'tolls': 60.0,
                            'charges': 60.0,
                            'quantity': 6.0
                        },
                        'iva': '',
                        'data_fi': fact.data_final,
                        'data_inici': fact.data_inici,
                        'units': 'kWh',
                        'total': 1 + 2 * 2 + 3 * 3 + 4 * 4 + 5 * 5 + 6 * 6,
                        'type': 'energia'
                    }
                ],
                'tipus': '11',
                'expedient': expedient
            }
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_expedient_data__full_data(
        self, get_atr_price_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0

        prod_obj = self.model("product.product")
        extra_obj = self.model("giscedata.facturacio.extra")
        f1_obj = self.model("giscedata.facturacio.importacio.linia")
        f1_extra_obj = self.model("giscedata.facturacio.importacio.linia.extra")

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.factura_obj.browse(
            self.cursor,
            self.uid,
            f_id
        )
        pol = self.polissa_obj.browse(
            self.cursor,
            self.uid,
            fact.polissa_id.id
        )

        d_final = datetime.strptime(fact.data_final, "%Y-%m-%d")
        d_inici = datetime.strptime(fact.data_inici, "%Y-%m-%d")
        hdays = (d_final - d_inici).days // 2
        data_mid = (d_inici + timedelta(days=hdays)).strftime("%Y-%m-%d")
        data_mid1 = (d_inici + timedelta(days=hdays + 1)).strftime("%Y-%m-%d")

        p1_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P1")])[0]
        p2_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P2")])[0]
        p3_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P3")])[0]
        p4_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P4")])[0]
        p5_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P5")])[0]
        p6_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P6")])[0]

        origin = 'expedient de anomalia/frau 12345'
        expedient = "12345"

        l1_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 1.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": data_mid,
            },
        )
        l2_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Energia d'expedient",
                "quantity": 2.0,
                "price_unit_multi": 2,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p2_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": data_mid,
            },
        )
        l3_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia cosa rara d'expedient",
                "quantity": 3.0,
                "price_unit_multi": 3,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": data_mid,
            },
        )
        l4_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 4.0,
                "price_unit_multi": 4,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l5_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 5.0,
                "price_unit_multi": 5,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p2_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l6_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 6.0,
                "price_unit_multi": 6,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l7_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia potencia d'expedient",
                "quantity": 1.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l8_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Potencia d'expedient",
                "quantity": 2.0,
                "price_unit_multi": 2,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p2_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l9_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia cosa rara d'expedient",
                "quantity": 3.0,
                "price_unit_multi": 3,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l10_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia reactiva d'expedient",
                "quantity": 4.0,
                "price_unit_multi": 4,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": p4_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l11_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Reactiva d'expedient",
                "quantity": 5.0,
                "price_unit_multi": 5,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p5_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l12_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia reactiva d'expedient",
                "quantity": 6.0,
                "price_unit_multi": 6,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": p6_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l13_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia reactiva d'expedient",
                "quantity": 1.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": data_mid,
            },
        )
        l14_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Reactiva d'expedient",
                "quantity": 3.0,
                "price_unit_multi": 3,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": data_mid,
            },
        )

        l_ids = [l1_id, l2_id, l3_id, l4_id, l5_id, l6_id, l7_id,
                 l8_id, l9_id, l10_id, l11_id, l12_id, l13_id, l14_id]
        l_data = self.linia_f_obj.browse(
            self.cursor,
            self.uid,
            l_ids
        )

        extra_id = extra_obj.create(
            self.cursor,
            self.uid,
            {
                "polissa_id": pol.id,
                "factura_ids": [(6, 0, [f_id])],
                "factura_linia_ids": [(6, 0, l_ids)],
                "price_unit": 123,
                "date_from": fact.data_inici,
                "date_to": fact.data_final,
            },
        )

        f1_id = f1_obj.search(self.cursor, self.uid, [])[0]
        f1_obj.write(
            self.cursor,
            self.uid,
            f1_id,
            {
                "cups_id": pol.cups.id,
                "invoice_number_text": origin,
                "type_factura": "C",
                "num_expedient": expedient,
            }
        )

        f1_extra_obj.create(
            self.cursor,
            self.uid,
            {
                "extra_id": extra_id,
                "linia_id": f1_id,
            },
        )

        data = self.bfp(f_id)
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid

        result = self.r_obj.get_sub_component_expedient_data(data['fact'], data['pol'], l_data)

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                'energy_lines_data': [
                    {
                        'P1': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 1.0,
                            'price_unit_multi': 1.0,
                            'tolls': 10.0,
                            'charges': 10.0,
                            'quantity': 1.0
                        },
                        'P2': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 4.0,
                            'price_unit_multi': 2.0,
                            'tolls': 20.0,
                            'charges': 20.0,
                            'quantity': 2.0
                        },
                        'P3': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 9.0,
                            'price_unit_multi': 3.0,
                            'tolls': 30.0,
                            'charges': 30.0,
                            'quantity': 3.0
                        },
                        'iva': '',
                        'data_inici': fact.data_inici,
                        'data_fi': data_mid,
                        'units': 'kWh',
                        'total': 1 + 2 * 2 + 3 * 3,
                        'type': 'energia'
                    }, {
                        'P1': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 16.0,
                            'price_unit_multi': 4.0,
                            'tolls': 40.0,
                            'charges': 40.0,
                            'quantity': 4.0
                        },
                        'P2': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 25.0,
                            'price_unit_multi': 5.0,
                            'tolls': 50.0,
                            'charges': 50.0,
                            'quantity': 5.0
                        },
                        'P3': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 36.0,
                            'price_unit_multi': 6.0,
                            'tolls': 60.0,
                            'charges': 60.0,
                            'quantity': 6.0
                        },
                        'iva': '',
                        'data_inici': data_mid1,
                        'data_fi': fact.data_final,
                        'units': 'kWh',
                        'total': 4 * 4 + 5 * 5 + 6 * 6,
                        'type': 'energia'
                    }, {
                        'P1': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 1.0,
                            'price_unit_multi': 1.0,
                            'tolls': 10.0,
                            'charges': 10.0,
                            'quantity': 1.0
                        },
                        'P2': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 4.0,
                            'price_unit_multi': 2.0,
                            'tolls': 20.0,
                            'charges': 20.0,
                            'quantity': 2.0
                        },
                        'P3': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 9.0,
                            'price_unit_multi': 3.0,
                            'tolls': 30.0,
                            'charges': 30.0,
                            'quantity': 3.0
                        },
                        'iva': '',
                        'data_inici': fact.data_inici,
                        'data_fi': fact.data_final,
                        'units': 'kW',
                        'total': 1 + 2 * 2 + 3 * 3,
                        'type': 'potencia'
                    }, {
                        'P1': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 1.0,
                            'price_unit_multi': 1.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 1.0
                        },
                        'P3': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 9.0,
                            'price_unit_multi': 3.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 3.0
                        },
                        'iva': '',
                        'data_inici': fact.data_inici,
                        'data_fi': data_mid,
                        'units': 'kVArh',
                        'total': 1 + 3 * 3,
                        'type': 'reactiva'
                    }, {
                        'P4': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 16.0,
                            'price_unit_multi': 4.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 4.0
                        },
                        'P5': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 25.0,
                            'price_unit_multi': 5.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 5.0
                        },
                        'P6': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 36.0,
                            'price_unit_multi': 6.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 6.0
                        },
                        'iva': '',
                        'data_inici': data_mid1,
                        'data_fi': fact.data_final,
                        'units': 'kVArh',
                        'total': 4 * 4 + 5 * 5 + 6 * 6,
                        'type': 'reactiva'
                    }
                ],
                'tipus': '11',
                'expedient': expedient
            }
        )

    @mock.patch.object(
        giscedata_facturacio_report.GiscedataFacturacioFacturaReport, "get_atr_price"
    )
    def test__get_sub_component_expedient_data__accumulative_data(
        self, get_atr_price_mock_function
    ):
        get_atr_price_mock_function.return_value = 10.0

        prod_obj = self.model("product.product")
        extra_obj = self.model("giscedata.facturacio.extra")
        f1_obj = self.model("giscedata.facturacio.importacio.linia")
        f1_extra_obj = self.model("giscedata.facturacio.importacio.linia.extra")

        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        fact = self.factura_obj.browse(
            self.cursor,
            self.uid,
            f_id
        )
        pol = self.polissa_obj.browse(
            self.cursor,
            self.uid,
            fact.polissa_id.id
        )

        d_final = datetime.strptime(fact.data_final, "%Y-%m-%d")
        d_inici = datetime.strptime(fact.data_inici, "%Y-%m-%d")
        hdays = (d_final - d_inici).days // 2
        data_mid = (d_inici + timedelta(days=hdays)).strftime("%Y-%m-%d")
        data_mid1 = (d_inici + timedelta(days=hdays + 1)).strftime("%Y-%m-%d")

        p1_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P1")])[0]
        p2_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P2")])[0]
        p3_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P3")])[0]
        p4_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P4")])[0]
        p5_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P5")])[0]
        p6_id = prod_obj.search(self.cursor, self.uid, [("name", "=", "P6")])[0]

        origin = 'expedient de anomalia/frau 12345'
        expedient = "12345"

        l1_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 1.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l2_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Energia d'expedient",
                "quantity": 2.0,
                "price_unit_multi": 2,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p2_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l3_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia cosa rara d'expedient",
                "quantity": 3.0,
                "price_unit_multi": 3,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l4_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 4.0,
                "price_unit_multi": 4,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l5_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 5.0,
                "price_unit_multi": 5,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p2_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l6_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia energia d'expedient",
                "quantity": 6.0,
                "price_unit_multi": 6,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "energia",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l7_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia potencia d'expedient",
                "quantity": 1.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l8_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Potencia d'expedient",
                "quantity": 2.0,
                "price_unit_multi": 2,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p2_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l9_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia cosa rara d'expedient",
                "quantity": 3.0,
                "price_unit_multi": 3,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "potencia",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": fact.data_final,
            },
        )
        l10_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia reactiva d'expedient",
                "quantity": 4.0,
                "price_unit_multi": 4,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": p4_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l11_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Reactiva d'expedient",
                "quantity": 5.0,
                "price_unit_multi": 5,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p5_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l12_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia reactiva d'expedient",
                "quantity": 6.0,
                "price_unit_multi": 6,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": p6_id,
                "account_id": 1,
                "data_desde": data_mid1,
                "data_fins": fact.data_final,
            },
        )
        l13_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia reactiva d'expedient",
                "quantity": 1.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": p1_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": data_mid,
            },
        )
        l14_id = self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "linia Reactiva d'expedient",
                "quantity": 3.0,
                "price_unit_multi": 3,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "altres",
                "product_id": p3_id,
                "account_id": 1,
                "data_desde": fact.data_inici,
                "data_fins": data_mid,
            },
        )

        l_ids = [l1_id, l2_id, l3_id, l4_id, l5_id, l6_id, l7_id,
                 l8_id, l9_id, l10_id, l11_id, l12_id, l13_id, l14_id]
        l_data = self.linia_f_obj.browse(
            self.cursor,
            self.uid,
            l_ids
        )

        extra_id = extra_obj.create(
            self.cursor,
            self.uid,
            {
                "polissa_id": pol.id,
                "factura_ids": [(6, 0, [f_id])],
                "factura_linia_ids": [(6, 0, l_ids)],
                "price_unit": 123,
                "date_from": fact.data_inici,
                "date_to": fact.data_final,
            },
        )

        f1_id = f1_obj.search(self.cursor, self.uid, [])[0]
        f1_obj.write(
            self.cursor,
            self.uid,
            f1_id,
            {
                "cups_id": pol.cups.id,
                "invoice_number_text": origin,
                "type_factura": "C",
                "num_expedient": expedient,
            }
        )

        f1_extra_obj.create(
            self.cursor,
            self.uid,
            {
                "extra_id": extra_id,
                "linia_id": f1_id,
            },
        )

        data = self.bfp(f_id)
        self.r_obj.cursor = self.cursor
        self.r_obj.uid = self.uid

        result = self.r_obj.get_sub_component_expedient_data(data['fact'], data['pol'], l_data)

        self.assertYamlfy(result)
        self.assertEquals(
            result,
            {
                'energy_lines_data': [
                    {
                        'P1': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 1.0 + 16.0,
                            'price_unit_multi': 1.0,
                            'tolls': 10.0 + 40.0,
                            'charges': 10.0 + 40.0,
                            'quantity': 1.0 + 4.0,
                        },
                        'P2': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 4.0 + 25.0,
                            'price_unit_multi': 2.0,
                            'tolls': 20.0 + 50.0,
                            'charges': 20.0 + 50.0,
                            'quantity': 2.0 + 5.0,
                        },
                        'P3': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 9.0 + 36.0,
                            'price_unit_multi': 3.0,
                            'tolls': 30.0 + 60.0,
                            'charges': 30.0 + 60.0,
                            'quantity': 3.0 + 6.0,
                        },
                        'iva': '',
                        'data_inici': fact.data_inici,
                        'data_fi': fact.data_final,
                        'units': 'kWh',
                        'total': 1 + 2 * 2 + 3 * 3 + 4 * 4 + 5 * 5 + 6 * 6,
                        'type': 'energia'
                    }, {
                        'P1': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 1.0,
                            'price_unit_multi': 1.0,
                            'tolls': 10.0,
                            'charges': 10.0,
                            'quantity': 1.0
                        },
                        'P2': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 4.0,
                            'price_unit_multi': 2.0,
                            'tolls': 20.0,
                            'charges': 20.0,
                            'quantity': 2.0
                        },
                        'P3': {
                            'price_tolls': 10.0,
                            'price_charges': 10.0,
                            'price_subtotal': 9.0,
                            'price_unit_multi': 3.0,
                            'tolls': 30.0,
                            'charges': 30.0,
                            'quantity': 3.0
                        },
                        'iva': '',
                        'data_inici': fact.data_inici,
                        'data_fi': fact.data_final,
                        'units': 'kW',
                        'total': 1 + 2 * 2 + 3 * 3,
                        'type': 'potencia'
                    }, {
                        'P1': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 1.0,
                            'price_unit_multi': 1.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 1.0
                        },
                        'P3': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 9.0,
                            'price_unit_multi': 3.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 3.0
                        },
                        'iva': '',
                        'data_inici': fact.data_inici,
                        'data_fi': data_mid,
                        'units': 'kVArh',
                        'total': 1 + 3 * 3,
                        'type': 'reactiva'
                    }, {
                        'P4': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 16.0,
                            'price_unit_multi': 4.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 4.0
                        },
                        'P5': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 25.0,
                            'price_unit_multi': 5.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 5.0
                        },
                        'P6': {
                            'price_tolls': 0.0,
                            'price_charges': 0.0,
                            'price_subtotal': 36.0,
                            'price_unit_multi': 6.0,
                            'tolls': 0.0,
                            'charges': 0.0,
                            'quantity': 6.0
                        },
                        'iva': '',
                        'data_inici': data_mid1,
                        'data_fi': fact.data_final,
                        'units': 'kVArh',
                        'total': 4 * 4 + 5 * 5 + 6 * 6,
                        'type': 'reactiva'
                    }
                ],
                'tipus': '11',
                'expedient': expedient
            }
        )

    def _get_or_create_product(self, code, except_ids=None):
        prod_obj = self.model("product.product")
        prod_ids = prod_obj.search(self.cursor, self.uid, [("default_code", "=", code)])
        if prod_ids:
            return prod_ids[0]

        params = []
        if except_ids:
            params = [
                ("id", "not in", except_ids),
            ]

        prod_id = prod_obj.search(self.cursor, self.uid, params, limit=1)[0]
        prod_obj.write(self.cursor, self.uid, prod_id, {"default_code": code})
        return prod_id

    def _create_saju_line(self, f_id, product_id, subtotal):
        fact = self.bf(f_id)
        inv_line_id = self.model("account.invoice.line").create(self.cursor, self.uid, {
            "name": "SAJU", "invoice_id": fact.invoice.id,
            "product_id": product_id, "quantity": 1.0,
            "price_unit": subtotal, "account_id": 1,
        })
        self.linia_f_obj.create(self.cursor, self.uid, {
            "name": "SAJU", "invoice_line_id": inv_line_id,
            "factura_id": f_id, "price_subtotal": subtotal,
            "tipus": "altres", "product_id": product_id,
            "account_id": 1, "data_desde": "2021-06-01",
            "data_fins": "2021-06-30",
        })

    def test__get_adjustment_services_data__no_saju_lines__returns_none(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")
        self.assertIsNone(self.r_obj.get_adjustment_services_data(self.bf(f_id)))

    def test__get_adjustment_services_data__SAJU_and_DSAJU__sum_totals(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        saju_id = self._get_or_create_product("SAJU")
        dsaju_id = self._get_or_create_product("DSAJU", except_ids=[saju_id])

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "Serveis d'ajust",
                "quantity": 12.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": saju_id,
                "account_id": 1,
                "data_desde": '2021-06-01',
                "data_fins": '2021-06-30',
            },
        )

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "D Serveis d'ajust",
                "quantity": 7.0,
                "price_unit_multi": -1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": dsaju_id,
                "account_id": 1,
                "data_desde": '2021-06-01',
                "data_fins": '2021-06-30',
            },
        )

        result = self.r_obj.get_adjustment_services_data(self.bf(f_id))
        self.assertEquals(result["total"], 5.0)
        self.assertFalse(result["is_generation_adjustment"])

    def test__get_adjustment_services_data__detects_generation_adjustment(self):
        f_id = self.get_fixture("giscedata_facturacio", "factura_0001")

        saju_id = self._get_or_create_product("SAJU")

        self.linia_f_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "Serveis d'ajust (Generation kWh)",
                "quantity": 2.0,
                "price_unit_multi": 1,
                "price_unit": 1,
                "extra": 1,
                "multi": 1,
                "factura_id": f_id,
                "tipus": "reactiva",
                "product_id": saju_id,
                "account_id": 1,
                "data_desde": '2021-06-01',
                "data_fins": '2021-06-30',
            },
        )

        result = self.r_obj.get_adjustment_services_data(self.bf(f_id))
        self.assertEquals(result["total"], 2.0)
        self.assertTrue(result["is_generation_adjustment"])
