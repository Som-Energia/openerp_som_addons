# -*- coding: utf-8 -*-
from __future__ import absolute_import

from destral import testing
from datetime import date
import mock
from osv import osv
from osv.orm import FieldsValidationException


class TestCardPaymentInPolissa(testing.OOTestCaseWithCursor):
    def setUp(self):
        super(TestCardPaymentInPolissa, self).setUp()
        self.polissa_obj = self.openerp.pool.get("giscedata.polissa")
        self.modcontractual_obj = self.openerp.pool.get("giscedata.polissa.modcontractual")
        self.card_obj = self.openerp.pool.get("res.partner.creditcard")
        self.payment_type_obj = self.openerp.pool.get("payment.type")
        self.imd_obj = self.openerp.pool.get("ir.model.data")

        try:
            self.polissa_id = self.imd_obj.get_object_reference(
                self.cursor, self.uid, "som_polissa", "polissa_domestica_0100"
            )[1]
        except Exception:
            polissa_ids = self.polissa_obj.search(self.cursor, self.uid, [], limit=1)
            if not polissa_ids:
                self.skipTest("No hi ha cap polissa disponible per provar modcontractual")
            self.polissa_id = polissa_ids[0]
        self.payment_type_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_card_payment", "payment_type_card_recurrent"
        )[1]
        self.payment_mode_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_card_payment", "payment_mode_card_recurrent"
        )[1]

    def _card_data_for_conversion(self, card_data):
        return {
            "creditcard_token": card_data["token"],
            "creditcard_masked_number": card_data["masked_number"],
            "creditcard_expiry_date": card_data["expiry_date"],
            "creditcard_cof_txnid": card_data["cof_txnid"],
        }

    def _get_modcontractual_id_for_validation(self):
        self._ensure_modcontractual_for_polissa()

        modcontractual_ids = self.modcontractual_obj.search(
            self.cursor,
            self.uid,
            [("polissa_id", "=", self.polissa_id), ("active", "=", True)],
            limit=1,
            order="id desc",
        )
        if not modcontractual_ids:
            self.fail("No hi ha cap modcontractual per provar validacions")
        return modcontractual_ids[0]

    def _ensure_modcontractual_for_polissa(self):
        modcontractual_ids = self.modcontractual_obj.search(
            self.cursor,
            self.uid,
            [("polissa_id", "=", self.polissa_id)],
            limit=1,
        )
        if modcontractual_ids:
            return

        self.polissa_obj.send_signal(
            self.cursor,
            self.uid,
            [self.polissa_id],
            ["validar", "contracte", "modcontractual"],
        )

    def test_modcon_to_card_payment_mode_requires_creditcard(self):
        self.polissa_obj.send_signal(self.cursor, self.uid, [self.polissa_id], ["modcontractual"])
        with self.assertRaises(FieldsValidationException):
            self.polissa_obj.write(
                self.cursor,
                self.uid,
                [self.polissa_id],
                {
                    "payment_mode_id": self.payment_mode_id,
                    "tipo_pago": self.payment_type_id,
                    "creditcard": False,
                },
            )

    def test_modcon_to_card_payment_mode_with_creditcard(self):
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        card_id = self.card_obj.create(
            self.cursor,
            self.uid,
            {
                "partner_id": polissa.pagador.id,
                "token": "tok_polissa_1",
                "expiry_date": "12/35",
                "masked_number": "**** **** **** 1111",
            },
        )

        self.polissa_obj.send_signal(self.cursor, self.uid, [self.polissa_id], ["modcontractual"])
        self.polissa_obj.write(
            self.cursor,
            self.uid,
            [self.polissa_id],
            {
                "payment_mode_id": self.payment_mode_id,
                "tipo_pago": self.payment_type_id,
                "creditcard": card_id,
            },
        )
        values = self.polissa_obj.read(
            self.cursor,
            self.uid,
            self.polissa_id,
            ["payment_mode_id", "tipo_pago", "creditcard"],
        )
        self.assertEqual(values["payment_mode_id"][0], self.payment_mode_id)
        self.assertEqual(values["tipo_pago"][0], self.payment_type_id)
        self.assertEqual(values["creditcard"][0], card_id)

    def test_activation_keeps_card_payment_data(self):
        polissa = self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        )
        card_id = self.card_obj.create(
            self.cursor,
            self.uid,
            {
                "partner_id": polissa.pagador.id,
                "token": "tok_activation_1",
                "expiry_date": "12/35",
                "masked_number": "**** **** **** 2222",
            },
        )
        self.polissa_obj.write(
            self.cursor,
            self.uid,
            [self.polissa_id],
            {
                "payment_mode_id": self.payment_mode_id,
                "tipo_pago": self.payment_type_id,
                "creditcard": card_id,
            },
        )

        self.polissa_obj.wkf_activa(
            self.cursor, self.uid, [self.polissa_id]
        )
        values = self.polissa_obj.read(
            self.cursor,
            self.uid,
            self.polissa_id,
            ["payment_mode_id", "tipo_pago", "creditcard"],
        )

        self.assertEqual(values["payment_mode_id"][0], self.payment_mode_id)
        self.assertEqual(values["tipo_pago"][0], self.payment_type_id)
        self.assertEqual(values["creditcard"][0], card_id)

    def test_copy_data_replaces_card_payment_data(self):
        polissa = self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        )
        card_id = self.card_obj.create(
            self.cursor,
            self.uid,
            {
                "partner_id": polissa.pagador.id,
                "token": "tok_copy_1",
                "expiry_date": "12/35",
                "masked_number": "**** **** **** 2222",
            },
        )
        self.polissa_obj.write(
            self.cursor,
            self.uid,
            [self.polissa_id],
            {
                "payment_mode_id": self.payment_mode_id,
                "tipo_pago": self.payment_type_id,
                "creditcard": card_id,
            },
        )

        copy_values = self.polissa_obj.copy_data(
            self.cursor, self.uid, self.polissa_id
        )[0]
        payment_mode_obj = self.openerp.pool.get("payment.mode")
        enginyers_mode_id = payment_mode_obj.search(
            self.cursor, self.uid, [("name", "=", "ENGINYERS")], limit=1
        )[0]
        enginyers_mode = payment_mode_obj.browse(
            self.cursor, self.uid, enginyers_mode_id
        )

        self.assertEqual(copy_values["payment_mode_id"], enginyers_mode_id)
        self.assertEqual(copy_values["tipo_pago"], enginyers_mode.type.id)
        self.assertFalse(copy_values["creditcard"])

    def test_onchange_tipo_pago_clears_creditcard_for_non_recurrent(self):
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        non_recurrent_type_ids = self.payment_type_obj.search(
            self.cursor,
            self.uid,
            [("code", "!=", "COBRAMENT_RECURRENT_TARGETA")],
            limit=1,
        )
        if not non_recurrent_type_ids:
            self.skipTest("No hi ha tipus de pagament no recurrent per provar")
        non_recurrent_type_id = non_recurrent_type_ids[0]

        non_recurrent_values = self.polissa_obj.onchange_tipo_pago(
            self.cursor,
            self.uid,
            [self.polissa_id],
            non_recurrent_type_id,
            polissa.pagador.id,
        )
        self.assertEqual(non_recurrent_values["value"]["creditcard"], False)

        empty_type_values = self.polissa_obj.onchange_tipo_pago(
            self.cursor,
            self.uid,
            [self.polissa_id],
            False,
            polissa.pagador.id,
        )
        self.assertEqual(empty_type_values["value"]["creditcard"], False)

    def test_modcontractual_requires_creditcard_from_pagador(self):
        modcontractual_id = self._get_modcontractual_id_for_validation()
        self.payment_type_obj.write(
            self.cursor,
            self.uid,
            [self.payment_type_id],
            {"code": "COBRAMENT_RECURRENT_TARGETA"},
        )

        other_partner_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "base", "res_partner_2"
        )[1]
        invalid_card_id = self.card_obj.create(
            self.cursor,
            self.uid,
            {
                "partner_id": other_partner_id,
                "token": "tok_other_partner",
                "expiry_date": "10/35",
                "masked_number": "**** **** **** 3333",
            },
        )

        with self.assertRaises(FieldsValidationException):
            self.modcontractual_obj.write(
                self.cursor,
                self.uid,
                [modcontractual_id],
                {
                    "tipo_pago": self.payment_type_id,
                    "payment_mode_id": self.payment_mode_id,
                    "creditcard": invalid_card_id,
                },
            )

    def test_convert_to_recurring_card_returns_noop_for_equivalent_card(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        card_id = self.card_obj.create(
            self.cursor,
            self.uid,
            {
                "partner_id": polissa.pagador.id,
                "token": "tok_convert_noop",
                "cof_txnid": "cof_convert_noop",
                "expiry_date": "12/35",
                "masked_number": "**** **** **** 4242",
            },
        )
        self.polissa_obj.write(
            self.cursor,
            self.uid,
            [self.polissa_id],
            {
                "payment_mode_id": self.payment_mode_id,
                "tipo_pago": self.payment_type_id,
                "creditcard": card_id,
                "bank": False,
            },
        )

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor,
            self.uid,
            self.polissa_id,
            {
                "creditcard_token": "tok_convert_noop",
                "creditcard_cof_txnid": "cof_convert_noop",
                "creditcard_expiry_date": "12/35",
                "creditcard_masked_number": "**** **** **** 4242",
            },
        )

        self.assertEqual(result["status"], "no-op")
        self.assertEqual(result["reason_code"], "already_converted")
        self.assertEqual(result["card"]["id"], card_id)
        self.assertTrue(self.card_obj.read(self.cursor, self.uid, card_id, ["active"])["active"])
        self.assertEqual(result["contract"]["effective_date"], date.today().strftime("%Y-%m-%d"))

    def test_convert_to_recurring_card_marks_invoice_only_retry_as_already_converted(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        card_data = {
            "token": "tok_convert_retry",
            "cof_txnid": "cof_convert_retry",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4244",
        }
        card_id = self.card_obj.create(
            self.cursor,
            self.uid,
            dict(card_data, partner_id=polissa.pagador.id),
        )
        self.polissa_obj.write(
            self.cursor,
            self.uid,
            [self.polissa_id],
            {
                "payment_mode_id": self.payment_mode_id,
                "tipo_pago": self.payment_type_id,
                "creditcard": card_id,
                "bank": False,
            },
        )
        migrated = {"migrated": [99], "remitted": [], "failed": [], "unchanged": []}

        with mock.patch.object(
            self.openerp.pool.get("giscedata.facturacio.factura"),
            "migrate_recurring_card_invoices",
            return_value=migrated,
        ):
            result = self.polissa_obj.convert_to_recurring_card(
                self.cursor, self.uid, self.polissa_id,
                self._card_data_for_conversion(card_data),
            )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["reason_code"], "already_converted")

    def test_convert_to_recurring_card_checks_eligibility_before_invoice_retry(self):
        card_data = {
            "token": "tok_convert_inactive",
            "cof_txnid": "cof_convert_inactive",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4245",
        }
        polissa = mock.Mock()
        polissa.pagador = mock.Mock()
        polissa.pagador.id = 10
        polissa.state = "baixa"
        polissa.creditcard = mock.Mock()
        polissa.creditcard.id = 20
        polissa.creditcard.active = True
        polissa.creditcard.partner_id.id = 10
        for field_name, value in card_data.items():
            setattr(polissa.creditcard, field_name, value)
        polissa.tipo_pago.id = self.payment_type_id
        polissa.payment_mode_id.id = self.payment_mode_id
        factura_obj = mock.Mock()

        with mock.patch.object(self.polissa_obj, "browse", return_value=polissa):
            with mock.patch.object(
                self.polissa_obj,
                "_recurring_card_payment_ids",
                return_value=(self.payment_type_id, self.payment_mode_id),
            ):
                with mock.patch.object(
                    self.polissa_obj.pool, "get", return_value=factura_obj
                ):
                    result = self.polissa_obj.convert_to_recurring_card(
                        self.cursor, self.uid, self.polissa_id,
                        self._card_data_for_conversion(card_data),
                    )

        self.assertEqual(result["status"], "no-op")
        self.assertEqual(result["reason_code"], "contract_not_eligible")
        factura_obj.migrate_recurring_card_invoices.assert_not_called()

    def _assert_rejected_token_leaves_conversion_unchanged(self, card_data):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        before_contract = self.polissa_obj.read(
            self.cursor,
            self.uid,
            self.polissa_id,
            ["creditcard", "tipo_pago", "payment_mode_id"],
        )
        before_modifications = self.modcontractual_obj.search(
            self.cursor, self.uid, [("polissa_id", "=", self.polissa_id)]
        )
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")

        with mock.patch.object(
            factura_obj, "migrate_recurring_card_invoices"
        ) as migrate_invoices:
            with self.assertRaises(osv.except_osv):
                self.polissa_obj.convert_to_recurring_card(
                    self.cursor, self.uid, self.polissa_id,
                    self._card_data_for_conversion(card_data),
                )

        self.assertEqual(
            self.polissa_obj.read(
                self.cursor,
                self.uid,
                self.polissa_id,
                ["creditcard", "tipo_pago", "payment_mode_id"],
            ),
            before_contract,
        )
        self.assertEqual(
            self.modcontractual_obj.search(
                self.cursor, self.uid, [("polissa_id", "=", self.polissa_id)]
            ),
            before_modifications,
        )
        migrate_invoices.assert_not_called()

    def test_convert_to_recurring_card_reactivates_exact_inactive_card(self):
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        card_data = {
            "token": "tok_convert_archived",
            "cof_txnid": "cof_convert_archived",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4246",
        }
        card_id = self.card_obj.create(
            self.cursor, self.uid, dict(card_data, partner_id=polissa.pagador.id, active=False)
        )

        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(card_data),
        )

        self.assertEqual(result["card"], {"id": card_id, "disposition": "reactivated"})
        self.assertTrue(self.card_obj.read(self.cursor, self.uid, card_id, ["active"])["active"])
        self.assertEqual(
            self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id).creditcard.id,
            card_id,
        )

    def test_convert_to_recurring_card_creates_card_for_different_cof(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        card_data = {
            "token": "tok_convert_new_cof",
            "cof_txnid": "cof_new",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4250",
        }
        original_id = self.card_obj.create(
            self.cursor, self.uid,
            dict(card_data, partner_id=polissa.pagador.id, cof_txnid="cof_old"),
        )

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(card_data),
        )

        self.assertEqual(result["card"]["disposition"], "created")
        self.assertNotEqual(result["card"]["id"], original_id)
        self.assertEqual(
            self.card_obj.read(self.cursor, self.uid, original_id, ["cof_txnid"])["cof_txnid"],
            "cof_old",
        )
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        self.assertEqual(polissa.creditcard.id, result["card"]["id"])
        self.assertEqual(polissa.creditcard.cof_txnid, "cof_new")

    def test_convert_to_recurring_card_prefers_active_exact_match(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        card_data = {
            "token": "tok_convert_active_first",
            "cof_txnid": "cof_active_first",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4251",
        }
        values = dict(card_data, partner_id=polissa.pagador.id)
        inactive_id = self.card_obj.create(
            self.cursor, self.uid, dict(values, active=False)
        )
        active_id = self.card_obj.create(self.cursor, self.uid, values)

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(card_data),
        )

        self.assertEqual(result["card"], {"id": active_id, "disposition": "reused"})
        self.assertFalse(
            self.card_obj.read(self.cursor, self.uid, inactive_id, ["active"])["active"]
        )

    def test_convert_to_recurring_card_rejects_duplicate_active_cards(self):
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        card_data = {
            "token": "tok_convert_duplicates",
            "cof_txnid": "cof_duplicates",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4252",
        }
        for unused in range(2):
            self.card_obj.create(
                self.cursor, self.uid, dict(card_data, partner_id=polissa.pagador.id)
            )

        self._assert_rejected_token_leaves_conversion_unchanged(card_data)

    def test_convert_to_recurring_card_retry_checks_duplicate_active_cards(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        card_data = {
            "token": "tok_convert_retry_duplicates",
            "cof_txnid": "cof_retry_duplicates",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4253",
        }
        self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(card_data),
        )
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        self.card_obj.create(
            self.cursor, self.uid, dict(card_data, partner_id=polissa.pagador.id)
        )
        before_modifications = self.modcontractual_obj.search(
            self.cursor, self.uid, [("polissa_id", "=", self.polissa_id)]
        )
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")

        with mock.patch.object(factura_obj, "migrate_recurring_card_invoices") as migrate:
            with self.assertRaises(osv.except_osv):
                self.polissa_obj.convert_to_recurring_card(
                    self.cursor, self.uid, self.polissa_id,
                    self._card_data_for_conversion(card_data),
                )

        migrate.assert_not_called()
        self.assertEqual(
            self.modcontractual_obj.search(
                self.cursor, self.uid, [("polissa_id", "=", self.polissa_id)]
            ),
            before_modifications,
        )

    def test_convert_to_recurring_card_creates_card_owned_by_contract_payer(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        other_partner_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "base", "res_partner_2"
        )[1]
        card_data = {
            "token": "tok_convert_other_payer",
            "cof_txnid": "cof_convert_other_payer",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4247",
        }
        existing_card_id = self.card_obj.create(
            self.cursor, self.uid, dict(card_data, partner_id=other_partner_id)
        )

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(card_data),
        )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["card"]["disposition"], "created")
        self.assertEqual(
            self.card_obj.read(
                self.cursor, self.uid, result["card"]["id"], ["partner_id"]
            )["partner_id"][0],
            self.polissa_obj.browse(
                self.cursor, self.uid, self.polissa_id
            ).pagador.id,
        )
        self.assertEqual(
            self.card_obj.read(
                self.cursor, self.uid, existing_card_id, ["partner_id"]
            )["partner_id"][0],
            other_partner_id,
        )

    def test_convert_to_recurring_card_skips_open_atr_check(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        card_data = {
            "token": "tok_convert_open_atr",
            "cof_txnid": "cof_convert_open_atr",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4248",
        }

        with mock.patch.object(
            self.polissa_obj, "check_modifiable_polissa"
        ) as check_modifiable:
            result = self.polissa_obj.convert_to_recurring_card(
                self.cursor,
                self.uid,
                self.polissa_id,
                self._card_data_for_conversion(card_data),
            )

        self.assertEqual(result["status"], "complete")
        check_modifiable.assert_called_once_with(
            self.cursor,
            self.uid,
            self.polissa_id,
            skip_atr_check=True,
            context={},
        )

    def test_convert_to_recurring_card_creates_today_modification(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        polissa_id = self.polissa_id
        original_bank = self.polissa_obj.browse(
            self.cursor, self.uid, polissa_id
        ).bank
        self.assertTrue(original_bank)
        bank_id = original_bank.id
        card_data = {
            "token": "tok_convert_today",
            "cof_txnid": "cof_convert_today",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4243",
        }

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, polissa_id,
            self._card_data_for_conversion(card_data),
        )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["card"]["disposition"], "created")
        self.assertEqual(result["contract"], {
            "id": polissa_id,
            "disposition": "updated",
            "effective_date": date.today().strftime("%Y-%m-%d"),
        })
        polissa = self.polissa_obj.browse(self.cursor, self.uid, polissa_id)
        self.assertEqual(polissa.creditcard.id, result["card"]["id"])
        self.assertEqual(polissa.tipo_pago.id, self.payment_type_id)
        self.assertEqual(polissa.payment_mode_id.id, self.payment_mode_id)
        self.assertFalse(polissa.bank)
        self.assertFalse(polissa.modcontractual_activa.bank)
        self.assertTrue(self.openerp.pool.get("res.partner.bank").browse(
            self.cursor, self.uid, bank_id
        ))

    def test_convert_to_recurring_card_clears_bank_for_equivalent_card(self):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        self.assertTrue(polissa.bank)
        card_data = {
            "token": "tok_convert_bank",
            "cof_txnid": "cof_convert_bank",
            "expiry_date": "12/35",
            "masked_number": "**** **** **** 4249",
        }
        card_id = self.card_obj.create(
            self.cursor, self.uid, dict(card_data, partner_id=polissa.pagador.id)
        )
        self.polissa_obj.write(
            self.cursor, self.uid, [self.polissa_id],
            {
                "payment_mode_id": self.payment_mode_id,
                "tipo_pago": self.payment_type_id,
                "creditcard": card_id,
            },
        )

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(card_data),
        )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["contract"]["disposition"], "updated")
        self.assertEqual(result["card"]["id"], card_id)
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        self.assertFalse(polissa.bank)
        self.assertFalse(polissa.modcontractual_activa.bank)

        retry = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(card_data),
        )
        self.assertEqual(retry["status"], "no-op")

    def _assert_recurring_card_replacement(
        self, original_expiry, reuse_replacement=False, shared_card=False
    ):
        self._ensure_modcontractual_for_polissa()
        self.polissa_obj.wkf_activa(self.cursor, self.uid, [self.polissa_id])
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        partner_id = polissa.pagador.id
        original_id = self.card_obj.create(
            self.cursor, self.uid,
            {
                "partner_id": partner_id,
                "token": "tok_replace_original",
                "cof_txnid": "cof_replace_original",
                "masked_number": "**** **** **** 1111",
                "expiry_date": original_expiry,
            },
        )
        original_payment = {
            "tipo_pago": self.payment_type_id,
            "payment_mode_id": self.payment_mode_id,
            "creditcard": original_id,
            "bank": False,
        }
        self.polissa_obj.write(self.cursor, self.uid, [self.polissa_id], original_payment)
        self.modcontractual_obj.write(
            self.cursor, self.uid, [polissa.modcontractual_activa.id], original_payment
        )
        other_polissa_id = False
        if shared_card:
            other_polissa_id = self.polissa_obj.copy(
                self.cursor, self.uid, self.polissa_id,
                default={"name": "SHARED-CARD-TEST", "state": "esborrany"},
            )
            self.polissa_obj.write(
                self.cursor, self.uid, [other_polissa_id],
                dict(original_payment, pagador=partner_id),
            )
        card_fields = ["active", "partner_id", "token", "cof_txnid", "masked_number", "expiry_date"]
        original_card = self.card_obj.read(self.cursor, self.uid, original_id, card_fields)
        replacement_data = {
            "token": "tok_replace_new",
            "cof_txnid": "cof_replace_new",
            "masked_number": "**** **** **** 9999",
            "expiry_date": "12/%02d" % ((date.today().year + 3) % 100),
        }
        replacement_id = False
        if reuse_replacement:
            replacement_id = self.card_obj.create(
                self.cursor, self.uid, dict(replacement_data, partner_id=partner_id)
            )
        card_domain = [("partner_id", "=", partner_id)]
        lookup_context = {"active_test": False}
        before_cards = set(self.card_obj.search(
            self.cursor, self.uid, card_domain, context=lookup_context
        ))

        result = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(replacement_data),
        )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["reason_code"], "converted")
        self.assertEqual(result["contract"], {
            "id": self.polissa_id,
            "disposition": "updated",
            "effective_date": date.today().strftime("%Y-%m-%d"),
        })
        self.assertEqual(result["card"]["disposition"],
                         "reused" if reuse_replacement else "created")
        if reuse_replacement:
            self.assertEqual(result["card"]["id"], replacement_id)
        replacement_id = result["card"]["id"]
        self.assertNotEqual(replacement_id, original_id)
        polissa = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        for contract in (polissa, polissa.modcontractual_activa):
            self.assertEqual(contract.creditcard.id, replacement_id)
            self.assertEqual(contract.tipo_pago.id, self.payment_type_id)
            self.assertEqual(contract.payment_mode_id.id, self.payment_mode_id)
            self.assertFalse(contract.bank)
        for field_name, value in replacement_data.items():
            self.assertEqual(getattr(polissa.creditcard, field_name), value)
        self.assertEqual(polissa.creditcard.partner_id.id, partner_id)
        self.assertTrue(polissa.creditcard.active)
        original_card["active"] = shared_card
        self.assertEqual(
            self.card_obj.read(self.cursor, self.uid, original_id, card_fields), original_card
        )
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        next_card = factura_obj._get_recurrent_card_for_factura(
            self.cursor, self.uid, mock.Mock(polissa_id=polissa)
        )
        self.assertEqual(next_card.id, replacement_id)
        if shared_card:
            other_polissa = self.polissa_obj.browse(self.cursor, self.uid, other_polissa_id)
            self.assertEqual(other_polissa.creditcard.id, original_id)
            self.assertEqual(other_polissa.pagador.id, partner_id)
            other_next_card = factura_obj._get_recurrent_card_for_factura(
                self.cursor, self.uid, mock.Mock(polissa_id=other_polissa)
            )
            self.assertEqual(other_next_card.id, original_id)
        modcon_domain = [("polissa_id", "=", self.polissa_id)]
        before_retry = self.modcontractual_obj.search(self.cursor, self.uid, modcon_domain)

        retry = self.polissa_obj.convert_to_recurring_card(
            self.cursor, self.uid, self.polissa_id,
            self._card_data_for_conversion(replacement_data),
        )

        self.assertEqual(retry["status"], "no-op")
        self.assertEqual(retry["card"], {"id": replacement_id, "disposition": "reused"})
        self.assertEqual(retry["contract"]["disposition"], "unchanged")
        self.assertEqual(
            self.modcontractual_obj.search(self.cursor, self.uid, modcon_domain), before_retry
        )
        self.assertEqual(
            set(self.card_obj.search(self.cursor, self.uid, card_domain, context=lookup_context)),
            before_cards | set([replacement_id]),
        )
        self.assertEqual(
            self.card_obj.read(self.cursor, self.uid, original_id, card_fields), original_card
        )

    def test_convert_to_recurring_card_replaces_expired_card(self):
        self._assert_recurring_card_replacement("12/%02d" % ((date.today().year - 1) % 100))

    def test_convert_to_recurring_card_replaces_unexpired_card(self):
        self._assert_recurring_card_replacement("12/%02d" % ((date.today().year + 1) % 100))

    def test_convert_to_recurring_card_replaces_card_with_existing_payer_card(self):
        self._assert_recurring_card_replacement(
            "12/%02d" % ((date.today().year + 1) % 100), reuse_replacement=True
        )

    def test_convert_to_recurring_card_keeps_shared_card_active(self):
        self._assert_recurring_card_replacement(
            "12/%02d" % ((date.today().year + 1) % 100), shared_card=True
        )

    def test_recurring_card_result_is_partial_for_remitted_noop_contract(self):
        result = self.polissa_obj._recurring_card_result(
            {"id": 10, "disposition": "reused"},
            {"id": 11, "disposition": "unchanged", "effective_date": "2026-09-07"},
            {"migrated": [], "remitted": [12], "failed": [], "unchanged": []},
            "2026-09-07",
        )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["reason_code"], "invoice_excluded_or_failed")
