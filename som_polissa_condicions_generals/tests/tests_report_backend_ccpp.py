# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals, division
import unittest
import os
import base64
from datetime import datetime
import mock
from destral import testing
from destral.transaction import Transaction
from mako.lookup import TemplateLookup
from mako.template import Template
from som_indexada.utils import get_fs_from_k_change


class TestReportBackendCCPP(testing.OOTestCase):
    PAYMENT_INFO_TEMPLATE = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        'report',
        'components',
        'payment_info.mako'
    )

    def get_ref(self, module, ref):
        IrModel = self.openerp.pool.get("ir.model.data")
        return IrModel._get_obj(self.cursor, self.uid, module, ref).id

    def render_payment_info(self, titular):
        return Template(filename=self.PAYMENT_INFO_TEMPLATE).get_def('payment_info').render_unicode(
            titular=titular, _=lambda text: text
        )

    def setUp(self):
        self.maxDiff = None
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user

        self.pol_obj = self.openerp.pool.get("giscedata.polissa")
        self.backend_obj = self.openerp.pool.get("report.backend.condicions.particulars")
        self.rpa_obj = self.openerp.pool.get("res.partner.address")
        self.pricelist_obj = self.openerp.pool.get("product.pricelist")
        self.wiz_change_to_index_obj = self.openerp.pool.get("wizard.change.to.indexada")
        self.k_change_obj = self.openerp.pool.get("som.polissa.k.change")
        self.card_obj = self.openerp.pool.get("res.partner.creditcard")
        self.tax_obj = self.openerp.pool.get('account.tax')
        self.conf_obj = self.openerp.pool.get('res.config')
        self.imd_obj = self.openerp.pool.get("ir.model.data")
        self.contract1_id = self.get_ref("giscedata_polissa", "polissa_0001")
        self.contract_20TD_id = self.get_ref("giscedata_polissa", "polissa_tarifa_018")
        self.contract_30TD_id = self.get_ref("giscedata_polissa", "polissa_tarifa_019")
        self.contract_61TD_id = self.get_ref("giscedata_polissa", "polissa_tarifa_020")

        self.conf_obj.set(
            self.cursor, self.uid, 'default_iva_21_tax_id',
            self.tax_obj.search(self.cursor, self.uid, [("name", "=", "IVA 21%")])[0],
        )
        self.conf_obj.set(
            self.cursor, self.uid, 'default_iese_tax_id',
            self.tax_obj.search(self.cursor, self.uid, [
                ("name", "=", "Impuesto especial sobre la electricidad")
            ])[0],
        )

    def tearDown(self):
        self.txn.stop()

    def test_get_cups_data_ok(self):
        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_cups_data(self.cursor, self.uid, pol_20td)

        self.assertEqual(result, {
            u'cnae': u'9820',
            u'cnae_des': u'Actividades de los hogares como productores de servicios para uso propio',  # noqa: E501
            u'country': u'Espa\xf1a',
            u'direccio': u'Pla\xe7a Mela Mutermilch, 2 1 2 17001 (Girona)',
            u'distri': u'Agrolait',
            u'name': u'ES0021126262693495FV',
            u'provincia': u'Girona',
            u'ref_catastral': u'referenciacatastral1',
            u'ref_dist': u'',
            u'tensio': 127}
        )

    def test_social_conditions_use_printed_holder_only_for_social_prices(self):
        pol = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        backend = self.backend_obj
        prices = {}
        with mock.patch.object(backend, 'get_prices_data', return_value=prices), \
                mock.patch.object(backend, 'get_titular_data') as holder:
            holder.return_value = {'client_vat': 'B55129415'}
            ctx = {'avoid_formatting': True}
            self.assertNotIn('social', backend.get_data(self.cursor, self.uid, pol, context=ctx))
            prices['is_social_tariff'] = True
            data = backend.get_data(self.cursor, self.uid, pol, context=ctx)
            self.assertEqual(data['social'], 'foundation_form')
            holder.return_value = {'client_vat': '12345678Z'}
            data = backend.get_data(self.cursor, self.uid, pol, context=ctx)
            self.assertEqual(data['social'], 'domestic')

    def test_social_exit_uses_regular_pending_pricelist_not_active_social_price(self):
        pol = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        active_id = pol.llista_preu.id
        with mock.patch.object(self.pol_obj, 'mapping_tarifa_social', create=True,
                               return_value={42: active_id}):
            get_price = self.backend_obj._social_pricelist
            self.assertEqual(get_price(self.cursor, self.uid, pol, {}).id, active_id)
            self.assertIsNone(get_price(self.cursor, self.uid, pol, {'force_pricelist': 42}))

    def test_social_conditions_variants_in_both_languages(self):
        for lang, point, entities in [
            ('ca', 'aquest punt de subministrament', 'per a entitats'),
            ('es', 'este punto de suministro', 'para entidades'),
        ]:
            name = 'social_' + lang
            path = os.path.join(os.path.dirname(self.PAYMENT_INFO_TEMPLATE), name + '.mako')
            template = Template(filename=path).get_def(name)
            for variant in ('domestic', 'foundation_form'):
                html = template.render_unicode(variant=variant)
                self.assertEqual(html.count('<h2'), 1)
                self.assertEqual(html.count('<h3>'), 5)
                self.assertNotIn('annex', html.lower())
                self.assertNotIn('anexo', html.lower())
                self.assertNotIn('........', html)
                self.assertEqual(point in html, variant != 'domestic')
                self.assertEqual(entities in html, variant != 'domestic')

    def test_social_price_note_is_per_price_and_preserves_precision(self):
        pol = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        backend = self.backend_obj
        with mock.patch.object(backend, '_social_pricelist', return_value=pol.llista_preu), \
                mock.patch('som_tarifa_social.social_discount.SocialDiscount.amount',
                           return_value='0.01234567') as amount:
            prices = backend.get_prices_data(self.cursor, self.uid, pol)
        self.assertEqual(amount.call_args[0][0].id, pol.llista_preu.id)
        self.assertEqual(amount.call_args[0][3], amount.call_args[0][4])
        polissa = backend.get_polissa_data(self.cursor, self.uid, pol)
        addons = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
        lookup = TemplateLookup(directories=[addons])
        template = lookup.get_template(
            'som_polissa_condicions_generals/report/components/prices_info.mako'
        ).get_def('prices_info')
        row = prices['pricelists'][0]
        prices['pricelists'] = [row, dict(row, social_discount_eur_kwh=None)]
        for mode in ('atr', 'index'):
            polissa['mode_facturacio_calculat'] = mode
            prices['mostra_indexada'] = mode == 'index'
            html = template.render_unicode(
                polissa=polissa, prices=prices, titular={'lang': 'ca_ES'}, _=lambda s: s,
                formatLang=lambda value, digits: format(value, '.{}f'.format(digits)),
            )
            self.assertEqual(html.count('Preu energia amb descompte social aplicat'), 2)
            self.assertEqual(html.count('<sup>*</sup>'), 1)
            self.assertEqual(html.count('0.01234567 €/kWh'), 1)

    def test_get_titular_data_ok(self):
        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_titular_data(self.cursor, self.uid, pol_20td, None)

        self.assertEqual(result, {
            u'bank': False,
            u'city': u'Girona',
            u'city_envio': u'Bruxelles',
            u'client_name': u'GISCE',
            u'client_vat': u'B55129415',
            u'country': u'',
            u'country_envio': u'Belgium',
            u'diferent': True,
            u'email': u'',
            u'email_envio': u'info@openroad.be',
            u'is_recurrent_card_payment': False,
            u'lang': False,
            u'mobile': u'',
            u'mobile_envio': u'',
            u'name_envio': u'Michel Schumacher',
            u'phone': u'',
            u'phone_envio': u'(+32) 2 123 456',
            u'printable_card_number': u'',
            u'printable_iban': u'',
            u'sign_date': '',
            u'state': u'',
            u'state_envio': u'',
            u'street': u'Mela Mutermilch, 2 1 2',
            u'street_envio': u'Rue du flash 50',
            u'zip': u'17001',
            u'zip_envio': u'1000'}
        )

    def test_get_titular_data_with_recurrent_card_payment_ok(self):
        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        payment_type_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_card_payment", "payment_type_card_recurrent"
        )[1]
        card_id = self.card_obj.create(
            self.cursor,
            self.uid,
            {
                "partner_id": pol_20td.pagador.id,
                "token": "tok_ccpp_1",
                "expiry_date": "12/35",
                "masked_number": "**** **** **** 4242",
            },
        )
        self.pol_obj.write(
            self.cursor,
            self.uid,
            [self.contract_20TD_id],
            {
                "tipo_pago": payment_type_id,
                "creditcard": card_id,
            },
        )
        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_titular_data(self.cursor, self.uid, pol_20td, None)

        self.assertEqual(result['bank'], False)
        self.assertEqual(result['is_recurrent_card_payment'], True)
        self.assertEqual(result['printable_card_number'], u'4242')
        self.assertEqual(result['printable_iban'], u'')

    def test_payment_info_renders_iban_branch(self):
        titular = {
            'bank': object(),
            'is_recurrent_card_payment': False,
            'printable_card_number': u'4242',
            'printable_iban': u'1234',
        }

        result = self.render_payment_info(titular)

        self.assertTrue(u'Nº de compte bancari (IBAN)' in result)
        self.assertFalse(u'Nº de targeta' in result)
        self.assertTrue(u'1234' in result)

    def test_payment_info_prefers_card_branch_over_iban_when_both_are_present(self):
        titular = {
            'bank': object(),
            'is_recurrent_card_payment': True,
            'printable_card_number': u'4242',
            'printable_iban': u'1234',
        }

        result = self.render_payment_info(titular)

        self.assertTrue(u'Nº de targeta' in result)
        self.assertFalse(u'Nº de compte bancari (IBAN)' in result)
        self.assertTrue(u'4242' in result)

    def test_get_potencies_data_ok(self):
        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_potencies_data(self.cursor, self.uid, pol_20td, None)

        p2 = pol_20td.potencies_periode[0].potencia
        p3 = pol_20td.potencies_periode[1].potencia
        self.assertEqual(result, {
            u'autoconsum': u'00 - Sin autoconsumo',
            u'es_canvi_tecnic': False,
            u'periodes': [
                (1, p2), False, (2, p3),
                (4, False), (5, False), (6, False)],
        })

    def test_get_polissa_data_ok(self):
        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_polissa_data(self.cursor, self.uid, pol_20td, context={})

        today = datetime.today()
        current_quarter = ((today.month - 1) // 3) + 1
        if current_quarter == 4:
            expected_date = datetime(today.year + 1, 1, 1).strftime('%d/%m/%Y')
        else:
            expected_date = datetime(today.year, (current_quarter * 3) + 1, 1).strftime('%d/%m/%Y')

        pricelist_id = self.get_ref("giscedata_facturacio", "pricelist_tarifas_electricidad_venda")
        pricelist_name = self.pricelist_obj.browse(self.cursor, self.uid, pricelist_id).name
        self.assertEqual(result, {
            u'auto': u'00',
            u'contract_type': u'Anual',
            u'data_baixa': '2099-01-01',
            u'data_final': u'',
            u'data_inici': '2021-06-01',
            u'is_business': False,
            u'lead': False,
            u'modcon_pendent_auvi': False,
            u'modcon_pendent_indexada': False,
            u'modcon_pendent_periodes': False,
            u'mode_facturacio': u'atr',
            u'mode_facturacio_calculat': u'atr',
            u'name': u'0018',
            u'periodes_energia': [u'P1', u'P2', u'P3'],
            u'periodes_potencia': [u'P1', u'P2'],
            u'potencia_max': 4.6,
            u'pricelist': pricelist_id,
            u'state': u'esborrany',
            u'tarifa': u'2.0TD',
            u'tarifa_mostrar': pricelist_name,
            u'te_assignacio_gkwh': False,
            u'te_tarifa_periodes': True,
            u'data_renovacio': expected_date}
        )

    def test_get_polissa_data_with_modcon_ok(self):
        self.pol_obj.send_signal(
            self.cursor, self.uid, [self.contract_20TD_id], ["validar", "contracte"])
        context = {"active_id": self.contract_20TD_id, "change_type": "from_period_to_index"}
        wiz_id = self.wiz_change_to_index_obj.create(self.cursor, self.uid, {}, context=context)
        self.wiz_change_to_index_obj.change_to_indexada(
            self.cursor, self.uid, [wiz_id], context=context)

        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_polissa_data(self.cursor, self.uid, pol_20td, context={})

        pricelist_id = self.get_ref("som_indexada", "pricelist_indexada_20td_peninsula_2024")
        pricelist_name = self.pricelist_obj.browse(self.cursor, self.uid, pricelist_id).name

        self.assertEqual(result['pricelist'], pricelist_id)
        self.assertEqual(result['tarifa_mostrar'], pricelist_name)

    @unittest.skip(reason='IVA temporaly reduced')
    def test_get_prices_data_ok(self):
        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_prices_data(self.cursor, self.uid, pol_20td, context={})

        self.assertEqual(result, {
            u'auvi': False,
            u'auvi_name': u'',
            u'auvi_pauvi': 0.0,
            u'auvi_percent': 0.0,
            u'coeficient_k': False,
            u'coeficient_k_untaxed': 0.0,
            u'dict_preus_tp_energia': False,
            u'dict_preus_tp_potencia': False,
            u'mostra_indexada': False,
            u'pricelists': [{
                u'energy_prices': {
                    u'P1': 0.0,
                    u'P2': 0.0,
                    u'P3': 0.0},
                u'energy_prices_untaxed': {
                    u'P1': 0.0,
                    u'P2': 0.0,
                    u'P3': 0.0},
                u'generation_prices': {
                    u'P1': 0.0,
                    u'P2': 0.0,
                    u'P3': 0.0},
                u'generation_prices_untaxed': {
                    u'P1': 0.0,
                    u'P2': 0.0,
                    u'P3': 0.0},
                u'omie_mon_price_45': False,
                u'power_prices': {u'P1': 0.0, u'P2': 0.0},
                u'power_prices_untaxed': {u'P1': 0.0, u'P2': 0.0},
                u'price_auto': 0.01,
                u'price_auto_untaxed': 0.01,
                u'text_impostos': u' (IVA 21%, IE 5,11%)',
                u'text_vigencia': u''}]
        })

    def test_get_prices_data_with_modcon_ok(self):
        self.pol_obj.send_signal(
            self.cursor, self.uid, [self.contract_20TD_id], ["validar", "contracte"])
        context = {"active_id": self.contract_20TD_id, "change_type": "from_period_to_index"}
        wiz_id = self.wiz_change_to_index_obj.create(self.cursor, self.uid, {}, context=context)
        self.wiz_change_to_index_obj.change_to_indexada(
            self.cursor, self.uid, [wiz_id], context=context)

        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)

        result = self.backend_obj.get_prices_data(self.cursor, self.uid, pol_20td, context={})

        self.assertEqual(result['mostra_indexada'], True)
        self.assertTrue('coeficient_k' in result['pricelists'][0])
        self.assertTrue('coeficient_k_untaxed' in result['pricelists'][0])

    def test_get_prices_data_uses_contract_coefficient_over_pricelist(self):
        self.pol_obj.send_signal(
            self.cursor, self.uid, [self.contract_20TD_id], ["validar", "contracte"])
        context = {"active_id": self.contract_20TD_id, "change_type": "from_period_to_index"}
        wiz_id = self.wiz_change_to_index_obj.create(self.cursor, self.uid, {}, context=context)
        self.wiz_change_to_index_obj.change_to_indexada(
            self.cursor, self.uid, [wiz_id], context=context)
        self.pol_obj.write(
            self.cursor, self.uid, [self.contract_20TD_id], {'coeficient_k': 3.478}
        )
        self.k_change_obj.unlink(
            self.cursor, self.uid, self.k_change_obj.search(self.cursor, self.uid, [])
        )

        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        result = self.backend_obj.get_prices_data(self.cursor, self.uid, pol_20td, context={})

        self.assertEqual(result['coeficient_k_untaxed'], 0.003478)
        for pricelist in result['pricelists']:
            self.assertEqual(pricelist['coeficient_k_untaxed'], 0.003478)

    def test_get_prices_data_uses_contract_fallback_without_pricelist_coefficient(self):
        self.pol_obj.send_signal(
            self.cursor, self.uid, [self.contract_20TD_id], ["validar", "contracte"])
        context = {"active_id": self.contract_20TD_id, "change_type": "from_period_to_index"}
        wiz_id = self.wiz_change_to_index_obj.create(self.cursor, self.uid, {}, context=context)
        self.wiz_change_to_index_obj.change_to_indexada(
            self.cursor, self.uid, [wiz_id], context=context)
        self.pol_obj.write(
            self.cursor, self.uid, [self.contract_20TD_id], {
                'coeficient_k': 0.0,
                'coeficient_d': 3.478,
            }
        )
        self.k_change_obj.unlink(
            self.cursor, self.uid, self.k_change_obj.search(self.cursor, self.uid, [])
        )

        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        with mock.patch.object(
            self.backend_obj, '_get_coeficient_k_from_pricelist', return_value=False
        ):
            result = self.backend_obj.get_prices_data(
                self.cursor, self.uid, pol_20td, context={}
            )

        self.assertEqual(result['coeficient_k_untaxed'], 0.003478)
        for pricelist in result['pricelists']:
            self.assertEqual(pricelist['coeficient_k_untaxed'], 0.003478)

    def test_get_coeficient_k_for_pricelist_uses_k_old_for_current_block(self):
        fs_data = {'k_old': 12.0, 'k_new': 19.0}
        dades_tarifa = {'date_end': '2026-12-31', 'date_start': False}

        result = self.backend_obj._get_coeficient_k_for_pricelist(fs_data, dades_tarifa, 0.0)

        self.assertEqual(result, 0.012)

    def test_imported_csv_mwh_values_are_converted_once_in_ccpp(self):
        pol = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        wizard = self.openerp.pool.get('wizard.massive.k.change')
        content = 'Contracte,F_actual,F_nova\n{},"8,548","10,082"\n'.format(pol.name)
        wiz_id = wizard.create(self.cursor, self.uid, {
            'csv_file': base64.b64encode(content.encode('utf-8')),
            'process_type': 'import_k_version',
        })
        with mock.patch.object(self.k_change_obj, 'calculate_multipunt_values'):
            wizard.import_k_from_csv(self.cursor, self.uid, [wiz_id])
        fs_data = get_fs_from_k_change(self.cursor, self.uid, pol)
        self.assertEqual(fs_data['k_old'], 8.548)
        self.assertEqual(fs_data['k_new'], 10.082)
        current = self.backend_obj._get_coeficient_k_for_pricelist(
            fs_data, {'date_start': False, 'date_end': '2026-12-31'}, 0
        )
        future = self.backend_obj._get_coeficient_k_for_pricelist(
            fs_data, {'date_start': '2099-01-01', 'date_end': False}, 0
        )
        self.assertAlmostEqual(current, 0.008548)
        self.assertAlmostEqual(future, 0.010082)

    def test_get_coeficient_k_for_pricelist_uses_k_new_for_future_block(self):
        fs_data = {'k_old': 12.0, 'k_new': 19.0}
        dades_tarifa = {'date_end': False, 'date_start': '2099-01-01'}

        result = self.backend_obj._get_coeficient_k_for_pricelist(fs_data, dades_tarifa, 0.0)

        self.assertEqual(result, 0.019)

    def test_get_coeficient_k_for_pricelist_keeps_zero_old_value(self):
        fs_data = {'k_old': 0.0, 'k_new': 19.0}
        dades_tarifa = {'date_end': '2026-12-31', 'date_start': False}

        result = self.backend_obj._get_coeficient_k_for_pricelist(fs_data, dades_tarifa, 0.5)

        self.assertEqual(result, 0.0)

    def test_get_coeficient_k_from_pricelist_matches_pricelist_price_without_k_change_record(self):
        today = datetime.today()
        self.pol_obj.send_signal(
            self.cursor, self.uid, [self.contract_20TD_id], ["validar", "contracte"])
        context = {"active_id": self.contract_20TD_id, "change_type": "from_period_to_index"}
        wiz_id = self.wiz_change_to_index_obj.create(self.cursor, self.uid, {}, context=context)
        self.wiz_change_to_index_obj.change_to_indexada(
            self.cursor, self.uid, [wiz_id], context=context)

        self.k_change_obj.unlink(self.cursor, self.uid,
                                 self.k_change_obj.search(self.cursor, self.uid, []))

        pol_20td = self.pol_obj.browse(self.cursor, self.uid, self.contract_20TD_id)
        coeficient_id = self.get_ref("giscedata_facturacio_indexada", "product_factor_k")
        pricelist_id = pol_20td.modcontractuals_ids[0].llista_preu.id
        price_ctx = {
            'date': today,
            'force_pricelist': pricelist_id,
        }

        result = self.backend_obj._get_coeficient_k_from_pricelist(
            self.cursor, self.uid, pol_20td, price_ctx, coeficient_id
        )

        expected = self.pricelist_obj.price_get(
            self.cursor, self.uid, [pricelist_id], coeficient_id, 1,
            context={
                'date': today.strftime('%Y-%m-%d'),
                'force_pricelist': pricelist_id,
                'pricelist_base_price': 0.0,
            }
        )[pricelist_id] / 1000

        self.assertEqual(result, expected)
