# -*- coding: utf-8 -*-
from __future__ import absolute_import

from destral import testing
from destral.transaction import Transaction


class TestRenewalNoticeDate(testing.OOTestCase):
    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.addCleanup(self.txn.stop)
        self.cursor, self.uid = self.txn.cursor, self.txn.user
        pool = self.openerp.pool
        self.polissa_obj = pool.get("giscedata.polissa")
        self.pricelist_obj = pool.get("product.pricelist")
        self.config = pool.get("res.config")
        imd = pool.get("ir.model.data")
        self.polissa_id = imd.get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_tarifa_018"
        )[1]
        self.pricelist_id = imd.get_object_reference(
            self.cursor, self.uid, "product", "list0"
        )[1]
        self.pricelist_obj.write(
            self.cursor, self.uid, self.pricelist_id, {"comunicar_via_email": True}
        )
        self.config.set(self.cursor, self.uid, "flag_renovar_contractes", "60")
        self.config.set(self.cursor, self.uid, "no_comunicar_mateixa_tarifa", "0")
        self._write_polissa({
            "state": "activa",
            "renovacio_auto": True,
            "mode_facturacio": "atr",
            "enviament": "email",
            "next_pricelist_id": self.pricelist_id,
            "data_renovacio": "2099-09-30",
        })

    def _write_polissa(self, vals):
        self.polissa_obj.write(self.cursor, self.uid, self.polissa_id, vals)

    def _notice_date(self):
        field = "data_prevista_comunicacio_renovacio"
        return self.polissa_obj.read(self.cursor, self.uid, self.polissa_id, [field])[field]

    def test_notice_date_uses_configured_days(self):
        self.assertEqual(self._notice_date(), "2099-08-01")
        self.config.set(self.cursor, self.uid, "flag_renovar_contractes", "30")
        self.assertEqual(self._notice_date(), "2099-08-31")
        self.config.set(self.cursor, self.uid, "flag_renovar_contractes", "0")
        self.assertFalse(self._notice_date())

    def test_notice_date_is_empty_without_renewal_date_or_if_already_communicated(self):
        self.assertEqual(self._notice_date(), "2099-08-01")
        self._write_polissa({"data_renovacio": False})
        self.assertFalse(self._notice_date())
        self._write_polissa({"data_renovacio": "2099-09-30", "data_comunicada": "2020-01-01"})
        self.assertFalse(self._notice_date())

    def test_notice_date_only_applies_to_eligible_contracts(self):
        self.assertEqual(self._notice_date(), "2099-08-01")
        self._write_polissa({"enviament": "postal"})
        self.assertFalse(self._notice_date())
        self._write_polissa({"enviament": "postal+email"})
        self.assertEqual(self._notice_date(), "2099-08-01")
        self.pricelist_obj.write(
            self.cursor, self.uid, self.pricelist_id, {"comunicar_via_email": False}
        )
        self.assertFalse(self._notice_date())
