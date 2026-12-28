# -*- coding: utf-8 -*-
from __future__ import absolute_import

from copy import deepcopy
from datetime import date

import mock
import netsvc
import pooler
from gridfs.errors import CorruptGridFile, NoFile
from destral import testing
from destral.patch import PatchNewCursors
from destral.transaction import Transaction
from som_holder_change.models import holder_change_reports
from tools import config
from osv import osv


class TestHolderChangeWww(testing.OOTestCase):

    _local_service = (
        "som_holder_change.models.holder_change_request.netsvc.LocalService"
    )
    _subscribe_member = (
        "som_polissa_soci.models.res_partner_address."
        "ResPartnerAddress.subscribe_partner_in_members_lists"
    )
    _unsubscribe_customer = (
        "som_polissa_soci.models.res_partner_address."
        "ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists"
    )
    _subscribe_customer = (
        "som_polissa_soci.models.res_partner_address."
        "ResPartnerAddress.subscribe_partner_in_customers_no_members_lists"
    )

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.raw_cursor = self.cursor
        self.new_cursors = PatchNewCursors()
        self.new_cursors.__enter__()
        # The workflow commits and opens cursors to isolate simulations.
        # Use Destral's transaction cursor so teardown can roll them all back.
        self.cursor = pooler.get_db(self.cursor.dbname).cursor()
        self.uid = self.txn.user
        self.www_obj = self.openerp.pool.get("som.holder.change.www")
        self.request_obj = self.openerp.pool.get("som.holder.change.request")
        self._original_simulate_holder_change = self.request_obj._simulate_holder_change
        self._simulation_savepoint = 0
        self.simulate_holder_change = mock.patch.object(
            self.request_obj,
            "_simulate_holder_change",
            side_effect=self._simulate_holder_change,
        ).start()
        self.imd_obj = self.openerp.pool.get("ir.model.data")
        self.polissa_obj = self.openerp.pool.get("giscedata.polissa")
        self.polissa_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_tarifa_018"
        )[1]
        self.polissa = self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        )
        self.pricelist_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "giscedata_facturacio", "pricelist_tarifas_electricidad"
        )[1]
        self.polissa_obj.write(
            self.cursor, self.uid, self.polissa_id,
            {"state": "activa", "llista_preu": self.pricelist_id},
        )
        lang_obj = self.openerp.pool.get("res.lang")
        if not lang_obj.search(self.cursor, self.uid, [("code", "=", "ca_ES")]):
            lang_obj.create(self.cursor, self.uid, {"name": "Català", "code": "ca_ES"})
        # create_request commits so requests from prior tests survive in this DB.
        self.cursor.execute(
            "UPDATE som_holder_change_request SET state = 'completed' "
            "WHERE polissa_id = %s AND state IN %s",
            (self.polissa_id, (
                "received", "awaiting_payment", "awaiting_signature", "queued",
            )),
        )
        self.original_local_service = netsvc.LocalService
        self.local_service_patch = mock.patch(self._local_service)
        self.local_service = self.local_service_patch.start()
        self.local_service.return_value.create.side_effect = self._create_report
        self.local_service.return_value._service.get_report_v.return_value = {
            "id": 1, "context": {},
        }
        self.local_service.return_value._service.create_html.side_effect = self._create_html_report
        self.render_card_reports = mock.patch.object(
            holder_change_reports, "render_snapshot",
            return_value={"contract_pdf": b"JVBERi1jYXJk", "mandate_pdf": False},
        ).start()
        self.send_mail = mock.patch.object(self.request_obj, "_send_mail").start()
        self.subscribe_member = mock.patch(self._subscribe_member).start()
        self.unsubscribe_customer = mock.patch(self._unsubscribe_customer).start()
        self.subscribe_customer = mock.patch(self._subscribe_customer).start()

    def tearDown(self):
        mock.patch.stopall()
        self.new_cursors.__exit__(None, None, None)
        self.txn.stop()

    def _simulate_holder_change(self, cursor, uid, request_id, context=None):
        self._simulation_savepoint += 1
        savepoint = "holder_change_simulation_{}".format(
            self._simulation_savepoint
        )
        self.raw_cursor.savepoint(savepoint)
        try:
            return self._original_simulate_holder_change(
                self.raw_cursor, uid, request_id, context=context
            )
        finally:
            self.raw_cursor.rollback(savepoint)

    def _create_report(self, cursor, uid, ids, data, context=None):
        return b"%PDF-document", "pdf"

    def _create_html_report(self, cursor, uid, ids, data, report_values, context=None):
        return "<html>{}</html>".format(
            context[holder_change_reports.CARD_PLACEHOLDER_CONTEXT]
        )

    def test_create_request_resolves_active_contract(self):
        result = self.www_obj.create_request(
            self.cursor, self.uid, self.payload()
        )

        self.assertTrue(result["success"], result)
        self.assertTrue(result["request_id"])
        request = self.request_obj.read(
            self.cursor,
            self.uid,
            result["request_id"],
            ["contract_pdf", "mandate_pdf", "polissa_id", "owner_change_type", "state"],
        )
        self.assertEqual(request["polissa_id"][0], self.polissa_id)
        self.assertEqual(request["owner_change_type"], "T")
        self.assertEqual(request["state"], "awaiting_signature")
        self.assertTrue(request["contract_pdf"])
        self.assertTrue(request["mandate_pdf"])
        self.assertEqual(
            [
                call[0][0]
                for call in self.local_service.call_args_list
                if call[0][0].startswith("report.")
            ],
            [
                "report.giscedata.polissa.contract.summary.full",
                "report.report_mandato",
            ],
        )

    def test_create_request_rejects_an_active_request_for_the_same_cups(self):
        first = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        second = self.www_obj.create_request(self.cursor, self.uid, self.payload())

        self.assertTrue(first["success"])
        self.assertFalse(second["success"])
        self.assertEqual(second["code"], "REQUEST_IN_PROGRESS")

    def test_create_request_rejects_same_holder(self):
        payload = self.payload()
        payload["contract_owner"]["vat"] = self.polissa.titular.vat.replace("ES", "")
        payload["contract_owner"].update({
            "proxy_name": "Representant Legal",
            "proxy_vat": "12345678Z",
        })

        result = self.www_obj.create_request(
            self.cursor, self.uid, payload
        )

        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "SAME_OWNER")

    def test_create_request_rejects_short_then_long_cups_duplicate(self):
        self._check_cups_alias_duplicate(False)

    def test_create_request_rejects_long_then_short_cups_duplicate(self):
        self._check_cups_alias_duplicate(True)

    def _check_cups_alias_duplicate(self, long_first):
        payload = self.payload()
        short_cups = self.polissa.cups.name[:20]
        long_cups = short_cups + "0F"
        payload["contract_info"]["cups"] = long_cups if long_first else short_cups
        first = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(first["success"], first)
        payload["contract_info"]["cups"] = short_cups if long_first else long_cups
        second = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertFalse(second["success"])
        self.assertEqual(second["code"], "REQUEST_IN_PROGRESS")
        self.simulate_holder_change.assert_called_once()

    def test_execute_accepts_prefixed_individual_vat(self):
        self._check_prefixed_individual_vat("ES12345678Z")

    def test_execute_accepts_prefixed_individual_vat_with_spaces(self):
        self._check_prefixed_individual_vat(" es 12345678 z ")

    def _check_prefixed_individual_vat(self, vat):
        payload = self.payload()
        payload["contract_owner"]["vat"] = vat
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(self.cursor, self.uid, result["request_id"])
        holder = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        ).titular
        self.assertEqual(holder.vat, "ES12345678Z")
        self.assertEqual(holder.name, "Nova Titular, Maria")

    def _set_old_contract_card(self):
        card_id = self.openerp.pool.get("res.partner.creditcard").create(
            self.cursor, self.uid,
            {"partner_id": self.polissa.pagador.id, "token": "old-holder-token",
             "masked_number": "**** 9876", "expiry_date": "12/30", "cof_txnid": "old-cof"},
        )
        values = {
            "creditcard": card_id,
            "payment_mode_id": self.imd_obj.get_object_reference(
                self.cursor, self.uid, "som_card_payment", "payment_mode_card_recurrent"
            )[1],
            "tipo_pago": self.imd_obj.get_object_reference(
                self.cursor, self.uid, "som_card_payment", "payment_type_card_recurrent"
            )[1],
            "bank": False,
        }
        self.polissa_obj.write(self.cursor, self.uid, self.polissa_id, values)
        return card_id

    def test_execute_changes_card_payment_to_bank_payment(self):
        old_card_id = self._set_old_contract_card()
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(self.cursor, self.uid, result["request_id"])
        contract = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertEqual(contract.payment_mode_id.name, "ENGINYERS")
        self.assertEqual(contract.tipo_pago.id, contract.payment_mode_id.type.id)
        self.assertNotEqual(contract.tipo_pago.code, "COBRAMENT_RECURRENT_TARGETA")
        self.assertEqual(contract.bank.iban, payload["iban"])
        self.assertEqual(contract.bank.partner_id.id, contract.pagador.id)
        self.assertFalse(contract.creditcard)
        self.assertEqual(self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        ).creditcard.id, old_card_id)

    def test_execute_changes_card_payment_to_new_holder_card(self):
        old_card_id = self._set_old_contract_card()
        self._check_card_execute_uses_real_card()
        self.assertEqual(self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        ).creditcard.id, old_card_id)

    def test_create_request_rejects_inactive_new_holder(self):
        payload = self.payload()
        payload["contract_owner"]["vat"] = "11223344B"
        self.openerp.pool.get("res.partner").create(
            self.cursor,
            self.uid,
            {"name": "Inactive holder", "vat": "ES11223344B", "active": False},
            context={"active_test": False},
        )

        result = self.www_obj.create_request(self.cursor, self.uid, payload)

        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "CUSTOMER_INACTIVE")

    def test_create_request_rejects_non_modifiable_contract(self):
        with mock.patch.object(
            self.www_obj,
            "_check_contract_modifiable",
            return_value=self.www_obj._error("CONTRACT_NOT_MODIFIABLE", "Open ATR"),
        ):
            result = self.www_obj.create_request(self.cursor, self.uid, self.payload())

        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "CONTRACT_NOT_MODIFIABLE")

    def test_create_request_requires_real_consent(self):
        payload = self.payload()
        payload["sepa_accepted"] = False

        result = self.www_obj.create_request(
            self.cursor, self.uid, payload
        )

        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "CONSENT_REQUIRED")

    def test_create_request_rejects_inactive_contract(self):
        inactive_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_0001"
        )[1]
        inactive = self.polissa_obj.browse(self.cursor, self.uid, inactive_id)
        payload = deepcopy(self.payload())
        payload["contract_info"]["cups"] = inactive.cups.name

        result = self.www_obj.create_request(
            self.cursor, self.uid, payload
        )

        self.assertFalse(result["success"])
        self.assertEqual(result["code"], "CONTRACT_NOT_ACTIVE")

    def test_card_request_prepares_once_and_waits_for_payment_then_signature(self):
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True

        result = self.www_obj.create_request(
            self.cursor, self.uid, payload
        )

        self.assertTrue(result["success"], result)
        request = self.request_obj.read(
            self.cursor,
            self.uid,
            result["request_id"],
            ["state", "contract_pdf", "mandate_pdf", "report_snapshot"],
        )
        self.assertEqual(request["state"], "awaiting_payment")
        self.assertFalse(request["contract_pdf"])
        self.assertFalse(request["mandate_pdf"])
        self.assertEqual(request["report_snapshot"]["version"], 1)
        self.assertEqual(len(request["report_snapshot"]["documents"]), 2)
        self.simulate_holder_change.assert_called_once()
        self.render_card_reports.assert_not_called()

        self.request_obj.prepare(self.cursor, self.uid, result["request_id"])
        self.simulate_holder_change.assert_called_once()
        self.assertEqual(
            self.request_obj.read(
                self.cursor, self.uid, result["request_id"], ["report_snapshot"]
            )["report_snapshot"],
            request["report_snapshot"],
        )
        self.render_card_reports.assert_not_called()

        card_values = {
            "creditcard_token": "card-token",
            "creditcard_masked_number": "**** **** **** 1234",
            "creditcard_expiry_date": "12/30",
            "creditcard_cof_txnid": "cof-transaction",
        }

        response = self.www_obj.add_payment_card_data(
            self.cursor,
            self.uid,
            result["request_id"],
            payload["contract_info"]["cups"],
            card_values,
        )

        self.assertEqual(response["state"], "awaiting_signature")
        self.simulate_holder_change.assert_called_once()
        self.render_card_reports.assert_called_once()
        self.assertEqual(self.render_card_reports.call_args[0][1], "**** **** **** 1234")
        request = self.request_obj.read(
            self.cursor,
            self.uid,
            result["request_id"],
            ["state", "contract_pdf", "mandate_pdf"] + list(card_values.keys()),
        )
        self.assertEqual(request["state"], "awaiting_signature")
        self.assertTrue(request["contract_pdf"])
        self.assertFalse(request["mandate_pdf"])
        for field, value in card_values.items():
            self.assertEqual(request[field], value)

    def test_card_data_retries_documents_without_repeating_simulation(self):
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        card_values = {
            "creditcard_token": "card-token",
            "creditcard_masked_number": "**** **** **** 1234",
            "creditcard_expiry_date": "12/30",
            "creditcard_cof_txnid": "cof-transaction",
        }

        self.render_card_reports.side_effect = Exception("PDF rendering failed")
        with mock.patch.object(self.request_obj, "_simulate_holder_change") as simulate:
            with self.assertRaises(Exception):
                self.www_obj.add_payment_card_data(
                    self.cursor,
                    self.uid,
                    result["request_id"],
                    payload["contract_info"]["cups"],
                    card_values,
                )
            simulate.assert_not_called()

        request = self.request_obj.read(
            self.cursor,
            self.uid,
            result["request_id"],
            ["state", "creditcard_token"],
        )
        self.assertEqual(request["state"], "awaiting_payment")
        self.assertEqual(request["creditcard_token"], card_values["creditcard_token"])

        self.render_card_reports.side_effect = None
        response = self.www_obj.add_payment_card_data(
            self.cursor,
            self.uid,
            result["request_id"],
            payload["contract_info"]["cups"],
            card_values,
        )

        self.assertEqual(response["state"], "awaiting_signature")
        self.simulate_holder_change.assert_called_once()
        self.assertEqual(self.render_card_reports.call_count, 2)

    def test_card_simulation_failure_prevents_payment_state(self):
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True
        with mock.patch.object(
            self.request_obj, "_run_m1", side_effect=Exception("Invalid M1")
        ):
            response = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(response["code"], "SIMULATION_ERROR")
        self.render_card_reports.assert_not_called()

    def test_card_report_preparation_failure_prevents_payment_state(self):
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True
        with mock.patch.object(
            holder_change_reports, "prepare_snapshot", side_effect=Exception("Invalid report")
        ):
            response = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(response["code"], "SIMULATION_ERROR")
        self.render_card_reports.assert_not_called()

    def test_card_snapshot_uses_real_translated_reports(self):
        self.local_service_patch.stop()
        mock.patch.dict(holder_change_reports.netsvc.SERVICES).start()
        tax_obj = self.openerp.pool.get("account.tax")
        conf_obj = self.openerp.pool.get("res.config")
        for key, tax_name in (
            ("default_iva_21_tax_id", "IVA 21%"),
            ("default_iese_tax_id", "Impuesto especial sobre la electricidad"),
        ):
            tax_id = tax_obj.search(self.cursor, self.uid, [("name", "=", tax_name)])[0]
            conf_obj.set(self.cursor, self.uid, key, tax_id)
        holder_change_reports.PuppeteerParser(
            "report.giscedata.polissa.contract.summary",
            "report.backend.contract.summary",
            "som_polissa_condicions_generals/report/contract_summary_puppeteer.mako",
            params={},
        )
        holder_change_reports.PuppeteerParser(
            "report.giscedata.polissa",
            "report.backend.condicions.particulars",
            "som_polissa_condicions_generals/report/condicions_particulars_puppeteer.mako",
            params={},
        )
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True

        def prepare_request(cursor, uid, request_id, context=None):
            self.request_obj.prepare(cursor, uid, request_id, context=context)

        mock.patch.dict(config.options, {"default_lang": "ca_ES"}).start()
        with mock.patch.object(
            self.www_obj, "_prepare_stored_request", side_effect=prepare_request
        ):
            with mock.patch.object(holder_change_reports.PuppeteerParser, "render") as render:
                response = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(response["success"], response)
        render.assert_not_called()
        request = self.request_obj.read(
            self.cursor, self.uid, response["request_id"], ["report_snapshot", "contract_number"]
        )
        snapshot = request["report_snapshot"]
        for document in snapshot["documents"]:
            self.assertIn(snapshot["card_placeholder"], document["html"])
            self.assertIn(request["contract_number"], document["html"])
        self.assertIn("**** **** ****", snapshot["documents"][0]["html"])

    def test_transfer_preserves_current_price_list_in_reports_and_execution(self):
        self._check_preserved_price_list(subrogation=False)

    def test_subrogation_preserves_current_price_list_in_reports_and_execution(self):
        self._check_preserved_price_list(subrogation=True)

    def _check_preserved_price_list(self, subrogation):
        payload = self.payload()
        if subrogation:
            payload["especial_cases"]["reason_death"] = True
            payload["attachments"] = [{
                "filename": "death-certificate.pdf", "category": "holder_change_death",
                "datas": "JVBERi0xLjQ=",
            }]
        report_price_lists = []

        def check_report(cursor, uid, ids, data, context=None):
            if self.local_service.call_args[0][0] != "report.report_mandato":
                contract = self.polissa_obj.browse(cursor, uid, ids[0])
                report_price_lists.append(contract.llista_preu.id)
            return b"%PDF-document", "pdf"

        self.local_service.return_value.create.side_effect = check_report
        response = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(response["success"], response)
        self.assertEqual(report_price_lists, [self.pricelist_id])
        self.queue_request(response["request_id"])
        execution = self.request_obj.execute(self.cursor, self.uid, response["request_id"])
        contract = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertEqual(contract.llista_preu.id, self.pricelist_id)

    def test_missing_contract_price_list_returns_explicit_preparation_error(self):
        self.polissa_obj.write(
            self.cursor, self.uid, [self.polissa_id], {"llista_preu": False}
        )
        response = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        self.assertFalse(response["success"], response)
        self.assertEqual(response["code"], "SIMULATION_ERROR")
        self.assertIn("price list", response["error"])
        self.local_service.return_value.create.assert_not_called()

    def test_card_data_rejects_missing_snapshot_without_simulating(self):
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.cursor.execute(
            "UPDATE som_holder_change_request SET report_snapshot = NULL WHERE id = %s",
            (result["request_id"],),
        )
        with self.assertRaises(Exception):
            self.www_obj.add_payment_card_data(
                self.cursor, self.uid, result["request_id"], payload["contract_info"]["cups"],
                {"creditcard_token": "token", "creditcard_masked_number": "**** 1234",
                 "creditcard_expiry_date": "12/30", "creditcard_cof_txnid": "cof"},
            )
        self.simulate_holder_change.assert_called_once()
        self.render_card_reports.assert_not_called()

    def test_card_data_rejects_missing_or_repeated_values(self):
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True
        result = self.www_obj.create_request(
            self.cursor, self.uid, payload
        )
        card_values = {
            "creditcard_token": "card-token",
            "creditcard_masked_number": "**** **** **** 1234",
            "creditcard_expiry_date": "12/30",
            "creditcard_cof_txnid": "cof-transaction",
        }

        with self.assertRaises(Exception):
            self.www_obj.add_payment_card_data(
                self.cursor,
                self.uid,
                result["request_id"],
                payload["contract_info"]["cups"],
                {},
            )
        self.www_obj.add_payment_card_data(
            self.cursor,
            self.uid,
            result["request_id"],
            payload["contract_info"]["cups"],
            card_values,
        )
        with self.assertRaises(Exception):
            self.www_obj.add_payment_card_data(
                self.cursor,
                self.uid,
                result["request_id"],
                payload["contract_info"]["cups"],
                card_values,
            )

    def test_card_data_rejects_request_for_a_different_cups(self):
        payload = self.payload()
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True
        result = self.www_obj.create_request(self.cursor, self.uid, payload)

        with self.assertRaises(Exception):
            self.www_obj.add_payment_card_data(
                self.cursor, self.uid, result["request_id"], "ES0000000000000000AA", {}
            )

    def test_card_execute_uses_real_card_after_single_pre_payment_simulation(self):
        self._check_card_execute_uses_real_card()

    def _check_card_execute_uses_real_card(self):
        payload = self.payload()
        payload["linked_member"] = "new_member"
        payload["payment_type"] = "tpv"
        del payload["iban"]
        del payload["sepa_accepted"]
        payload["payment_authorization_accepted"] = True
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.www_obj.add_payment_card_data(
            self.cursor, self.uid, result["request_id"], payload["contract_info"]["cups"],
            {"creditcard_token": "real-token", "creditcard_masked_number": "**** 1234",
             "creditcard_expiry_date": "12/30", "creditcard_cof_txnid": "real-cof"},
        )
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(self.cursor, self.uid, result["request_id"])
        contract = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertEqual(contract.creditcard.token, "real-token")
        self.assertEqual(contract.creditcard.masked_number, "**** 1234")
        self.assertEqual(contract.creditcard.partner_id.id, contract.titular.id)
        self.assertEqual(contract.tipo_pago.code, "COBRAMENT_RECURRENT_TARGETA")
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        self.assertEqual(contract.name, request.contract_number)
        self.simulate_holder_change.assert_called_once()
        self.render_card_reports.assert_called_once()

    def test_wait_for_signature_documents_retries_missing_pdf(self):
        self._check_wait_for_signature_documents({"id": 1, "doc_file": False})

    def test_wait_for_signature_documents_retries_missing_gridfs_file(self):
        self._check_wait_for_signature_documents(NoFile("Not yet available"))

    def test_wait_for_signature_documents_retries_corrupt_gridfs_file(self):
        self._check_wait_for_signature_documents(CorruptGridFile("no chunk #8"))

    def _check_wait_for_signature_documents(self, first_result):
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        document_obj = self.openerp.pool.get("giscedata.signatura.documents")
        first_read = first_result if isinstance(first_result, Exception) else [first_result]
        with mock.patch.object(process_obj, "read", return_value={"files": [1, 2]}):
            with mock.patch.object(document_obj, "read", side_effect=[
                first_read,
                [{"id": 1, "doc_file": b"JVBERi0="}, {"id": 2, "doc_file": False}],
                [{"id": 1, "doc_file": b"JVBERi0="}, {"id": 2, "doc_file": b"JVBERi0="}],
            ]) as read:
                with mock.patch("som_holder_change.www.holder_change_www.time.sleep"):
                    self.assertTrue(self.www_obj._wait_for_signature_documents(
                        self.cursor, self.uid, 42, context={"bin_size": True}
                    ))
        self.assertEqual(read.call_count, 3)
        self.assertFalse(read.call_args[1]["context"]["bin_size"])

    def test_wait_for_signature_documents_times_out(self):
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        document_obj = self.openerp.pool.get("giscedata.signatura.documents")
        with mock.patch.object(process_obj, "read", return_value={"files": [1]}):
            with mock.patch.object(document_obj, "read", return_value=[{"doc_file": False}]):
                with mock.patch(
                    "som_holder_change.www.holder_change_www.time.time",
                    side_effect=[0, 1, 11],
                ):
                    with mock.patch("som_holder_change.www.holder_change_www.time.sleep"):
                        with self.assertRaises(Exception):
                            self.www_obj._wait_for_signature_documents(
                                self.cursor, self.uid, 42
                            )

    def test_wait_for_signature_documents_times_out_with_corrupt_gridfs_file(self):
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        document_obj = self.openerp.pool.get("giscedata.signatura.documents")
        with mock.patch.object(process_obj, "read", return_value={"files": [1, 2]}):
            with mock.patch.object(
                document_obj, "read", side_effect=CorruptGridFile("no chunk #0")
            ) as read:
                with mock.patch(
                    "som_holder_change.www.holder_change_www.time"
                ) as clock:
                    clock.time.side_effect = [0, 1, 2, 11]
                    with mock.patch(
                        "som_holder_change.www.holder_change_www.time.sleep"
                    ) as sleep:
                        with mock.patch(
                            "som_holder_change.www.holder_change_www.logging.getLogger"
                        ) as get_logger:
                            with self.assertRaises(osv.except_osv):
                                self.www_obj._wait_for_signature_documents(
                                    self.cursor, self.uid, 42
                                )
        self.assertEqual(read.call_count, 2)
        self.assertEqual(sleep.call_args_list, [mock.call(0.2), mock.call(0.2)])
        self.assertEqual(get_logger.return_value.warning.call_count, 1)

    def test_sign_request_waits_for_request_pdf_even_when_state_is_ready(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        original_read = self.request_obj.read
        pdf_reads = []

        def delayed_pdf(cursor, uid, ids, fields=None, context=None, **kwargs):
            values = original_read(cursor, uid, ids, fields, context=context, **kwargs)
            if fields == ["state", "contract_pdf"]:
                pdf_reads.append(True)
                if len(pdf_reads) == 1:
                    values["contract_pdf"] = False
            return values

        with mock.patch.object(self.request_obj, "read", side_effect=delayed_pdf):
            with mock.patch.object(process_obj, "start", return_value=True) as start:
                with mock.patch.object(
                    self.www_obj, "_wait_for_signature_url",
                    return_value="https://app.signaturit.com/document/signature",
                ):
                    with mock.patch("som_holder_change.www.holder_change_www.time.sleep"):
                        self.www_obj.sign_request(
                            self.cursor, self.uid, result["request_id"],
                            payload["contract_info"]["cups"],
                        )
        self.assertEqual(len(pdf_reads), 2)
        start.assert_called_once()

    def test_sign_request_does_not_start_with_missing_documents(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        with mock.patch.object(
            self.www_obj, "_wait_for_signature_documents",
            side_effect=Exception("Documents timed out"),
        ):
            with mock.patch.object(process_obj, "start") as start:
                with self.assertRaises(Exception):
                    self.www_obj.sign_request(
                        self.cursor, self.uid, result["request_id"],
                        payload["contract_info"]["cups"],
                    )
        start.assert_not_called()
        request = self.request_obj.read(
            self.cursor, self.uid, result["request_id"], ["signature_process_id"]
        )
        self.assertTrue(request["signature_process_id"])

    def test_sign_request_does_not_start_with_corrupt_documents(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        document_obj = self.openerp.pool.get("giscedata.signatura.documents")
        with mock.patch.object(
            document_obj, "read", side_effect=CorruptGridFile("no chunk #0")
        ) as read:
            with mock.patch(
                "som_holder_change.www.holder_change_www.time"
            ) as clock:
                clock.time.side_effect = [0, 1, 2, 3, 4, 13]
                with mock.patch("som_holder_change.www.holder_change_www.time.sleep"):
                    with mock.patch.object(process_obj, "start") as start:
                        with self.assertRaises(osv.except_osv):
                            self.www_obj.sign_request(
                                self.cursor, self.uid, result["request_id"],
                                payload["contract_info"]["cups"],
                            )
        self.assertEqual(read.call_count, 2)
        start.assert_not_called()
        request = self.request_obj.read(
            self.cursor, self.uid, result["request_id"], ["signature_process_id"]
        )
        self.assertTrue(request["signature_process_id"])

    def test_sign_request_keeps_process_after_url_wait_failure(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        lang_obj = self.openerp.pool.get("res.lang")
        lang_ids = lang_obj.search(
            self.cursor, self.uid, [("code", "=", payload["contract_owner"]["lang"])]
        )
        if not lang_ids:
            lang_obj.create(
                self.cursor,
                self.uid,
                {"name": "Català", "code": payload["contract_owner"]["lang"]},
            )

        with mock.patch.object(process_obj, "start", return_value=True):
            with mock.patch.object(
                self.www_obj,
                "_wait_for_signature_url",
                side_effect=Exception("Signature URL timed out"),
            ) as wait_for_signature_url:
                with self.assertRaises(Exception) as raised:
                    self.www_obj.sign_request(
                        self.cursor,
                        self.uid,
                        result["request_id"],
                        payload["contract_info"]["cups"],
                    )
        self.assertTrue(wait_for_signature_url.called, raised.exception)

        self.cursor.rollback()
        with pooler.get_db(self.cursor.dbname).cursor() as verification_cursor:
            request = self.request_obj.read(
                verification_cursor,
                self.uid,
                result["request_id"],
                ["signature_process_id"],
            )
        self.assertTrue(request["signature_process_id"])
        process = process_obj.read(
            self.cursor,
            self.uid,
            request["signature_process_id"][0],
            ["template_id", "template_res_id"],
        )
        template_id = self.imd_obj.get_object_reference(
            self.cursor,
            self.uid,
            "som_holder_change",
            "email_signature_process_holder_change",
        )[1]
        self.assertEqual(process["template_id"][0], template_id)
        self.assertEqual(process["template_res_id"], result["request_id"])

    def test_sign_request_retries_process_after_start_failure(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        lang_obj = self.openerp.pool.get("res.lang")
        signature_url = (
            "https://sign-app.sandbox.signaturit.com/v1/ca/signature/document"
            "?token=test-app.document%2Fvalue&lang=ca#document"
        )
        lang_ids = lang_obj.search(
            self.cursor, self.uid, [("code", "=", payload["contract_owner"]["lang"])]
        )
        if not lang_ids:
            lang_obj.create(
                self.cursor,
                self.uid,
                {"name": "Català", "code": payload["contract_owner"]["lang"]},
            )
        request = self.request_obj.browse(
            self.cursor, self.uid, result["request_id"]
        )
        process_id = process_obj.create(
            self.cursor,
            self.uid,
            self.www_obj._signature_process_values(self.cursor, self.uid, request),
        )
        self.request_obj.write(
            self.cursor,
            self.uid,
            [result["request_id"]],
            {"signature_process_id": process_id},
        )

        with mock.patch.object(
            process_obj,
            "start",
            side_effect=[Exception("Provider unavailable"), True],
        ) as start:
            with mock.patch.object(
                self.www_obj,
                "_wait_for_signature_url",
                return_value=signature_url,
            ) as wait_for_signature_url:
                with self.assertRaises(Exception):
                    self.www_obj.sign_request(
                        self.cursor,
                        self.uid,
                        result["request_id"],
                        payload["contract_info"]["cups"],
                    )
                response = self.www_obj.sign_request(
                    self.cursor,
                    self.uid,
                    result["request_id"],
                    payload["contract_info"]["cups"],
                )
                process_obj.write(
                    self.cursor, self.uid, [process_id], {"signature_url": signature_url}
                )
                reused_response = self.www_obj.sign_request(
                    self.cursor, self.uid, result["request_id"], payload["contract_info"]["cups"]
                )

        request = self.request_obj.read(
            self.cursor,
            self.uid,
            result["request_id"],
            ["signature_process_id"],
        )
        self.assertEqual(request["signature_process_id"][0], process_id)
        self.assertEqual(start.call_count, 2)
        wait_for_signature_url.assert_called_once()
        self.assertEqual(response["url"], signature_url)
        self.assertEqual(reused_response["url"], signature_url)

    def test_sign_request_does_not_start_if_process_association_fails(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")

        with mock.patch.object(process_obj, "create", return_value=42) as create:
            with mock.patch.object(
                self.request_obj,
                "write",
                side_effect=Exception("Association failed"),
            ) as write:
                with mock.patch.object(process_obj, "start") as start:
                    with self.assertRaises(Exception):
                        self.www_obj.sign_request(
                            self.cursor,
                            self.uid,
                            result["request_id"],
                            payload["contract_info"]["cups"],
                        )

        self.assertIs(create.call_args[0][0], write.call_args[0][0])
        start.assert_not_called()

    def test_execute_request_queues_without_checking_signature_status(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        process_id = process_obj.create(
            self.cursor, self.uid,
            {"template_id": self.imd_obj.get_object_reference(
                self.cursor, self.uid, "som_holder_change",
                "email_signature_process_holder_change",
            )[1], "template_res_id": result["request_id"], "delivery_type": "url"},
        )
        self.request_obj.write(
            self.cursor, self.uid, [result["request_id"]],
            {"signature_process_id": process_id},
        )

        with mock.patch.object(process_obj, "update") as update:
            with mock.patch.object(self.www_obj, "execute_request_async") as enqueue:
                response = self.www_obj.execute_request(
                    self.cursor, self.uid, result["request_id"],
                    payload["contract_info"]["cups"],
                )
                # The form button must reuse the same queued request, not
                # dispatch another job when pressed repeatedly.
                for _attempt in range(2):
                    self.assertTrue(self.request_obj.check_signature_and_execute(
                        self.cursor, self.uid, [result["request_id"]]
                    ))

        self.assertEqual(response["state"], "queued")
        update.assert_not_called()
        enqueue.assert_called_once()
        self.assertEqual(
            self.request_obj.read(
                self.cursor, self.uid, request.id, ["state"]
            )["state"],
            "queued",
        )

    def test_execute_request_restores_signature_state_when_enqueue_fails(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        process_id = process_obj.create(
            self.cursor, self.uid,
            {"template_id": self.imd_obj.get_object_reference(
                self.cursor, self.uid, "som_holder_change",
                "email_signature_process_holder_change",
            )[1], "template_res_id": result["request_id"], "delivery_type": "url"},
        )
        self.request_obj.write(
            self.cursor, self.uid, [result["request_id"]],
            {"signature_process_id": process_id},
        )

        with mock.patch.object(
            self.www_obj, "execute_request_async",
            side_effect=Exception("Queue unavailable"),
        ):
            with self.assertRaises(Exception):
                self.www_obj.execute_request(
                    self.cursor, self.uid, result["request_id"],
                    payload["contract_info"]["cups"],
                )

        request = self.request_obj.read(
            self.cursor, self.uid, result["request_id"], ["state", "error_code"]
        )
        self.assertEqual(request["state"], "awaiting_signature")
        self.assertEqual(request["error_code"], "QUEUE_ERROR")

    def test_signature_retry_waits_until_process_completes(self):
        request = mock.Mock(signature_process_id=mock.Mock(id=42))
        db = mock.Mock()
        tmp_cursor = db.cursor.return_value
        process_obj = self.openerp.pool.get("giscedata.signatura.process")

        with mock.patch.object(self.request_obj, "browse", return_value=request):
            with mock.patch.object(
                process_obj, "read", side_effect=[
                    {"status": "doing"}, {"status": "doing"}, {"status": "completed"}
                ]
            ):
                with mock.patch.object(process_obj, "update") as update:
                    with mock.patch(
                        "som_holder_change.www.holder_change_www.pooler.get_db",
                        return_value=db,
                    ):
                        with mock.patch(
                            "som_holder_change.www.holder_change_www.time.sleep"
                        ) as sleep:
                            result = self.www_obj._signature_allows_execution(
                                self.cursor, self.uid, 1,
                                context={"signature_attempts": 2},
                            )

        self.assertTrue(result["completed"])
        update.assert_called_once()
        self.assertEqual(tmp_cursor.commit.call_count, 1)
        self.assertEqual(tmp_cursor.close.call_count, 2)
        sleep.assert_called_once_with(10)

    def test_pending_signature_returns_to_awaiting_signature_without_execution_error(self):
        request_id = self.request_obj.create(
            self.cursor, self.uid, self.request_values_for_www()
        )
        self.request_obj.write(
            self.cursor, self.uid, [request_id], {"state": "awaiting_signature"}
        )
        self.request_obj.write(
            self.cursor, self.uid, [request_id], {"state": "queued"}
        )
        with mock.patch.object(
            self.request_obj, "execute"
        ) as execute:
            self.www_obj._return_to_signature_wait(
                self.cursor, self.uid, request_id,
                {"code": "SIGNATURE_PENDING",
                 "message": "The signature is still pending. Please retry later."},
            )

        request = self.request_obj.read(
            self.cursor, self.uid, request_id, ["state", "error_code"]
        )
        self.assertEqual(request["state"], "awaiting_signature")
        self.assertEqual(request["error_code"], "SIGNATURE_PENDING")
        execute.assert_not_called()

    def request_values_for_www(self):
        return {
            "polissa_id": self.polissa_id,
            "cups": self.polissa.cups.name,
            "owner_change_type": "T",
            "payload": self.payload(),
            "signature_process_id": self.openerp.pool.get(
                "giscedata.signatura.process"
            ).create(
                self.cursor, self.uid,
                {"template_id": self.imd_obj.get_object_reference(
                    self.cursor, self.uid, "som_holder_change",
                    "email_signature_process_holder_change",
                )[1], "template_res_id": 1, "delivery_type": "url"},
            ),
        }

    def test_simulation_uses_dry_run_context_without_mutating_caller_context(self):
        caller_context = {"is_dry_run": False, "caller_marker": True}

        with mock.patch.object(
            self.request_obj,
            "_run_holder_change",
            wraps=self.request_obj._run_holder_change,
        ) as run_holder_change:
            result = self.www_obj.create_request(
                self.cursor, self.uid, self.payload(), context=caller_context
            )

        self.assertTrue(result["success"], result)
        run_holder_change.assert_called_once()
        simulation_context = run_holder_change.call_args[1]["context"]
        self.assertTrue(run_holder_change.call_args[1]["temporary"])
        self.assertTrue(simulation_context["is_dry_run"])
        self.assertNotIn("in_rollback_transaction", simulation_context)
        self.assertEqual(
            caller_context, {"is_dry_run": False, "caller_marker": True}
        )

    def test_simulation_only_persists_reserved_references(self):
        partner_obj = self.openerp.pool.get("res.partner")
        bank_obj = self.openerp.pool.get("res.partner.bank")
        mandate_obj = self.openerp.pool.get("payment.mandate")
        switching_obj = self.openerp.pool.get("giscedata.switching")
        self.polissa_obj.write(
            self.cursor, self.uid, self.polissa_id, {"donatiu": False}
        )
        old_polissa = self.polissa_obj.read(
            self.cursor, self.uid, self.polissa_id,
            ["donatiu", "no_estimable", "observacions", "observacions_estimacio"],
        )
        vat = "ES12345678Z"
        iban = self.payload()["iban"]
        counts_before = {
            "partner": partner_obj.search_count(
                self.cursor, self.uid, [("vat", "=", vat)]
            ),
            "bank": bank_obj.search_count(
                self.cursor, self.uid, [("iban", "=", iban)]
            ),
            "switching": switching_obj.search_count(self.cursor, self.uid, []),
        }

        result = self.www_obj.create_request(
            self.cursor, self.uid, dict(self.payload(), linked_member="new_member")
        )

        request = self.request_obj.read(
            self.cursor,
            self.uid,
            result["request_id"],
            ["contract_number", "mandate_number"],
        )
        self.assertTrue(request["contract_number"])
        self.assertTrue(request["mandate_number"])
        self.assertEqual(
            partner_obj.search_count(self.cursor, self.uid, [("vat", "=", vat)]),
            counts_before["partner"],
        )
        self.assertEqual(
            bank_obj.search_count(self.cursor, self.uid, [("iban", "=", iban)]),
            counts_before["bank"],
        )
        self.assertEqual(
            mandate_obj.search_count(
                self.cursor, self.uid, [("name", "=", request["mandate_number"])]
            ),
            0,
        )
        self.assertEqual(
            switching_obj.search_count(self.cursor, self.uid, []),
            counts_before["switching"],
        )
        self.assertFalse(self.polissa_obj.search(
            self.cursor, self.uid, [("name", "=", request["contract_number"])]
        ))
        self.assertEqual(
            self.polissa_obj.read(
                self.cursor, self.uid, self.polissa_id,
                ["donatiu", "no_estimable", "observacions", "observacions_estimacio"],
            ),
            old_polissa,
        )

    def test_execute_completes_once_without_duplicate_m1(self):
        payload = self.payload()
        payload["linked_member"] = "new_member"
        payload["contract_owner"]["vat"] = "98765432M"
        result = self.www_obj.create_request(
            self.cursor, self.uid, payload
        )
        self.queue_request(result["request_id"])

        first_result = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )
        second_result = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        self.assertEqual(first_result, second_result)
        request = self.request_obj.read(
            self.cursor,
            self.uid,
            result["request_id"],
            ["state", "attempt_count", "switching_id", "result_polissa_id"],
        )
        self.assertEqual(request["state"], "completed")
        self.assertEqual(request["attempt_count"], 1)
        self.assertEqual(request["switching_id"][0], first_result["switching_id"])
        self.assertEqual(
            request["result_polissa_id"][0], first_result["result_polissa_id"]
        )
        self.assertEqual(self.send_mail.call_count, 3)
        self.assertEqual(self.send_mail.call_args_list[0][0][2:4], (
            "giscedata_switching", "notification_atr_M1_01"
        ))
        self.assertEqual(self.send_mail.call_args_list[1][0][2:4], (
            "som_switching", "email_validacio_dades_canvi_titular"
        ))
        self.assertEqual(self.send_mail.call_args_list[2][0][2:4], (
            "som_polissa_soci", "nou_soci_mail_webforms"
        ))
        switching = self.openerp.pool.get("giscedata.switching").browse(
            self.cursor, self.uid, first_result["switching_id"]
        )
        self.assertEqual(switching.state, "open")
        self.assertEqual(switching.proces_id.name, "M1")
        self.assertEqual(switching.get_pas().sollicitudadm, "S")
        self.assertEqual(switching.get_pas().canvi_titular, "T")
        result_polissa = self.polissa_obj.browse(
            self.cursor, self.uid, first_result["result_polissa_id"]
        )
        self.assertTrue(result_polissa.donatiu)
        self.assertEqual(result_polissa.soci.id, result_polissa.titular.id)
        invoice_number = "QUOTA-SOCIA-CANVI-TITULAR-{}".format(result["request_id"])
        invoice_obj = self.openerp.pool.get("account.invoice")
        invoice_ids = invoice_obj.search(
            self.cursor, self.uid,
            [("partner_id", "=", result_polissa.titular.id), ("number", "=", invoice_number)],
        )
        self.assertEqual(len(invoice_ids), 1)
        invoice = invoice_obj.browse(self.cursor, self.uid, invoice_ids[0])
        self.assertEqual(invoice.state, "draft")
        self.assertFalse(invoice.sii_to_send)
        self.assertEqual(invoice.mandate_id.payment_type, "one_payment")
        self.assertEqual(
            invoice.mandate_id.reference,
            "res.partner,{}".format(result_polissa.titular.id),
        )
        self.assertEqual(switching.get_pas().activacio_cicle, "A")
        self.assertEqual(switching.get_pas().cont_nom, "Maria Nova Titular")
        self.assertEqual(switching.get_pas().cont_telefons[0].numero, "600000000")
        result_polissa = self.polissa_obj.browse(
            self.cursor, self.uid, first_result["result_polissa_id"]
        )
        self.assertTrue(result_polissa.data_firma_contracte)
        old_polissa = self.openerp.pool.get("giscedata.polissa").browse(
            self.cursor, self.uid, self.polissa_id
        )
        self.assertIn("Canvi de titular", old_polissa.observacions_estimacio)
        self.assertTrue(old_polissa.no_estimable)
        self.assertIn("Nou Titular: Nova Titular, Maria", old_polissa.observacions)
        self.assertIn("contract_owner", switching.user_observations)
        self.assertNotIn("JVBERi0xLjQ", switching.user_observations)

    def test_transfer_can_disable_inherited_voluntary_donation(self):
        self.polissa_obj.write(
            self.cursor, self.uid, self.polissa_id, {"donatiu": True}
        )
        payload = self.payload()
        payload["donation"] = False
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.queue_request(result["request_id"])

        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        result_polissa = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        old_polissa = self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        )
        self.assertFalse(result_polissa.donatiu)
        self.assertTrue(old_polissa.donatiu)

    def test_subrogation_reports_use_future_holder_and_mandate(self):
        self._check_subrogation_report_holder(False)

    def test_card_subrogation_snapshot_uses_future_holder(self):
        self._check_subrogation_report_holder(True)

    def _check_subrogation_report_holder(self, card_payment):
        payload = self.payload()
        payload["especial_cases"]["reason_death"] = True
        payload["attachments"] = [{
            "filename": "death-certificate.pdf",
            "category": "holder_change_death",
            "datas": "JVBERi0xLjQ=",
        }]
        if card_payment:
            payload["payment_type"] = "tpv"
            payload.pop("iban", None)
            payload["payment_authorization_accepted"] = True
        original = self.polissa_obj.read(
            self.cursor, self.uid, self.polissa_id,
            ["titular", "pagador", "direccio_pagament", "direccio_notificacio", "bank"],
        )
        rendered_contracts = []
        rendered_mandates = []

        def check_contract(cursor, uid, polissa_id):
            polissa = self.polissa_obj.browse(cursor, uid, polissa_id)
            self.assertEqual(polissa.titular.name, "Nova Titular, Maria")
            self.assertEqual(polissa.titular.vat, "ES" + payload["contract_owner"]["vat"])
            self.assertEqual(polissa.pagador.id, polissa.titular.id)
            self.assertEqual(polissa.direccio_pagament.partner_id.id, polissa.titular.id)
            self.assertEqual(polissa.direccio_notificacio.id, polissa.direccio_pagament.id)
            self.assertEqual(
                polissa.direccio_pagament.nv,
                payload["contract_owner"]["address"]["street"],
            )
            if card_payment:
                self.assertTrue(polissa.creditcard)
            else:
                self.assertEqual(polissa.bank.iban, "ES9121000418450200051332")
            rendered_contracts.append(polissa_id)

        def create_report(cursor, uid, ids, data, context=None):
            if self.local_service.call_args[0][0] == "report.report_mandato":
                mandate = self.openerp.pool.get("payment.mandate").browse(cursor, uid, ids[0])
                self.assertEqual(mandate.debtor_name, "Nova Titular, Maria")
                self.assertEqual(mandate.debtor_iban, "ES9121000418450200051332")
                rendered_mandates.append(ids[0])
            else:
                check_contract(cursor, uid, ids[0])
            return b"%PDF-document", "pdf"

        def create_html(cursor, uid, ids, data, report_values, context=None):
            check_contract(cursor, uid, ids[0])
            return self._create_html_report(cursor, uid, ids, data, report_values, context)

        self.local_service.return_value.create.side_effect = create_report
        self.local_service.return_value._service.create_html.side_effect = create_html
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.assertEqual(len(rendered_contracts), 2 if card_payment else 1)
        self.assertEqual(len(rendered_mandates), 0 if card_payment else 1)
        self.assertEqual(
            self.polissa_obj.read(
                self.cursor, self.uid, self.polissa_id,
                ["titular", "pagador", "direccio_pagament", "direccio_notificacio", "bank"],
            ),
            original,
        )
        if card_payment:
            return
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(self.cursor, self.uid, result["request_id"])
        self.assertEqual(execution["result_polissa_id"], self.polissa_id)
        self.assertEqual(
            self.polissa_obj.read(self.cursor, self.uid, self.polissa_id, ["titular"])["titular"],
            original["titular"],
        )

    def test_subrogation_creates_draft_m1_and_copies_death_certificates_once(self):
        payload = self.payload()
        payload["linked_member"] = "new_member"
        payload["especial_cases"].update({"reason_death": True})
        payload["attachments"] = [
            {
                "filename": "death-certificate.pdf",
                "category": "holder_change_death",
                "datas": "JVBERi0xLjQ=",
            },
            {
                "filename": "death-certificate-2.pdf",
                "category": "holder_change_death",
                "datas": "JVBERi0xLjQy",
            },
        ]
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        request = self.request_obj.read(
            self.cursor, self.uid, result["request_id"], ["owner_change_type", "payload"]
        )
        self.assertEqual(request["owner_change_type"], "S")
        for attachment in request["payload"]["attachments"]:
            self.assertNotIn("datas", attachment)

        attachment_obj = self.openerp.pool.get("ir.attachment")
        attachment_ids = attachment_obj.search(
            self.cursor, self.uid,
            [("res_model", "=", "som.holder.change.request"),
             ("res_id", "=", result["request_id"])],
        )
        self.assertEqual(len(attachment_ids), 2)
        attachments = attachment_obj.read(
            self.cursor, self.uid, attachment_ids, ["datas_fname", "category_id"]
        )
        self.assertEqual(
            sorted(attachment["datas_fname"] for attachment in attachments),
            ["death-certificate-2.pdf", "death-certificate.pdf"],
        )
        for attachment in attachments:
            self.assertEqual(attachment["category_id"][1], "Holder change death certificate")
        self.queue_request(result["request_id"])

        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        switching = self.openerp.pool.get("giscedata.switching").browse(
            self.cursor, self.uid, execution["switching_id"]
        )
        self.assertEqual(switching.state, "draft")
        self.assertEqual(switching.get_pas().sollicitudadm, "S")
        self.assertEqual(switching.get_pas().canvi_titular, "S")
        self.assertEqual(switching.get_pas().activacio_cicle, "A")
        result_polissa = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertTrue(result_polissa.donatiu)
        self.assertEqual(self.send_mail.call_args_list[0][0][2:4], (
            "som_polissa_condicions_generals", "notification_atr_M1_01_SS"
        ))
        self._check_death_certificates_copied_once(result["request_id"], execution)

    def test_execute_uses_new_holder_language_and_address(self):
        payload = self.payload()
        payload["contract_owner"]["vat"] = "76543210S"
        payload["contract_owner"]["lang"] = self.polissa.titular.lang
        payload["iban"] = "es91 2100-0418.4502/0005 1332"
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.queue_request(result["request_id"])

        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        polissa = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertEqual(polissa.titular.lang, payload["contract_owner"]["lang"])
        self.assertEqual(polissa.titular.name, "Nova Titular, Maria")
        self.assertEqual(
            polissa.direccio_pagament.nv,
            payload["contract_owner"]["address"]["street"],
        )
        self.assertEqual(
            polissa.direccio_pagament.pnp,
            payload["contract_owner"]["address"]["number"],
        )
        self.assertEqual(
            polissa.direccio_pagament.state_id.id,
            payload["contract_owner"]["address"]["state_id"],
        )
        self.assertEqual(
            polissa.direccio_pagament.id_municipi.id,
            payload["contract_owner"]["address"]["city_id"],
        )
        self.assertEqual(polissa.direccio_pagament.country_id.code, "ES")
        self.assertEqual(
            polissa.direccio_pagament.id_poblacio.municipi_id.id,
            payload["contract_owner"]["address"]["city_id"],
        )
        self.assertEqual(polissa.bank.iban, "ES9121000418450200051332")
        self.assertEqual(
            polissa.direccio_notificacio.id, polissa.direccio_pagament.id
        )

    def test_execute_preserves_reused_holder_address(self):
        self._check_execute_preserves_reused_holder_address(False)

    def test_card_execute_preserves_reused_holder_address_country_and_contacts(self):
        self._check_execute_preserves_reused_holder_address(True)

    def _check_execute_preserves_reused_holder_address(self, card_payment):
        payload = self.payload()
        payload["linked_member"] = "without_member"
        if card_payment:
            payload["payment_type"] = "tpv"
            del payload["iban"]
            del payload["sepa_accepted"]
            payload["payment_authorization_accepted"] = True
        payload["contract_owner"]["address"].update({
            "floor": "2", "door": "B", "stair": "A", "block": "3",
        })
        partner_id = self.openerp.pool.get("res.partner").create(
            self.cursor, self.uid,
            {"name": "Nova Titular, Maria", "vat": "ES12345678Z", "lang": "ca_ES"},
        )
        address_obj = self.openerp.pool.get("res.partner.address")
        address_id = address_obj.create(
            self.cursor, self.uid,
            {"partner_id": partner_id, "nv": "Carrer Nou", "pnp": "1",
             "email": "old@example.com", "phone": "600000001", "zip": "08001",
             "pt": "1", "pu": "A", "es": "B", "bq": "2",
             "country_id": self.polissa.cups.id_municipi.state.country_id.id},
        )
        fields = [
            "email", "phone", "zip", "pt", "pu", "es", "bq",
            "country_id", "state_id", "id_municipi", "id_poblacio",
        ]
        old_address = address_obj.read(self.cursor, self.uid, address_id, fields)
        address_ids = address_obj.search(self.cursor, self.uid, [("partner_id", "=", partner_id)])
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.assertEqual(
            address_obj.read(self.cursor, self.uid, address_id, fields), old_address
        )
        if card_payment:
            self.www_obj.add_payment_card_data(
                self.cursor, self.uid, result["request_id"], payload["contract_info"]["cups"],
                {"creditcard_token": "real-token", "creditcard_masked_number": "**** 1234",
                 "creditcard_expiry_date": "12/30", "creditcard_cof_txnid": "real-cof"},
            )
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(self.cursor, self.uid, result["request_id"])
        contract = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        address = contract.direccio_pagament
        self.assertEqual(address.id, address_id)
        self.assertEqual(contract.direccio_notificacio.id, address_id)
        self.assertEqual(address.country_id.code, "ES")
        self.assertEqual(
            address_obj.read(self.cursor, self.uid, address_id, fields), old_address
        )
        self.assertEqual(
            address_obj.search(self.cursor, self.uid, [("partner_id", "=", partner_id)]),
            address_ids,
        )

    def test_execute_stores_legal_representative_for_a_new_company(self):
        payload = self.payload()
        payload["contract_owner"].update({
            "name": "Empresa Nova SA",
            "vat": "A08015497",
            "proxy_name": "Maria Representant",
            "proxy_vat": "12345678Z",
        })
        del payload["contract_owner"]["surname"]
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])

        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        holder = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        ).titular
        self.assertEqual(holder.name, payload["contract_owner"]["name"])
        self.assertIn("Maria Representant", holder.comment)
        self.assertIn("12345678Z", holder.comment)

    def test_execute_assigns_linked_member_to_result_contract(self):
        payload = self.payload()
        payload["linked_member"] = "sponsored"
        payload["linked_member_info"] = {
            "vat": "97053918J",
            "code": "202129",
        }
        linked_partner_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_polissa_soci", "res_partner_soci"
        )[1]
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])

        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        polissa = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertEqual(polissa.soci.id, linked_partner_id)

    def test_execute_assigns_ct_ss_member_and_category_without_member(self):
        payload = self.payload()
        payload["linked_member"] = "without_member"
        ct_ss_member_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_polissa_soci", "res_partner_soci_ct"
        )[1]
        category_id = self.imd_obj.get_object_reference(
            self.cursor,
            self.uid,
            "som_polissa_soci",
            "origen_ct_sense_socia_category",
        )[1]
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])

        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        polissa = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertEqual(polissa.soci.id, ct_ss_member_id)
        self.assertIn(category_id, polissa.category_id.ids)

    def test_subrogation_assigns_ct_ss_member_and_category_without_member(self):
        payload = self.payload()
        payload["linked_member"] = "without_member"
        payload["especial_cases"].update({"reason_death": True})
        payload["attachments"] = [{
            "filename": "death-certificate.pdf",
            "category": "holder_change_death",
            "datas": "JVBERi0xLjQ=",
        }]
        ct_ss_member_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_polissa_soci", "res_partner_soci_ct"
        )[1]
        category_id = self.imd_obj.get_object_reference(
            self.cursor,
            self.uid,
            "som_polissa_soci",
            "origen_ct_sense_socia_category",
        )[1]
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])

        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )

        polissa = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertEqual(polissa.soci.id, ct_ss_member_id)
        self.assertIn(category_id, polissa.category_id.ids)

    def _check_death_certificates_copied_once(self, request_id, execution):
        attachment_ids = self.openerp.pool.get("ir.attachment").search(
            self.cursor,
            self.uid,
            [
                ("res_model", "=", "giscedata.polissa"),
                ("res_id", "=", execution["result_polissa_id"]),
                ("description", "=", "Certificat defunció"),
            ],
        )
        self.assertEqual(len(attachment_ids), 2)
        attachments = self.openerp.pool.get("ir.attachment").read(
            self.cursor, self.uid, attachment_ids, ["datas_fname", "datas"]
        )
        self.assertEqual(
            sorted(attachment["datas_fname"] for attachment in attachments),
            ["death-certificate-2.pdf", "death-certificate.pdf"],
        )
        self.assertEqual(
            sorted(attachment["datas"] for attachment in attachments),
            ["JVBERi0xLjQ=", "JVBERi0xLjQy"],
        )

        request = self.request_obj.browse(
            self.cursor, self.uid, request_id
        )
        self.request_obj._apply_special_documents(
            self.cursor,
            self.uid,
            request,
            self.polissa_obj.browse(
                self.cursor, self.uid, execution["result_polissa_id"]
            ).titular.id,
            execution["result_polissa_id"],
        )
        self.assertEqual(len(self.openerp.pool.get("ir.attachment").search(
            self.cursor,
            self.uid,
            [
                ("res_model", "=", "giscedata.polissa"),
                ("res_id", "=", execution["result_polissa_id"]),
                ("description", "=", "Certificat defunció"),
            ],
        )), 2)

    def test_execute_copies_merge_certificate_to_result_contract(self):
        payload = self.payload()
        payload["especial_cases"].update({"reason_merge": True})
        payload["attachments"] = [{
            "filename": "merge-certificate.pdf",
            "category": "holder_change_merge",
            "datas": "JVBERi0xLjQ=",
        }]
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )
        attachment_ids = self.openerp.pool.get("ir.attachment").search(
            self.cursor,
            self.uid,
            [
                ("res_model", "=", "giscedata.polissa"),
                ("res_id", "=", execution["result_polissa_id"]),
                ("description", "=", "Certificat fusió"),
            ],
        )
        self.assertEqual(len(attachment_ids), 1)

    def test_execute_creates_electrodependency_document_and_nocutoff(self):
        payload = self.payload()
        payload["especial_cases"].update({"reason_electrodep": True})
        payload["attachments"] = [
            {
                "filename": "medical-certificate.pdf",
                "category": "holder_change_medical",
                "datas": "JVBERi0xLjQ=",
            },
            {
                "filename": "resident-certificate.pdf",
                "category": "holder_change_medical",
                "datas": "JVBERi0xLjQy",
            },
        ]
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(
            self.cursor, self.uid, result["request_id"]
        )
        partner_ids = self.openerp.pool.get("res.partner").search(
            self.cursor, self.uid,
            [("vat", "=", "ES" + payload["contract_owner"]["vat"])],
        )
        document_ids = self.openerp.pool.get("som.documents.sensibles").search(
            self.cursor,
            self.uid,
            [("partner_id", "=", partner_ids[0])],
        )
        self.assertEqual(len(document_ids), 1)
        attachment_ids = self.openerp.pool.get("ir.attachment").search(
            self.cursor,
            self.uid,
            [
                ("res_model", "=", "som.documents.sensibles"),
                ("res_id", "=", document_ids[0]),
                ("description", "=", "Justificant mèdic"),
            ],
        )
        self.assertEqual(len(attachment_ids), 2)
        result_polissa = self.polissa_obj.browse(
            self.cursor, self.uid, execution["result_polissa_id"]
        )
        self.assertTrue(result_polissa.nocutoff)

    def test_execute_reuses_existing_electrodependency_document(self):
        payload = self.payload()
        payload["contract_owner"]["vat"] = "87654321X"
        payload["especial_cases"].update({"reason_electrodep": True})
        payload["attachments"] = [{
            "filename": "medical-certificate.pdf",
            "category": "holder_change_medical",
            "datas": "JVBERi0xLjQ=",
        }]
        partner_obj = self.openerp.pool.get("res.partner")
        partner_ids = partner_obj.search(
            self.cursor, self.uid,
            [("vat", "=", "ES" + payload["contract_owner"]["vat"])],
        )
        partner_id = partner_ids[0] if partner_ids else partner_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "Existing holder",
                "vat": "ES" + payload["contract_owner"]["vat"],
            },
        )
        category_id = self.imd_obj.get_object_reference(
            self.cursor,
            self.uid,
            "som_documents_sensibles",
            "documents_sensibles_category_electrodependent",
        )[1]
        document_obj = self.openerp.pool.get("som.documents.sensibles")
        document_ids = document_obj.search(
            self.cursor,
            self.uid,
            [("partner_id", "=", partner_id), ("categoria", "=", category_id)],
        )
        document_id = document_ids[0] if document_ids else document_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "Existing sensitive document",
                "data_recepcio": "2020-01-01",
                "darrera_data_valida": "2020-01-01",
                "partner_id": partner_id,
                "categoria": category_id,
            },
        )
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])

        self.request_obj.execute(self.cursor, self.uid, result["request_id"])

        document_ids = document_obj.search(
            self.cursor, self.uid, [("partner_id", "=", partner_id)]
        )
        self.assertEqual(document_ids, [document_id])
        self.assertEqual(
            document_obj.read(self.cursor, self.uid, document_id, ["categoria"])["categoria"][0],
            category_id,
        )

    def test_execute_ignores_sensitive_documents_of_other_categories(self):
        payload = self.payload()
        payload["contract_owner"]["vat"] = "24681357B"
        payload["especial_cases"].update({"reason_electrodep": True})
        payload["attachments"] = [{
            "filename": "medical-certificate.pdf",
            "category": "holder_change_medical",
            "datas": "JVBERi0xLjQ=",
        }]
        partner_obj = self.openerp.pool.get("res.partner")
        partner_ids = partner_obj.search(
            self.cursor, self.uid,
            [("vat", "=", "ES" + payload["contract_owner"]["vat"])],
        )
        partner_id = partner_ids[0] if partner_ids else partner_obj.create(
            self.cursor,
            self.uid,
            {
                "name": "Holder with other document",
                "vat": "ES" + payload["contract_owner"]["vat"],
            },
        )
        document_obj = self.openerp.pool.get("som.documents.sensibles")
        other_category_id = self.imd_obj.get_object_reference(
            self.cursor,
            self.uid,
            "som_documents_sensibles",
            "documents_sensibles_category_other",
        )[1]
        other_document_ids = document_obj.search(
            self.cursor,
            self.uid,
            [("partner_id", "=", partner_id), ("categoria", "=", other_category_id)],
        )
        if not other_document_ids:
            document_obj.create(
                self.cursor,
                self.uid,
                {
                    "name": "Other sensitive document",
                    "data_recepcio": "2020-01-01",
                    "darrera_data_valida": "2020-01-01",
                    "partner_id": partner_id,
                    "categoria": other_category_id,
                },
            )

        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.queue_request(result["request_id"])
        self.request_obj.execute(self.cursor, self.uid, result["request_id"])

        electro_category_id = self.imd_obj.get_object_reference(
            self.cursor,
            self.uid,
            "som_documents_sensibles",
            "documents_sensibles_category_electrodependent",
        )[1]
        electro_document_ids = document_obj.search(
            self.cursor,
            self.uid,
            [("partner_id", "=", partner_id), ("categoria", "=", electro_category_id)],
        )
        self.assertEqual(len(electro_document_ids), 1)

    def already_member_payload(self, card_payment=False, subrogation=False, legal_person=False):
        partner_obj = self.openerp.pool.get("res.partner")
        member_obj = self.openerp.pool.get("somenergia.soci")
        partner_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_polissa_soci", "res_partner_soci"
        )[1]
        partner_obj.write(self.cursor, self.uid, partner_id, {"lang": "ca_ES", "active": True})
        if legal_person:
            partner_obj.write(self.cursor, self.uid, partner_id, {
                "vat": "ESA08015497", "name": "Empresa Socia SA",
                "comment": "Persona representant: Maria Representant; NIF: 12345678Z",
            })
        member_ids = member_obj.search(self.cursor, self.uid, [("partner_id", "=", partner_id)])
        member_obj.write(self.cursor, self.uid, member_ids, {"baixa": False})
        address_id = partner_obj.address_get(
            self.cursor, self.uid, partner_id, adr_pref=["default"]
        )["default"]
        self.openerp.pool.get("res.partner.address").write(
            self.cursor, self.uid, address_id,
            {"nv": "Carrer de la Socia", "pnp": "42", "zip": "17001",
             "id_municipi": self.polissa.cups.id_municipi.id,
             "state_id": self.polissa.cups.id_municipi.state.id,
             "country_id": self.polissa.cups.id_municipi.state.country_id.id,
             "email": "socia@example.com", "phone": "972123456"},
            context={"is_dry_run": True},
        )
        member = member_obj.browse(self.cursor, self.uid, member_ids[0])
        payload = self.payload()
        del payload["contract_owner"]
        payload["linked_member"] = "already_member"
        payload["linked_member_info"] = {"vat": member.vat, "code": member.www_soci}
        if card_payment:
            del payload["iban"]
            del payload["sepa_accepted"]
            payload.update(payment_type="tpv", payment_authorization_accepted=True)
        if subrogation:
            payload["especial_cases"]["reason_death"] = True
            payload["attachments"] = [{
                "filename": "death-certificate.pdf", "category": "holder_change_death",
                "datas": "JVBERi0xLjQ=",
            }]
        return payload, partner_id, address_id

    def test_already_member_bank_reuses_partner_and_address_without_membership_fee(self):
        self._check_already_member_execution(False, False)

    def test_already_member_card_reuses_partner_and_address_without_membership_fee(self):
        self._check_already_member_execution(True, False)

    def test_already_member_bank_subrogation_uses_existing_holder(self):
        self._check_already_member_execution(False, True)

    def test_already_member_card_subrogation_uses_existing_holder(self):
        self._check_already_member_execution(True, True)

    def test_already_member_legal_person_bank_reuses_existing_holder(self):
        self._check_already_member_execution(False, False, legal_person=True)

    def test_already_member_legal_person_card_reuses_existing_holder(self):
        self._check_already_member_execution(True, False, legal_person=True)

    def _check_already_member_execution(self, card_payment, subrogation, legal_person=False):
        payload, partner_id, address_id = self.already_member_payload(
            card_payment, subrogation, legal_person
        )
        original_payload = deepcopy(payload)
        old_payment = self.polissa_obj.read(
            self.cursor, self.uid, self.polissa_id,
            ["pagador", "creditcard", "bank", "payment_mode_id", "tipo_pago"],
        )
        partner_obj = self.openerp.pool.get("res.partner")
        address_obj = self.openerp.pool.get("res.partner.address")
        partner_count = partner_obj.search_count(self.cursor, self.uid, [])
        original_addresses = address_obj.read(
            self.cursor, self.uid,
            address_obj.search(self.cursor, self.uid, [("partner_id", "=", partner_id)]),
        )
        rendered_holders = []

        def check_holder(cursor, uid, ids, *args, **kwargs):
            contract = self.polissa_obj.browse(cursor, uid, ids[0])
            rendered_holders.append(contract.titular.id)
            self.assertEqual(contract.titular.id, partner_id)
            self.assertEqual(contract.soci.id, partner_id)
            self.assertEqual(contract.direccio_notificacio.id, address_id)
            if card_payment:
                return self._create_html_report(cursor, uid, ids, *args, **kwargs)
            return b"%PDF-document", "pdf"

        if card_payment:
            self.local_service.return_value._service.create_html.side_effect = check_holder
        else:
            def create_report(cursor, uid, ids, *args, **kwargs):
                if self.local_service.call_args[0][0] != "report.report_mandato":
                    return check_holder(cursor, uid, ids, *args, **kwargs)
                return b"%PDF-mandate", "pdf"
            self.local_service.return_value.create.side_effect = create_report

        with mock.patch.object(partner_obj, "become_member") as become_member:
            with mock.patch.object(partner_obj, "create_member_fee_payment") as create_fee:
                result = self.www_obj.create_request(self.cursor, self.uid, payload)
                self.assertTrue(result["success"], result)
                self.assertEqual(payload, original_payload)
                self.assertTrue(rendered_holders)
                self.assertEqual(
                    result["state"], "awaiting_payment" if card_payment else "awaiting_signature"
                )
                request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
                self.assertNotIn("contract_owner", request.payload)
                signature = self.www_obj._signature_process_values(self.cursor, self.uid, request)
                self.assertEqual(signature["lang"], "ca_ES")
                self.assertEqual(signature["recipients"][0][2], {
                    "name": partner_obj.browse(self.cursor, self.uid, partner_id).name,
                    "email": "socia@example.com",
                })
                if card_payment:
                    self.www_obj.add_payment_card_data(
                        self.cursor, self.uid, result["request_id"],
                        payload["contract_info"]["cups"],
                        {"creditcard_token": "member-card-token",
                         "creditcard_masked_number": "**** 1234",
                         "creditcard_expiry_date": "12/30", "creditcard_cof_txnid": "member-cof"},
                    )
                self.queue_request(result["request_id"])
                execution = self.request_obj.execute(self.cursor, self.uid, result["request_id"])
                become_member.assert_not_called()
                create_fee.assert_not_called()
        contract = self.polissa_obj.browse(self.cursor, self.uid, execution["result_polissa_id"])
        self.assertEqual(contract.soci.id, partner_id)
        if subrogation:
            self.assertEqual(self.polissa_obj.read(
                self.cursor, self.uid, self.polissa_id, list(old_payment.keys())
            ), old_payment)
            if card_payment:
                request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
                self.assertFalse(request.switching_id.get_pas().bank)
        if not subrogation:
            self.assertEqual(contract.titular.id, partner_id)
            self.assertEqual(contract.direccio_notificacio.id, address_id)
            if card_payment:
                self.assertEqual(contract.creditcard.token, "member-card-token")
                self.assertEqual(contract.creditcard.partner_id.id, partner_id)
            else:
                self.assertEqual(contract.bank.iban, payload["iban"])
                self.assertEqual(contract.bank.partner_id.id, partner_id)
        self.assertEqual(partner_obj.search_count(self.cursor, self.uid, []), partner_count)
        self.assertEqual(address_obj.read(
            self.cursor, self.uid,
            address_obj.search(self.cursor, self.uid, [("partner_id", "=", partner_id)]),
        ), original_addresses)
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        self.assertFalse(request.new_member_partner_id)
        self.assertFalse(request.member_notification_sent)
        self.assertEqual(request.state, "completed")
        if legal_person:
            partner = partner_obj.browse(self.cursor, self.uid, partner_id)
            self.assertEqual(partner.name, "Empresa Socia SA")
            self.assertIn("Maria Representant", partner.comment)
        return request.id, partner_id, address_id

    def test_already_member_card_subrogation_applies_card_at_atr_activation(self):
        request_id, partner_id, address_id = self._check_already_member_execution(True, True)
        # Report mocks replace netsvc.LocalService globally. ATR activation
        # needs the actual workflow service, not the report mock.
        with mock.patch(self._local_service, self.original_local_service):
            self._activate_card_subrogation(request_id, partner_id, address_id)

    def _activate_card_subrogation(self, request_id, partner_id, address_id):
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.polissa_obj.send_signal(
            self.cursor, self.uid, [self.polissa_id], ["validar", "contracte"]
        )
        config_obj = self.openerp.pool.get("res.config")
        config_obj.set(self.cursor, self.uid, "sw_m1_owner_change_subrogacio_new_contract", "0")
        config_obj.set(self.cursor, self.uid, "sw_m1_S_with_service_order", "0")
        step_obj = self.openerp.pool.get("giscedata.switching.m1.02")
        step_id = step_obj.dummy_create(
            self.cursor, self.uid, request.switching_id.id, {"whereiam": "distri"}
        )
        switching_obj = self.openerp.pool.get("giscedata.switching")
        self.original_local_service("workflow").trg_create(
            self.uid, "giscedata.switching", request.switching_id.id, self.cursor
        )
        switching_obj.create_step(
            self.cursor, self.uid, request.switching_id.id, "02", step_id
        )
        step_obj.write(self.cursor, self.uid, step_id, {"data_activacio": date.today().isoformat()})
        mandate_obj = self.openerp.pool.get("payment.mandate")
        mandate_domain = [("reference", "=", "giscedata.polissa,{}".format(self.polissa_id))]
        mandates = mandate_obj.search(self.cursor, self.uid, mandate_domain)
        helpers = self.openerp.pool.get("giscedata.switching.helpers")
        result = helpers.activar_polissa_from_m1_canvi_titular(
            self.cursor, self.uid, request.switching_id.id, context={"is_dry_run": True}
        )
        self.assertEqual(result[0], "OK", result)
        contract = self.polissa_obj.browse(self.cursor, self.uid, self.polissa_id)
        self.assertEqual(contract.pagador.id, partner_id)
        self.assertEqual(contract.direccio_pagament.id, address_id)
        self.assertEqual(contract.creditcard.token, "member-card-token")
        self.assertEqual(contract.tipo_pago.code, "COBRAMENT_RECURRENT_TARGETA")
        self.assertFalse(contract.bank)
        self.assertEqual(contract.modcontractual_activa.creditcard.id, contract.creditcard.id)
        self.assertEqual(contract.modcontractual_activa.tipo_pago.id, contract.tipo_pago.id)
        self.assertEqual(mandate_obj.search(self.cursor, self.uid, mandate_domain), mandates)
        self.request_obj._apply_subrogation_card_payment(
            self.cursor, self.uid, request.switching_id.id
        )
        self.assertEqual(self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        ).creditcard.id, contract.creditcard.id)

    def test_card_subrogation_does_not_apply_card_to_old_payer(self):
        request_id, _partner_id, _address_id = self._check_already_member_execution(True, True)
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        with self.assertRaises(osv.except_osv):
            self.request_obj._apply_subrogation_card_payment(
                self.cursor, self.uid, request.switching_id.id
            )

    def test_card_subrogation_hook_does_not_run_after_failed_activation(self):
        helpers = self.openerp.pool.get("giscedata.switching.helpers")
        parent_method = (
            "giscedata_switching.giscedata_switching_helpers."
            "GiscedataSwitchingHelpers.activar_polissa_from_m1_canvi_titular"
        )
        with mock.patch(parent_method, return_value=("ERROR", "Activation failed")):
            with mock.patch.object(
                self.request_obj, "_apply_subrogation_card_payment"
            ) as apply_card:
                result = helpers.activar_polissa_from_m1_canvi_titular(
                    self.cursor, self.uid, 0
                )
        self.assertEqual(result, ("ERROR", "Activation failed"))
        apply_card.assert_not_called()

    def test_already_member_rejects_wrong_member_code(self):
        payload, _partner_id, _address_id = self.already_member_payload()
        payload["linked_member_info"]["code"] = "invalid-code"
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "INVALID_MEMBER")
        self.simulate_holder_change.assert_not_called()

    def test_already_member_rejects_wrong_member_vat(self):
        payload, _partner_id, _address_id = self.already_member_payload()
        payload["linked_member_info"]["vat"] = "12345678Z"
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "INVALID_MEMBER")

    def test_already_member_rejects_inactive_partner(self):
        payload, partner_id, _address_id = self.already_member_payload()
        self.openerp.pool.get("res.partner").write(
            self.cursor, self.uid, partner_id, {"active": False}
        )
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "CUSTOMER_INACTIVE")

    def test_already_member_rejects_cancelled_membership(self):
        payload, partner_id, _address_id = self.already_member_payload()
        member_obj = self.openerp.pool.get("somenergia.soci")
        member_ids = member_obj.search(self.cursor, self.uid, [("partner_id", "=", partner_id)])
        member_obj.write(self.cursor, self.uid, member_ids, {"baixa": True})
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "INVALID_MEMBER")

    def test_already_member_rejects_same_holder(self):
        payload, partner_id, _address_id = self.already_member_payload()
        self.polissa_obj.write(self.cursor, self.uid, self.polissa_id, {"titular": partner_id})
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "SAME_OWNER")

    def test_already_member_requires_default_address(self):
        payload, _partner_id, _address_id = self.already_member_payload()
        with mock.patch.object(
            self.openerp.pool.get("res.partner"), "address_get", return_value={}
        ):
            result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "INCOMPLETE_MEMBER_DATA")

    def test_already_member_requires_existing_contact_data(self):
        payload, _partner_id, address_id = self.already_member_payload()
        self.openerp.pool.get("res.partner.address").write(
            self.cursor, self.uid, address_id, {"email": False},
            context={"is_dry_run": True},
        )
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "INCOMPLETE_MEMBER_DATA")

    def test_already_member_accepts_mobile_without_landline(self):
        payload, _partner_id, address_id = self.already_member_payload()
        self.openerp.pool.get("res.partner.address").write(
            self.cursor, self.uid, address_id, {"phone": False, "mobile": "600123456"}
        )
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        self.assertEqual(request.payload["resolved_holder"]["contract_owner"]["phone"], "600123456")

    def test_already_member_rejects_incomplete_address(self):
        payload, _partner_id, address_id = self.already_member_payload()
        self.openerp.pool.get("res.partner.address").write(
            self.cursor, self.uid, address_id, {"zip": False}
        )
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertEqual(result["code"], "INCOMPLETE_MEMBER_DATA")

    def test_already_member_normalizes_vat(self):
        payload, _partner_id, _address_id = self.already_member_payload()
        payload["linked_member_info"]["vat"] = " es 97053918j "
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)

    def test_already_member_rejects_changed_data_before_execution(self):
        payload, _partner_id, address_id = self.already_member_payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.openerp.pool.get("res.partner.address").write(
            self.cursor, self.uid, address_id, {"email": "changed@example.com"},
            context={"is_dry_run": True},
        )
        self.queue_request(result["request_id"])
        with self.assertRaises(osv.except_osv) as raised:
            self.request_obj.execute(self.cursor, self.uid, result["request_id"])
        self.assertIn("changed", raised.exception.value)

    def test_already_member_rechecks_membership_before_execution(self):
        payload, partner_id, _address_id = self.already_member_payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        member_obj = self.openerp.pool.get("somenergia.soci")
        member_ids = member_obj.search(self.cursor, self.uid, [("partner_id", "=", partner_id)])
        member_obj.write(self.cursor, self.uid, member_ids, {"baixa": True})
        self.queue_request(result["request_id"])
        with self.assertRaises(osv.except_osv):
            self.request_obj.execute(self.cursor, self.uid, result["request_id"])

    def test_already_member_signing_uses_member_language(self):
        payload, _partner_id, _address_id = self.already_member_payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        signature_url = "https://app.signaturit.com/document/signature"
        with mock.patch.object(process_obj, "start", return_value=True):
            with mock.patch.object(self.www_obj, "_wait_for_signature_url",
                                   return_value=signature_url):
                response = self.www_obj.sign_request(
                    self.cursor, self.uid, result["request_id"], payload["contract_info"]["cups"]
                )
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        self.assertEqual(request.signature_process_id.lang, "ca_ES")
        self.assertEqual(response["url"], signature_url)

    def test_subrogation_persists_the_signed_new_debtor_mandate(self):
        self._check_persisted_mandate(subrogation=True)

    def test_member_subrogation_persists_the_signed_new_debtor_mandate(self):
        self._check_persisted_mandate(subrogation=True, already_member=True)

    def test_transfer_persists_the_signed_new_debtor_mandate(self):
        self._check_persisted_mandate(subrogation=False)

    def test_card_to_bank_subrogation_uses_requested_creditor_configuration(self):
        self._set_old_contract_card()
        old_mode = self.polissa_obj.browse(
            self.cursor, self.uid, self.polissa_id
        ).payment_mode_id
        self.openerp.pool.get("payment.mode").write(
            self.cursor, self.uid, old_mode.id, {"mandate_scheme": "b2b"}
        )
        self._check_persisted_mandate(subrogation=True, already_member=True)

    def _check_persisted_mandate(self, subrogation, already_member=False):
        if already_member:
            payload, partner_id, _address_id = self.already_member_payload(subrogation=subrogation)
            partner = self.openerp.pool.get("res.partner").browse(
                self.cursor, self.uid, partner_id
            )
            expected_name, expected_vat = partner.name, partner.vat
        else:
            payload = self.payload()
            expected_name, expected_vat = "Nova Titular, Maria", "ES12345678Z"
            if subrogation:
                payload["especial_cases"]["reason_death"] = True
                payload["attachments"] = [{
                    "filename": "death-certificate.pdf", "category": "holder_change_death",
                    "datas": "JVBERi0xLjQ=",
                }]
        mandate_obj = self.openerp.pool.get("payment.mandate")
        fields = [
            "name", "debtor_name", "debtor_vat", "debtor_address", "debtor_state",
            "debtor_country", "debtor_iban", "creditor_id", "creditor_code", "mandate_scheme",
        ]
        prepared = []

        def capture_mandate(cursor, uid, ids, data, context=None):
            if self.local_service.call_args[0][0] == "report.report_mandato":
                values = mandate_obj.read(cursor, uid, ids[0], fields)
                values.pop("id")
                prepared.append(values)
            return b"%PDF-document", "pdf"

        self.local_service.return_value.create.side_effect = capture_mandate
        old_contract = self.polissa_obj.read(
            self.cursor, self.uid, self.polissa_id,
            ["titular", "pagador", "direccio_pagament", "direccio_notificacio", "bank"],
        )
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        self.assertTrue(result["success"], result)
        self.assertEqual(len(prepared), 1)
        self.queue_request(result["request_id"])
        execution = self.request_obj.execute(self.cursor, self.uid, result["request_id"])
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        mandate_ids = mandate_obj.search(
            self.cursor, self.uid, [("name", "=", request.mandate_number)]
        )
        self.assertEqual(len(mandate_ids), 1)
        stored = mandate_obj.read(self.cursor, self.uid, mandate_ids[0], fields + ["reference"])
        stored.pop("id")
        reference = stored.pop("reference")
        self.assertEqual(stored["debtor_name"], expected_name)
        self.assertEqual(stored["debtor_vat"], expected_vat)
        self.assertEqual(stored["debtor_iban"], payload["iban"])
        self.assertEqual(stored, prepared[0])
        self.assertEqual(reference, "giscedata.polissa,{}".format(execution["result_polissa_id"]))
        payment_mode_id = self.polissa_obj._get_enginyers_payment_values(
            self.cursor, self.uid
        )["payment_mode_id"]
        mode = self.openerp.pool.get("payment.mode").browse(
            self.cursor, self.uid, payment_mode_id
        )
        self.assertEqual(stored["mandate_scheme"], mode.mandate_scheme or "core")
        if mode.sepa_creditor_code:
            self.assertEqual(stored["creditor_code"], mode.sepa_creditor_code)
        if subrogation:
            self.assertEqual(self.polissa_obj.read(
                self.cursor, self.uid, self.polissa_id, list(old_contract.keys())
            ), old_contract)

    def test_holder_fields_are_initialized_from_payload_and_edits_preserve_original(self):
        payload = self.payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        request_id = result["request_id"]
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertEqual(request.titular_nom, payload["contract_owner"]["name"])
        self.assertEqual(request.titular_email, payload["contract_owner"]["email"])
        self.assertEqual(request.titular_id_municipi.id,
                         payload["contract_owner"]["address"]["city_id"])
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_email": "corrected@example.com", "titular_phone": "612345678",
        })
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertTrue(request.documents_pending)
        self.assertFalse(request.contract_pdf)
        self.assertFalse(request.mandate_pdf)
        self.assertFalse(request.report_snapshot)
        self.assertEqual(request.payload["contract_owner"], payload["contract_owner"])
        self.assertEqual(request.holder_edited_by.id, self.uid)
        audit_ids = self.openerp.pool.get("ir.attachment").search(
            self.cursor, self.uid,
            [("res_model", "=", "som.holder.change.request"), ("res_id", "=", request_id),
             ("description", "=", "Holder data correction")],
        )
        self.assertEqual(len(audit_ids), 1)

    def test_unchanged_holder_fields_do_not_invalidate_documents(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        self.request_obj.write(self.cursor, self.uid, [result["request_id"]], {
            "titular_email": self.payload()["contract_owner"]["email"],
        })
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        self.assertFalse(request.documents_pending)
        self.assertTrue(request.contract_pdf)

    def test_dirty_holder_cannot_sign_queue_or_execute_before_regenerating(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = result["request_id"]
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_email": "corrected@example.com",
        })
        with self.assertRaises(osv.except_osv):
            self.www_obj.sign_request(
                self.cursor, self.uid, request_id, self.polissa.cups.name
            )
        with self.assertRaises(osv.except_osv):
            self.request_obj.write(self.cursor, self.uid, [request_id], {"state": "queued"})
        with self.assertRaises(osv.except_osv):
            self.request_obj.send_sign_email(self.cursor, self.uid, [request_id])

    def test_regeneration_uses_corrected_data_in_reports_signature_and_execution(self):
        payload = self.payload()
        payload["contract_owner"]["vat"] = "76543210S"
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        request_id = result["request_id"]
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_nom": "Corregida", "titular_email": "corrected@example.com",
        })

        def check_report(cursor, uid, ids, data, context=None):
            if self.local_service.call_args[0][0] != "report.report_mandato":
                contract = self.polissa_obj.browse(cursor, uid, ids[0])
                self.assertEqual(contract.titular.name, "Nova Titular, Corregida")
                self.assertEqual(contract.direccio_notificacio.email, "corrected@example.com")
            return b"%PDF-corrected", "pdf"

        self.local_service.return_value.create.side_effect = check_report
        self.request_obj.regenerate_documents(self.cursor, self.uid, [request_id])
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending, request.error_message)
        self.assertEqual(request.state, "awaiting_signature")
        self.assertTrue(request.contract_pdf)
        signature = self.www_obj._signature_process_values(self.cursor, self.uid, request)
        self.assertEqual(signature["recipients"][0][2]["email"], "corrected@example.com")
        self.queue_request(request_id)
        execution = self.request_obj.execute(self.cursor, self.uid, request_id)
        contract = self.polissa_obj.browse(self.cursor, self.uid, execution["result_polissa_id"])
        self.assertEqual(contract.titular.name, "Nova Titular, Corregida")
        self.assertEqual(contract.direccio_notificacio.email, "corrected@example.com")

    def test_creates_request_without_address_number(self):
        payload = self.payload()
        payload["contract_owner"]["address"]["street"] = "Carrer Nou, 1"
        del payload["contract_owner"]["address"]["number"]

        result = self.www_obj.create_request(self.cursor, self.uid, payload)

        self.assertTrue(result["success"], result)
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        self.assertEqual(request.state, "awaiting_signature")
        self.assertFalse(request.titular_pnp)
        self.assertTrue(request.contract_pdf)

    def test_regenerates_and_executes_with_number_in_street(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = result["request_id"]
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_nv": "Carrer Nou, 1", "titular_pnp": False,
        })

        self.request_obj.regenerate_documents(self.cursor, self.uid, [request_id])

        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending, request.error_message)
        self.assertTrue(request.contract_pdf)
        self.assertTrue(request.mandate_pdf)
        self.queue_request(request_id)
        execution = self.request_obj.execute(self.cursor, self.uid, request_id)
        contract = self.polissa_obj.browse(self.cursor, self.uid, execution["result_polissa_id"])
        self.assertEqual(contract.direccio_notificacio.nv, "Carrer Nou, 1")
        self.assertFalse(contract.direccio_notificacio.pnp)

    def test_combined_action_regenerates_corrected_documents_and_sends_one_email(self):
        response = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = response["request_id"]
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_email": "corrected@example.com",
        })
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        mailbox_obj = self.openerp.pool.get("poweremail.mailbox")

        def start_provider(cursor, uid, ids, context=None):
            process_obj.write(cursor, uid, ids, {
                "status": "wait", "signature_id": "provider-combined",
                "signature_url": "https://app.signaturit.com/document/combined",
            })
            return True

        with mock.patch.object(process_obj, "start", side_effect=start_provider) as start:
            with mock.patch.object(process_obj, "send_poweremail") as generate_email:
                with mock.patch.object(mailbox_obj, "search", return_value=[9]):
                    with mock.patch.object(mailbox_obj, "send_this_mail") as send:
                        self.assertTrue(self.request_obj.regenerate_and_send_signature(
                            self.cursor, self.uid, [request_id]
                        ))
                        with self.assertRaises(osv.except_osv):
                            self.request_obj.regenerate_and_send_signature(
                                self.cursor, self.uid, [request_id]
                            )
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending)
        self.assertTrue(request.contract_pdf)
        self.assertTrue(request.mandate_pdf)
        self.assertEqual(request.state, "awaiting_signature")
        self.assertFalse(request.result_polissa_id)
        self.assertFalse(request.switching_id)
        self.assertEqual(request.signature_process_id.recipients[0].email, "corrected@example.com")
        self.assertEqual(self.simulate_holder_change.call_count, 2)
        start.assert_called_once()
        generate_email.assert_called_once()
        send.assert_called_once_with(self.cursor, self.uid, [9], context=None)

    def test_combined_action_preserves_regeneration_error_without_starting_signature(self):
        response = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = response["request_id"]
        with mock.patch.object(
            self.request_obj, "_simulate_holder_change", side_effect=ValueError("broken report")
        ):
            with mock.patch.object(self.request_obj, "prepare_signature") as prepare:
                with mock.patch.object(self.request_obj, "send_sign_email") as send:
                    self.request_obj.regenerate_and_send_signature(
                        self.cursor, self.uid, [request_id]
                    )
        prepare.assert_not_called()
        send.assert_not_called()
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertEqual(request.state, "validation_error")
        self.assertTrue(request.documents_pending)
        self.assertFalse(request.signature_process_id)
        self.assertIn("broken report", request.error_message)

    def test_combined_action_preserves_documents_on_provider_failure_without_email(self):
        response = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = response["request_id"]
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        with mock.patch.object(
            process_obj, "start", side_effect=ValueError("provider unavailable")
        ):
            with mock.patch.object(self.request_obj, "send_sign_email") as send:
                with self.assertRaises(ValueError):
                    self.request_obj.regenerate_and_send_signature(
                        self.cursor, self.uid, [request_id]
                    )
        send.assert_not_called()
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending)
        self.assertTrue(request.contract_pdf)
        self.assertTrue(request.signature_process_id)
        self.assertFalse(request.signature_process_id.signature_id)

    def test_regeneration_recovers_abandoned_preparation_without_unlocking_holder_edits(self):
        response = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = response["request_id"]
        # Reproduce the durable marker left after an interrupted preparation.
        self.cursor.execute(
            "UPDATE som_holder_change_request SET state = 'preparing', "
            "documents_pending = TRUE, contract_pdf = NULL, mandate_pdf = NULL "
            "WHERE id = %s", (request_id,),
        )
        with self.assertRaises(osv.except_osv):
            self.request_obj.write(self.cursor, self.uid, [request_id], {
                "titular_email": "must-not-change@example.com",
            })
        self.assertTrue(self.request_obj.regenerate_documents(
            self.cursor, self.uid, [request_id]
        ))
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertEqual(request.state, "awaiting_signature")
        self.assertFalse(request.documents_pending)
        self.assertTrue(request.contract_pdf)
        self.assertTrue(request.mandate_pdf)
        self.assertFalse(request.signature_process_id)
        self.assertFalse(request.result_polissa_id)
        self.assertFalse(request.switching_id)
        self.assertEqual(self.simulate_holder_change.call_count, 2)

    def test_failed_regeneration_keeps_request_dirty_and_can_be_retried(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = result["request_id"]
        with mock.patch.object(
            self.request_obj, "_simulate_holder_change", side_effect=ValueError("broken report")
        ):
            self.request_obj.regenerate_documents(self.cursor, self.uid, [request_id])
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertEqual(request.state, "validation_error")
        self.assertTrue(request.documents_pending)
        self.assertFalse(request.contract_pdf)
        self.assertIn("broken report", request.error_message)
        self.request_obj.regenerate_documents(self.cursor, self.uid, [request_id])
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending, request.error_message)

    def test_card_regeneration_rebuilds_snapshot_without_replacing_payment_data(self):
        payload = self.payload()
        payload.update(payment_type="tpv", payment_authorization_accepted=True)
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        request_id = result["request_id"]
        card = {
            "creditcard_token": "paid-token", "creditcard_masked_number": "**** 1234",
            "creditcard_expiry_date": "12/30", "creditcard_cof_txnid": "paid-cof",
        }
        self.www_obj.add_payment_card_data(
            self.cursor, self.uid, request_id, self.polissa.cups.name, card
        )
        old = self.request_obj.browse(self.cursor, self.uid, request_id).report_snapshot
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_email": "corrected@example.com",
        })
        self.request_obj.regenerate_documents(self.cursor, self.uid, [request_id])
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending, request.error_message)
        self.assertEqual(request.state, "awaiting_signature")
        self.assertNotEqual(request.report_snapshot["card_placeholder"], old["card_placeholder"])
        for field, value in card.items():
            self.assertEqual(getattr(request, field), value)
        self.assertEqual(self.simulate_holder_change.call_count, 2)

    def test_correction_creates_new_address_without_mutating_existing_member(self):
        payload, partner_id, address_id = self.already_member_payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        request_id = result["request_id"]
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_email": "corrected@example.com",
        })
        self.request_obj.regenerate_documents(self.cursor, self.uid, [request_id])
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending, request.error_message)
        self.queue_request(request_id)
        execution = self.request_obj.execute(self.cursor, self.uid, request_id)
        contract = self.polissa_obj.browse(self.cursor, self.uid, execution["result_polissa_id"])
        self.assertEqual(contract.titular.id, partner_id)
        self.assertNotEqual(contract.direccio_notificacio.id, address_id)
        self.assertEqual(contract.direccio_notificacio.email, "corrected@example.com")
        self.assertEqual(self.openerp.pool.get("res.partner.address").browse(
            self.cursor, self.uid, address_id
        ).email, "socia@example.com")

    def test_existing_holder_identity_cannot_silently_overwrite_shared_partner(self):
        payload, partner_id, address_id = self.already_member_payload()
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        with self.assertRaises(osv.except_osv):
            self.request_obj.write(self.cursor, self.uid, [result["request_id"]], {
                "titular_nom": "Una altra persona",
            })

    def test_preparing_queued_and_completed_requests_cannot_be_edited(self):
        for state in ("preparing", "queued", "completed"):
            request_id = self.request_obj.create(self.cursor, self.uid, {
                "polissa_id": self.polissa_id, "cups": self.polissa.cups.name,
                "owner_change_type": "T", "payload": self.payload(), "state": state,
            })
            with self.assertRaises(osv.except_osv):
                self.request_obj.write(self.cursor, self.uid, [request_id], {
                    "titular_email": "corrected@example.com",
                })

    def test_signature_must_be_canceled_before_correcting_data(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        request_id = result["request_id"]
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        process_id = process_obj.create(self.cursor, self.uid, {
            "subject": "Correction test", "provider": "signaturit", "status": "doing",
            "signature_id": "remote-test", "signature_url": "https://example.com/old",
        })
        self.request_obj.write(
            self.cursor, self.uid, [request_id], {"signature_process_id": process_id}
        )
        with self.assertRaises(osv.except_osv):
            self.request_obj.write(self.cursor, self.uid, [request_id], {
                "titular_email": "corrected@example.com",
            })

        def cancel(cursor, uid, ids, context=None):
            process_obj.write(cursor, uid, ids, {"status": "canceled"}, context=context)

        with mock.patch.object(process_obj, "update"):
            with mock.patch.object(process_obj, "cancel", side_effect=cancel) as cancellation:
                self.request_obj.cancel_signature_for_correction(
                    self.cursor, self.uid, [request_id]
                )
                cancellation.assert_called_once()
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.signature_process_id)
        self.assertTrue(request.documents_pending)
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_email": "corrected@example.com",
        })

    def test_completed_signature_cannot_be_reopened(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        process_id = process_obj.create(self.cursor, self.uid, {
            "subject": "Signed correction test", "provider": "signaturit", "status": "completed",
        })
        self.request_obj.write(self.cursor, self.uid, [result["request_id"]], {
            "signature_process_id": process_id,
        })
        with mock.patch.object(process_obj, "cancel") as cancellation:
            with self.assertRaises(osv.except_osv):
                self.request_obj.cancel_signature_for_correction(
                    self.cursor, self.uid, [result["request_id"]]
                )
            cancellation.assert_not_called()

    def test_unsuccessful_remote_cancellation_does_not_unlock_request(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        process_obj = self.openerp.pool.get("giscedata.signatura.process")
        process_id = process_obj.create(self.cursor, self.uid, {
            "subject": "Cancellation failed", "provider": "signaturit", "status": "doing",
            "signature_id": "remote-pending",
        })
        self.request_obj.write(self.cursor, self.uid, [result["request_id"]], {
            "signature_process_id": process_id,
        })
        with mock.patch.object(process_obj, "update"):
            with mock.patch.object(process_obj, "cancel"):
                with self.assertRaises(osv.except_osv):
                    self.request_obj.cancel_signature_for_correction(
                        self.cursor, self.uid, [result["request_id"]]
                    )
        request = self.request_obj.browse(self.cursor, self.uid, result["request_id"])
        self.assertEqual(request.signature_process_id.id, process_id)
        self.assertFalse(request.documents_pending)

    def test_regeneration_rejects_incomplete_holder_data(self):
        result = self.www_obj.create_request(self.cursor, self.uid, self.payload())
        self.request_obj.write(self.cursor, self.uid, [result["request_id"]], {
            "titular_email": False,
        })
        with self.assertRaises(osv.except_osv):
            self.request_obj.regenerate_documents(
                self.cursor, self.uid, [result["request_id"]]
            )
        self.simulate_holder_change.assert_called_once()

    def test_regeneration_before_card_data_still_waits_for_payment(self):
        payload = self.payload()
        payload.update(payment_type="tpv", payment_authorization_accepted=True)
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        request_id = result["request_id"]
        self.request_obj.write(self.cursor, self.uid, [request_id], {
            "titular_email": "corrected@example.com",
        })
        self.request_obj.regenerate_documents(self.cursor, self.uid, [request_id])
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        self.assertFalse(request.documents_pending, request.error_message)
        self.assertEqual(request.state, "awaiting_payment")
        self.assertTrue(request.report_snapshot)
        self.assertFalse(request.contract_pdf)
        self.render_card_reports.assert_not_called()

    def test_new_holder_vat_cannot_change_after_card_data_is_received(self):
        payload = self.payload()
        payload["contract_owner"]["vat"] = "76543210S"
        payload.update(payment_type="tpv", payment_authorization_accepted=True)
        result = self.www_obj.create_request(self.cursor, self.uid, payload)
        request_id = result["request_id"]
        self.www_obj.add_payment_card_data(
            self.cursor, self.uid, request_id, self.polissa.cups.name, {
                "creditcard_token": "paid-token", "creditcard_masked_number": "**** 1234",
                "creditcard_expiry_date": "12/30", "creditcard_cof_txnid": "paid-cof",
            },
        )
        with self.assertRaises(osv.except_osv):
            self.request_obj.write(self.cursor, self.uid, [request_id], {
                "titular_vat": "12345678Z",
            })

    def payload(self):
        return {
            "payment_type": "remesa",
            "iban": "ES9121000418450200051332",
            "sepa_accepted": True,
            "donation": True,
            "contract_info": {"cups": self.polissa.cups.name},
            "privacy_conditions": True,
            "general_contract_terms_accepted": True,
            # Membership creation is covered explicitly by the main scenarios.
            "linked_member": "without_member",
            "especial_cases": {
                "reason_death": False,
                "reason_merge": False,
                "reason_electrodep": False,
            },
            "contract_owner": {
                "name": "Maria",
                "surname": "Nova Titular",
                "vat": "12345678Z",
                "address": {
                    "street": "Carrer Nou",
                    "number": "1",
                    "postal_code": "17001",
                    "state_id": self.polissa.cups.id_municipi.state.id,
                    "city_id": self.polissa.cups.id_municipi.id,
                },
                "email": "maria@example.com",
                "phone": "600000000",
                "lang": "ca_ES",
            },
        }

    def queue_request(self, request_id):
        self.request_obj.write(
            self.cursor, self.uid, [request_id], {"state": "queued"}
        )
