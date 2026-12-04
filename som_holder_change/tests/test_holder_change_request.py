# -*- coding: utf-8 -*-
from __future__ import absolute_import

import os
import json

from lxml import etree

from osv import osv

import mock
from poweremail.poweremail_template import get_value
from tools.translate import trans_load

from destral import testing
from destral.transaction import Transaction


class TestHolderChangeRequest(testing.OOTestCase):

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user
        self.request_obj = self.openerp.pool.get("som.holder.change.request")
        self.imd_obj = self.openerp.pool.get("ir.model.data")
        self.polissa_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_0001"
        )[1]

    def tearDown(self):
        self.txn.stop()

    def _mock_combined_document_action(self):
        cursor = mock.Mock()
        request = mock.Mock(
            state="awaiting_signature", signature_process_id=False,
            documents_pending=False, payload={"payment_type": "remesa"},
            creditcard_token=False,
        )
        patches = {}
        for name in ("browse", "regenerate_documents", "prepare_signature", "send_sign_email"):
            patcher = mock.patch.object(self.request_obj, name)
            patches[name] = patcher.start()
            self.addCleanup(patcher.stop)
        patches["browse"].return_value = request
        patcher = mock.patch("som_holder_change.models.holder_change_request.pooler")
        db_pool = patcher.start()
        self.addCleanup(patcher.stop)
        lock_cursor = db_pool.get_db.return_value.cursor.return_value.__enter__.return_value
        lock_cursor.fetchone.return_value = (True,)
        calls = mock.Mock()
        for name in ("regenerate_documents", "prepare_signature", "send_sign_email"):
            calls.attach_mock(patches[name], name)
        calls.attach_mock(cursor.commit, "commit")
        return cursor, request, lock_cursor, calls

    def test_regenerate_and_send_commits_documents_before_preparing_signature(self):
        cursor, request, lock_cursor, calls = self._mock_combined_document_action()
        context = {"lang": "ca_ES"}
        self.assertTrue(self.request_obj.regenerate_and_send_signature(
            cursor, self.uid, [42], context=context
        ))
        self.assertEqual(calls.mock_calls, [
            mock.call.regenerate_documents(cursor, self.uid, [42], context=context),
            mock.call.commit(),
            mock.call.prepare_signature(cursor, self.uid, [42], context=context),
            mock.call.send_sign_email(cursor, self.uid, [42], context=context),
        ])
        self.assertEqual(context, {"lang": "ca_ES"})

    def test_regenerate_and_send_stops_after_recorded_regeneration_failure(self):
        cursor, request, lock_cursor, calls = self._mock_combined_document_action()

        def fail_regeneration(*args, **kwargs):
            request.documents_pending = True
            request.state = "validation_error"

        calls.regenerate_documents.side_effect = fail_regeneration
        self.assertTrue(self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42]))
        calls.commit.assert_not_called()
        calls.prepare_signature.assert_not_called()
        calls.send_sign_email.assert_not_called()

    def test_regenerate_and_send_stops_after_validation_or_signature_error(self):
        for failed_step in ("regenerate_documents", "prepare_signature"):
            cursor, request, lock_cursor, calls = self._mock_combined_document_action()
            getattr(calls, failed_step).side_effect = ValueError("failed step")
            with self.assertRaises(ValueError):
                self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42])
            calls.send_sign_email.assert_not_called()
            if failed_step == "regenerate_documents":
                calls.commit.assert_not_called()
                calls.prepare_signature.assert_not_called()

    def test_regenerate_and_send_rejects_locked_requests_and_existing_signatures(self):
        cursor, request, lock_cursor, calls = self._mock_combined_document_action()
        for state, signature in (
            ("preparing", False), ("queued", False), ("completed", False),
            ("execution_error", False), ("awaiting_signature", mock.Mock(id=7)),
        ):
            request.state = state
            request.signature_process_id = signature
            with self.assertRaises(osv.except_osv):
                self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42])
        calls.regenerate_documents.assert_not_called()
        calls.prepare_signature.assert_not_called()
        calls.send_sign_email.assert_not_called()

    def test_regenerate_and_send_rejects_card_payment_without_token(self):
        cursor, request, lock_cursor, calls = self._mock_combined_document_action()
        request.payload = {"payment_type": "tpv"}
        with self.assertRaises(osv.except_osv):
            self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42])
        calls.regenerate_documents.assert_not_called()
        calls.prepare_signature.assert_not_called()
        calls.send_sign_email.assert_not_called()

    def test_regenerate_and_send_accepts_completed_card_payment(self):
        cursor, request, lock_cursor, calls = self._mock_combined_document_action()
        request.payload = {"payment_type": "tpv"}
        request.creditcard_token = "paid-token"
        self.assertTrue(self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42]))
        calls.regenerate_documents.assert_called_once()
        calls.prepare_signature.assert_called_once()
        calls.send_sign_email.assert_called_once()

    def test_regenerate_and_send_does_not_repeat_after_signature_or_email_attempt(self):
        for email_fails in (False, True):
            cursor, request, lock_cursor, calls = self._mock_combined_document_action()

            def prepare_signature(*args, **kwargs):
                request.signature_process_id = mock.Mock(id=7)

            calls.prepare_signature.side_effect = prepare_signature
            if email_fails:
                calls.send_sign_email.side_effect = ValueError("email failed")
                with self.assertRaises(ValueError):
                    self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42])
            else:
                self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42])
            with self.assertRaises(osv.except_osv):
                self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42])
            calls.regenerate_documents.assert_called_once()
            calls.prepare_signature.assert_called_once()
            calls.send_sign_email.assert_called_once()

    def test_regenerate_and_send_rejects_another_running_combined_action(self):
        cursor, request, lock_cursor, calls = self._mock_combined_document_action()
        lock_cursor.fetchone.return_value = (False,)
        with self.assertRaises(osv.except_osv):
            self.request_obj.regenerate_and_send_signature(cursor, self.uid, [42])
        calls.regenerate_documents.assert_not_called()
        calls.prepare_signature.assert_not_called()
        calls.send_sign_email.assert_not_called()

    def test_form_groups_actions_with_documents_and_keeps_warnings_visible(self):
        view_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "views", "holder_change_request_view.xml",
        )
        form = etree.parse(view_path).xpath(
            "//record[@id='view_holder_change_request_form']/field[@name='arch']/form"
        )[0]
        self.assertEqual(
            [page.get("string") for page in form.xpath("./notebook/page")],
            [u"Nou titular", u"Documents i signatura", u"Pagament i sòcia",
             u"Tramitació i seguiment"],
        )
        documents_page = form.xpath("./notebook/page")[1]
        for name in (
            "contract_pdf", "mandate_pdf", "contract_number", "mandate_number",
            "signature_process_id",
        ):
            self.assertEqual(len(documents_page.xpath(".//field[@name='%s']" % name)), 1)
        self.assertEqual(
            [button.get("name") for button in documents_page.xpath(".//button")],
            ["regenerate_documents", "regenerate_and_send_signature",
             "prepare_signature", "send_sign_email",
             "cancel_signature_for_correction"],
        )
        regenerate = documents_page.xpath(".//button[@name='regenerate_documents']")[0]
        regenerate_and_send = documents_page.xpath(
            ".//button[@name='regenerate_and_send_signature']"
        )[0]
        self.assertIs(regenerate.getparent(), regenerate_and_send.getparent())
        self.assertIn("correu", regenerate_and_send.get("confirm"))
        self.assertFalse(form.xpath("./notebook/page[1]//button"))
        for name in ("documents_pending", "error_code", "error_message"):
            nodes = form.xpath(".//field[@name='%s']" % name)
            self.assertEqual(len(nodes), 1)
            self.assertFalse(nodes[0].xpath("ancestor::notebook"))
        self.assertEqual(
            len(form.xpath("./notebook/page[4]//button[@name='check_signature_and_execute']")),
            1,
        )

    def test_web_form_json_attrs_and_button_visibility(self):
        view_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_holder_change", "view_holder_change_request_form"
        )[1]
        # A reused test DB does not automatically reload XML on disk.
        view_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "views", "holder_change_request_view.xml",
        )
        form = etree.parse(view_path).xpath(
            "//record[@id='view_holder_change_request_form']/field[@name='arch']/form"
        )[0]
        self.openerp.pool.get("ir.ui.view").write(
            self.cursor, self.uid, [view_id], {"arch": etree.tostring(form)}
        )
        result = self.request_obj.fields_view_get_json_attrs(
            self.cursor, self.uid, view_id=view_id, view_type="form"
        )
        tree = etree.fromstring(result["arch"])
        for state in (
            "received", "preparing", "validation_error", "awaiting_payment",
            "awaiting_signature", "queued", "completed", "execution_error",
        ):
            for signature in (False, 42):
                for pending in (False, True):
                    values = {
                        "state": state, "signature_process_id": signature,
                        "documents_pending": pending,
                    }
                    for name, expected in (
                        ("regenerate_documents", not signature and state in (
                            "received", "preparing", "validation_error", "awaiting_payment",
                            "awaiting_signature",
                        )),
                        ("regenerate_and_send_signature", not signature and state in (
                            "received", "validation_error", "awaiting_signature",
                        )),
                        ("prepare_signature", not signature and not pending
                         and state == "awaiting_signature"),
                        ("cancel_signature_for_correction",
                         bool(signature) and state == "awaiting_signature"),
                        ("send_sign_email", bool(signature) and not pending
                         and state == "awaiting_signature"),
                        ("check_signature_and_execute", bool(signature) and not pending
                         and state == "awaiting_signature"),
                    ):
                        button = tree.xpath("//button[@name='{}']".format(name))[0]
                        visible = True
                        for node in button.xpath("ancestor-or-self::*[@json_attrs]"):
                            rules = json.loads(node.get("json_attrs")).get("invisible")
                            if not rules:
                                continue
                            matches = []
                            for rule in rules["rules"]:
                                value = values[rule["field"]]
                                if rule["operator"] == "!=":
                                    matches.append(value != rule["value"])
                                elif rule["operator"] == "=":
                                    matches.append(value == rule["value"])
                                elif rule["operator"] == "not in":
                                    matches.append(value not in rule["value"])
                                else:
                                    self.fail("Unexpected operator: {}".format(rule["operator"]))
                            if all(matches):
                                visible = False
                        self.assertEqual(visible, expected, (name, values))

    def test_create_sets_received_state(self):
        request_id = self.request_obj.create(
            self.cursor, self.uid, self.request_values()
        )

        request = self.request_obj.read(
            self.cursor,
            self.uid,
            request_id,
            ["state"],
        )

        self.assertEqual(request["state"], "received")

    def test_write_rejects_changes_to_request_identity(self):
        request_id = self.request_obj.create(
            self.cursor, self.uid, self.request_values()
        )

        for values in (
            {"payload": {"contract_owner": {"vat": "B12345678"}}},
            {"polissa_id": self.polissa_id},
            {"cups": "ES00000000000000000000"},
            {"owner_change_type": "S"},
            {"report_snapshot": {"version": 1}},
        ):
            with self.assertRaises(osv.except_osv):
                self.request_obj.write(
                    self.cursor, self.uid, [request_id], values
                )

    def test_write_allows_workflow_fields(self):
        request_id = self.request_obj.create(
            self.cursor, self.uid, self.request_values()
        )

        self.request_obj.write(
            self.cursor,
            self.uid,
            [request_id],
            {"state": "validation_error", "error_message": "Invalid IBAN"},
        )

        request = self.request_obj.read(
            self.cursor,
            self.uid,
            request_id,
            ["state", "error_message"],
        )
        self.assertEqual(request["state"], "validation_error")
        self.assertEqual(request["error_message"], "Invalid IBAN")

    def test_send_sign_email_reuses_pending_signature(self):
        signature_obj = self.openerp.pool.get("giscedata.signatura.process")
        mailbox_obj = self.openerp.pool.get("poweremail.mailbox")
        context = {"lang": "ca_ES"}
        for status in ("wait", "doing"):
            signature = mock.Mock(id=42, status=status, signature_url="https://sign.example/42")
            signature.template_id.id = 7
            request = mock.Mock(signature_process_id=signature, documents_pending=False)
            with mock.patch.object(self.request_obj, "browse", return_value=request):
                with mock.patch.object(signature_obj, "send_poweremail") as generate:
                    with mock.patch.object(signature_obj, "create") as create:
                        with mock.patch.object(mailbox_obj, "search", return_value=[9]) as search:
                            with mock.patch.object(mailbox_obj, "send_this_mail") as send:
                                self.assertTrue(self.request_obj.send_sign_email(
                                    self.cursor, self.uid, [1], context=context
                                ))
            generate.assert_called_once_with(self.cursor, self.uid, [42], context=context)
            create.assert_not_called()
            search.assert_called_once_with(
                self.cursor, self.uid,
                [("reference", "=", "giscedata.signatura.process,42"),
                 ("template_id", "=", 7), ("folder", "=", "outbox")],
                context=context,
            )
            send.assert_called_once_with(self.cursor, self.uid, [9], context=context)
        self.assertEqual(context, {"lang": "ca_ES"})

    def test_check_signature_and_execute_uses_existing_queue_endpoint(self):
        request_id = self.request_obj.create(
            self.cursor, self.uid, self.request_values()
        )
        context = {"lang": "ca_ES"}
        www_obj = self.openerp.pool.get("som.holder.change.www")
        with mock.patch.object(www_obj, "execute_request") as enqueue:
            self.assertTrue(self.request_obj.check_signature_and_execute(
                self.cursor, self.uid, [request_id], context=context
            ))
        enqueue.assert_called_once_with(
            self.cursor, self.uid, request_id, self.request_values()["cups"], context=context
        )

    def test_check_signature_and_execute_rejects_missing_signature(self):
        request_id = self.request_obj.create(
            self.cursor, self.uid, self.request_values()
        )
        www_obj = self.openerp.pool.get("som.holder.change.www")
        with mock.patch.object(www_obj, "execute_request_async") as enqueue:
            with self.assertRaises(osv.except_osv):
                self.request_obj.check_signature_and_execute(
                    self.cursor, self.uid, [request_id]
                )
        enqueue.assert_not_called()

    def test_send_sign_email_rejects_missing_or_unavailable_signature(self):
        signature_obj = self.openerp.pool.get("giscedata.signatura.process")
        mailbox_obj = self.openerp.pool.get("poweremail.mailbox")
        signatures = [False, mock.Mock(status="wait", signature_url=False)]
        signatures.extend(mock.Mock(status=status) for status in (
            "unsend", "completed", "canceled", "expired", "declined", "error",
        ))
        with mock.patch.object(signature_obj, "send_poweremail") as generate:
            with mock.patch.object(mailbox_obj, "send_this_mail") as send:
                for signature in signatures:
                    request = mock.Mock(signature_process_id=signature)
                    with mock.patch.object(self.request_obj, "browse", return_value=request):
                        with self.assertRaises(osv.except_osv):
                            self.request_obj.send_sign_email(self.cursor, self.uid, [1])
        generate.assert_not_called()
        send.assert_not_called()

    def test_signature_email_template_renders_link_and_language(self):
        template_obj = self.openerp.pool.get("poweremail.templates")
        template_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_holder_change", "email_signature_process_holder_change"
        )[1]
        request_id = self.request_obj.create(
            self.cursor, self.uid, self.request_values()
        )
        for signature_lang, email_lang in (
            ("ca_ES", "ca_ES"),
            ("es_ES", "es_ES"),
            ("en_US", "ca_ES"),
        ):
            lang_obj = self.openerp.pool.get("res.lang")
            if not lang_obj.search(self.cursor, self.uid, [("code", "=", email_lang)]):
                lang_obj.create(
                    self.cursor, self.uid, {"name": email_lang, "code": email_lang}
                )
            trans_load(
                self.cursor,
                os.path.join(os.path.dirname(__file__), "..", "i18n", email_lang + ".po"),
                email_lang, verbose=False,
            )
            context = {
                "lang": email_lang,
                "signature": {
                    "signature_url": "https://sign.example/42", "lang": signature_lang,
                },
            }
            template = template_obj.browse(
                self.cursor, self.uid, template_id, context=context
            )
            body = get_value(
                self.cursor, self.uid, request_id,
                message=template.def_body_text, template=template, context=context,
            )
            self.assertIn("https://sign.example/42", body)
            self.assertEqual(get_value(
                self.cursor, self.uid, request_id,
                message=template.lang, template=template, context=context,
            ), email_lang)

    def request_values(self, **values):
        result = {
            "polissa_id": self.polissa_id,
            "cups": "ES12345678901234567890",
            "owner_change_type": "T",
            "payload": {
                "contract_owner": {"vat": "12345678Z", "name": "New holder"},
                "iban": "ES9121000418450200051332",
            },
        }
        result.update(values)
        return result


class TestHolderChangeAddress(testing.OOTestCaseWithCursor):

    def setUp(self):
        super(TestHolderChangeAddress, self).setUp()
        self.request_obj = self.openerp.pool.get("som.holder.change.request")
        polissa_id = self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_tarifa_018"
        )[1]
        self.polissa = self.openerp.pool.get("giscedata.polissa").browse(
            self.cursor, self.uid, polissa_id
        )

    def test_new_card_holder_address_uses_state_country_without_iban(self):
        self._check_new_holder_address_country({"payment_type": "tpv"})

    def test_new_holder_address_country_does_not_follow_foreign_iban(self):
        self._check_new_holder_address_country({
            "payment_type": "remesa", "iban": "DE89370400440532013000",
        })

    def _check_new_holder_address_country(self, payment_values):
        payload = {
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
            },
        }
        payload.update(payment_values)
        partner_id = self.openerp.pool.get("res.partner").create(
            self.cursor, self.uid, {"name": "New address holder", "vat": "ES76543210S"}
        )
        request_id = self.request_obj.create(
            self.cursor, self.uid,
            {"polissa_id": self.polissa.id, "cups": self.polissa.cups.name,
             "owner_change_type": "T", "payload": payload},
        )
        request = self.request_obj.browse(self.cursor, self.uid, request_id)
        address_id = self.request_obj._create_holder_address(
            self.cursor, self.uid, request, partner_id
        )
        address = self.openerp.pool.get("res.partner.address").browse(
            self.cursor, self.uid, address_id
        )
        self.assertEqual(address.country_id.code, "ES")
        self.assertEqual(address.country_id.id, address.state_id.country_id.id)
