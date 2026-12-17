# -*- coding: utf-8 -*-
from __future__ import absolute_import

from datetime import datetime

import mock
from destral import testing
from destral.transaction import Transaction


class OfferablePricelistsTests(testing.OOTestCase):
    def setUp(self):
        self.model = self.openerp.pool.get("som.tarifes.www")
        self.pricelist_obj = self.openerp.pool.get("product.pricelist")

    def _create_pricelist(self, cursor, uid, name, start="2020-01-01", end=False,
                          pricelist_type="sale", tariff_ids=None):
        return self.pricelist_obj.create(cursor, uid, {
            "name": name,
            "type": pricelist_type,
            "data_inici_ofertable": start,
            "data_fi_ofertable": end,
            "tarifes_atr_compatibles": [(6, 0, tariff_ids or [])],
            "pricelist_type": "periods",
            "geozone": "PENINSULA",
        })

    def test_date_domain_and_return_values(self):
        with Transaction().start(self.database) as txn:
            cursor, uid = txn.cursor, txn.user
            tariff_obj = self.openerp.pool.get("giscedata.polissa.tarifa")
            tariff_ids = tariff_obj.search(cursor, uid, [("name", "=", "2.0TD")])
            self.assertTrue(tariff_ids)
            tariff = tariff_obj.browse(cursor, uid, tariff_ids[0])
            cases = [
                ("inside", "2026-01-01", "2026-12-31", True),
                ("start", "2026-06-15", False, True),
                ("end", "2026-01-01", "2026-06-15", True),
                ("no_start", False, "2026-12-31", False),
                ("open", False, False, False),
                ("future", "2026-06-16", False, False),
                ("expired", "2026-01-01", "2026-06-14", False),
            ]
            ids = {}
            for name, start, end, included in cases:
                ids[name] = self._create_pricelist(
                    cursor, uid, name, start, end, tariff_ids=tariff_ids[:1]
                )
            purchase_id = self._create_pricelist(
                cursor, uid, "purchase", pricelist_type="purchase", tariff_ids=tariff_ids[:1]
            )
            no_tariff_id = self._create_pricelist(cursor, uid, "no tariff")
            context = {"lang": "es_ES", "active_test": False}
            with mock.patch("som_webforms_helpers.www.som_tarifes_www.datetime") as clock:
                clock.today.return_value = datetime(2026, 6, 15)
                result = self.model.get_offerable_pricelists_www(cursor, uid, context=context)
            by_id = dict((item["id"], item) for item in result)
            for name, start, end, included in cases:
                self.assertEqual(ids[name] in by_id, included, name)
            self.assertNotIn(purchase_id, by_id)
            self.assertNotIn(no_tariff_id, by_id)
            item = by_id[ids["start"]]
            self.assertEqual(item, {
                "id": ids["start"], "pricelist_type": "periods", "name": "start",
                "description": {"ca": "start", "es": "start", "en": "start"},
                "access_tariff": tariff.name,
                "powers_length": len([p for p in tariff.periodes if p.tipus == "tp"]),
                "geozone": "PENINSULA", "min_power": tariff.pot_min,
                "max_power": tariff.pot_max, "date_from": "2026-06-15", "date_end": False,
            })
            self.assertEqual(context, {"lang": "es_ES", "active_test": False})
            self.assertEqual([x["id"] for x in result], sorted(by_id))

    def test_translations_first_tariff_and_zones(self):
        with Transaction().start(self.database) as txn:
            cursor, uid = txn.cursor, txn.user
            tariff_obj = self.openerp.pool.get("giscedata.polissa.tarifa")
            langs = self.openerp.pool.get("res.lang")
            for code in ("ca_ES", "es_ES", "en_US"):
                if not langs.search(cursor, uid, [("code", "=", code)]):
                    langs.create(cursor, uid, {
                        "name": code, "code": code, "translatable": True,
                    })
            tariffs = tariff_obj.search(cursor, uid, [("name", "in", ["2.0TD", "3.0TD"])])
            self.assertGreaterEqual(len(tariffs), 2)
            ids = []
            for zone in ("BALEARES", "CANARIAS"):
                pid = self._create_pricelist(cursor, uid, zone, tariff_ids=tariffs[:2])
                self.pricelist_obj.write(cursor, uid, [pid], {"geozone": zone})
                for lang, name in (("ca_ES", "Catala"), ("es_ES", "Castellano"),
                                   ("en_US", "English")):
                    self.pricelist_obj.write(cursor, uid, [pid], {"nom_comercial": name},
                                             context={"lang": lang})
                ids.append(pid)
            result = self.model.get_offerable_pricelists_www(cursor, uid)
            by_id = dict((item["id"], item) for item in result)
            for pid, zone in zip(ids, ("BALEARES", "CANARIAS")):
                first = self.pricelist_obj.browse(cursor, uid, pid).tarifes_atr_compatibles[0]
                self.assertEqual(by_id[pid]["geozone"], zone)
                self.assertEqual(by_id[pid]["access_tariff"], first.name)
                self.assertEqual(by_id[pid]["min_power"], first.pot_min)
                self.assertEqual(by_id[pid]["max_power"], first.pot_max)
                self.assertEqual(by_id[pid]["powers_length"],
                                 len([p for p in first.periodes if p.tipus == "tp"]))
                self.assertEqual(by_id[pid]["description"], {
                    "ca": "Catala", "es": "Castellano", "en": "English",
                })
