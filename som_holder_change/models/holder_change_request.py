# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals

import base64
import json
import logging
import pooler
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from uuid import uuid4


import netsvc

from osv import fields, osv
from oorq.oorq import AsyncMode
from tools.sql_utils import auto_close_cursor
from tools.translate import _

from . import holder_change_payload
from . import holder_change_reports
from . import holder_change_holder
from ..www import holder_change_validation


logger = logging.getLogger(__name__)


IMMUTABLE_FIELDS = frozenset([
    "polissa_id",
    "cups",
    "owner_change_type",
    "payload",
    "report_snapshot",
    "documents_pending",
    "holder_edited_by",
    "holder_edited_at",
])

REQUEST_STATES = [
    ("received", "Received"),
    ("preparing", "Preparing documents"),
    ("awaiting_payment", "Awaiting payment"),
    ("validation_error", "Validation error"),
    ("awaiting_signature", "Awaiting signature"),
    ("queued", "Queued"),
    ("completed", "Completed"),
    ("execution_error", "Execution error"),
]

STATE_TRANSITIONS = {
    "received": ("awaiting_payment", "awaiting_signature", "validation_error"),
    "preparing": ("awaiting_payment", "awaiting_signature", "validation_error"),
    "awaiting_payment": ("awaiting_signature",),
    "awaiting_signature": ("queued",),
    "queued": ("awaiting_signature", "completed", "execution_error"),
}


class SomHolderChangeRequest(osv.osv):
    _name = "som.holder.change.request"
    _description = "Holder change request"
    _rec_name = "cups"

    @auto_close_cursor()
    def process_signed_requests_cron(self, cursor, uid, ids, context=None):
        db = pooler.get_db(cursor.dbname)
        with db.cursor() as selection_cursor:
            request_ids = self.search(
                selection_cursor, uid,
                [("state", "=", "awaiting_signature"),
                 ("signature_process_id.status", "=", "completed")],
                limit=100, order="id", context=context,
            )
        for request_id in request_ids:
            # The same endpoint as the manual button locks and rechecks each
            # request before queuing, including if another caller got here first.
            with db.cursor() as request_cursor:
                try:
                    self.check_signature_and_execute(
                        request_cursor, uid, [request_id], context=context
                    )
                    request_cursor.commit()
                except Exception:
                    request_cursor.rollback()
                    logger.exception(
                        "Unable to enqueue signed holder change request %s", request_id
                    )
        return True

    def check_signature_and_execute(self, cursor, uid, ids, context=None):
        request = self.browse(cursor, uid, self._one_id(ids), context=context)
        self.pool.get("som.holder.change.www").execute_request(
            cursor, uid, request.id, request.cups, context=context
        )
        return True

    def send_sign_email(self, cursor, uid, ids, context=None):
        self._lock_requests(cursor, ids)
        request = self.browse(cursor, uid, self._one_id(ids), context=context)
        self._check_current_documents(request)
        signature = request.signature_process_id
        if not signature:
            raise osv.except_osv(_("Signature required"), _(
                "The request has not been sent for signing."))
        if signature.status not in ("wait", "doing"):
            raise osv.except_osv(_("Signature error"), _(
                "The signature process is not awaiting a signature."))
        if not signature.signature_url:
            raise osv.except_osv(_("Signature error"), _(
                "The signature URL is not available yet."))

        signature_obj = self.pool.get("giscedata.signatura.process")
        mailbox_obj = self.pool.get("poweremail.mailbox")
        # Generate the outbox entry before searching it; do not race an
        # asynchronous renderer with a fixed sleep as the lead button does.
        with AsyncMode("sync"):
            signature_obj.send_poweremail(cursor, uid, [signature.id], context=context)
        mail_ids = mailbox_obj.search(
            cursor, uid,
            [("reference", "=", "giscedata.signatura.process,{}".format(signature.id)),
             ("template_id", "=", signature.template_id.id),
             ("folder", "=", "outbox")],
            context=context,
        )
        mailbox_obj.send_this_mail(cursor, uid, mail_ids, context=context)
        return True

    def prepare(self, cursor, uid, request_id, context=None):
        request_id = self._one_id(request_id)
        with self._document_preparation_lock(cursor, request_id):
            self._lock_requests(cursor, [request_id])
            request = self.browse(cursor, uid, request_id, context=context)
            if request.state not in (
                "received", "preparing", "validation_error", "awaiting_payment",
            ):
                raise osv.except_osv(_("Invalid request state"), _(
                    "The request cannot be prepared in its current state."))
            self._check_holder_editable(request, allow_preparing=True)
            if self._payment_method(request) == "tpv" and not request.documents_pending:
                if request.creditcard_token:
                    return self._finalize_card_reports(cursor, uid, request_id, context=context)
                if request.report_snapshot:
                    return True
            return self._prepare_documents(cursor, uid, request_id, context=context)

    def set_card_data(self, cursor, uid, request_id, card_values, context=None):
        request_id = self._one_id(request_id)
        cursor.execute(
            "SELECT id FROM som_holder_change_request WHERE id = %s FOR UPDATE",
            (request_id,),
        )
        request = self.browse(cursor, uid, request_id, context=context)
        self._check_current_documents(request)
        if self._payment_method(request) != "tpv":
            raise osv.except_osv(_("Invalid payment method"), _(
                "The request does not use card payment."))
        if request.state != "awaiting_payment":
            raise osv.except_osv(_("Card data rejected"), _(
                "Card data cannot be changed for this request."))
        required = ("creditcard_token", "creditcard_masked_number",
                    "creditcard_expiry_date", "creditcard_cof_txnid")
        missing = [field for field in required if not card_values.get(field)]
        if missing:
            raise osv.except_osv(_("Invalid card data"), _(
                "Missing card fields: {}.").format(", ".join(missing)))
        last4 = "".join(
            char for char in card_values["creditcard_masked_number"] if char.isdigit()
        )[-4:]
        if len(last4) != 4:
            raise osv.except_osv(_("Invalid card data"), _(
                "The masked card number must contain its last four digits."))
        if not request.report_snapshot:
            raise osv.except_osv(_("Missing prepared reports"), _(
                "The request must be prepared before receiving card data."))
        if request.creditcard_token:
            if any(getattr(request, field) != card_values[field] for field in required):
                raise osv.except_osv(_("Card data rejected"), _(
                    "Card data cannot be changed for this request."))
            return self._finalize_card_reports(cursor, uid, request_id, context=context)
        super(SomHolderChangeRequest, self).write(
            cursor,
            uid,
            [request_id],
            dict((field, card_values[field]) for field in required),
            context=context,
        )
        # Preserve the payment information even if PDF rendering fails.
        cursor.commit()
        return self._finalize_card_reports(cursor, uid, request_id, context=context)

    def _finalize_card_reports(self, cursor, uid, request_id, context=None):
        cursor.execute(
            "SELECT id FROM som_holder_change_request WHERE id = %s FOR UPDATE",
            (request_id,),
        )
        request = self.browse(cursor, uid, request_id, context=context)
        if request.state == "awaiting_signature":
            return True
        if request.state != "awaiting_payment" or not request.creditcard_token:
            raise osv.except_osv(_("Invalid request state"), _(
                "The request is not ready to generate card documents."))
        reports = holder_change_reports.render_snapshot(
            request.report_snapshot, request.creditcard_masked_number, context=context
        )
        super(SomHolderChangeRequest, self).write(
            cursor, uid, [request_id],
            dict(reports, state="awaiting_signature", error_code=False, error_message=False),
            context=context,
        )
        return True

    def execute(self, cursor, uid, request_id, context=None):
        request_id = self._one_id(request_id)
        # Queue retries can run concurrently; serialize them before inspecting state.
        cursor.execute(
            "SELECT id FROM som_holder_change_request WHERE id = %s FOR UPDATE",
            (request_id,),
        )
        request = self.browse(cursor, uid, request_id, context=context)
        if request.state == "completed":
            self._copy_signed_documents(
                cursor, uid, request_id, request.result_polissa_id.id, context=context
            )
            self._notify_completed_request(cursor, uid, request_id, context=context)
            return {
                "switching_id": request.switching_id.id,
                "result_polissa_id": request.result_polissa_id.id,
            }
        self._check_current_documents(request)
        if request.state != "queued":
            raise osv.except_osv(
                _("Invalid request state"), _("The request has not been signed."))
        super(SomHolderChangeRequest, self).write(
            cursor,
            uid,
            [request_id],
            {
                "attempt_count": request.attempt_count + 1,
                "last_attempt_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
            context=context,
        )
        switching_id, polissa_id, _mandate_id, new_member_partner_id = self._run_holder_change(
            cursor, uid, request, context=context
        )
        self._copy_signed_documents(cursor, uid, request_id, polissa_id, context=context)
        super(SomHolderChangeRequest, self).write(
            cursor,
            uid,
            [request_id],
            {
                "state": "completed",
                "switching_id": switching_id,
                "result_polissa_id": polissa_id,
                "new_member_partner_id": new_member_partner_id,
            },
            context=context,
        )
        self._notify_completed_request(cursor, uid, request_id, context=context)
        return {"switching_id": switching_id, "result_polissa_id": polissa_id}

    def _archive_signed_documents(self, cursor, uid, request_id, context=None):
        cursor.execute(
            "SELECT id FROM som_holder_change_request WHERE id = %s FOR UPDATE",
            (request_id,),
        )
        request = self.browse(cursor, uid, request_id, context=context)
        process = request.signature_process_id
        if not process or process.status != "completed":
            return []

        attachment_obj = self.pool.get("ir.attachment")
        process_obj = self.pool.get("giscedata.signatura.process")
        provider_context = dict(context or {}, provider=process.provider)
        attachment_ids = []
        for document in process.files:
            if document.status != "completed" or not document.signature_id:
                raise ValueError("Signed document is not ready: {}".format(document.id))
            description = "Signatura digital: {}/{}".format(process.id, document.id)
            existing = attachment_obj.search(
                cursor, uid,
                [("res_model", "=", self._name), ("res_id", "=", request_id),
                 ("description", "=", description)],
                context=context,
            )
            if existing:
                attachment_ids.extend(existing)
                continue
            signed_pdf = process_obj.signed_document(
                cursor, uid, process.signature_id, document.signature_id,
                context=provider_context,
            )
            if not signed_pdf:
                raise ValueError("Signed document is empty: {}".format(document.id))
            attachment_ids.append(attachment_obj.create(
                cursor, uid,
                {"name": document.filename, "datas_fname": document.filename,
                 "datas": base64.b64encode(signed_pdf),
                 "res_model": self._name, "res_id": request_id,
                 "description": description, "category_id": document.category_id.id},
                context=context,
            ))
        return attachment_ids

    def _copy_signed_documents(self, cursor, uid, request_id, polissa_id, context=None):
        attachment_ids = self._archive_signed_documents(
            cursor, uid, request_id, context=context
        )
        attachment_obj = self.pool.get("ir.attachment")
        for attachment in attachment_obj.browse(cursor, uid, attachment_ids, context=context):
            existing = attachment_obj.search(
                cursor, uid,
                [("res_model", "=", "giscedata.polissa"), ("res_id", "=", polissa_id),
                 ("description", "=", attachment.description)],
                context=context,
            )
            if not existing:
                attachment_obj.copy(
                    cursor, uid, attachment.id,
                    {"res_model": "giscedata.polissa", "res_id": polissa_id},
                    context=context,
                )

    def write(self, cursor, uid, ids, values, context=None):
        immutable = IMMUTABLE_FIELDS.intersection(values)
        if immutable:
            raise osv.except_osv(
                _("Immutable request"),
                _("The request identity, payload and prepared reports cannot be modified."),
            )
        if holder_change_holder.HOLDER_FIELDS.intersection(values):
            return self._write_holder_data(cursor, uid, ids, values, context=context)
        if "state" in values:
            if values["state"] == "queued":
                for request in self.browse(cursor, uid, ids, context=context):
                    self._check_current_documents(request)
            for request in self.browse(cursor, uid, ids, context=context):
                if values["state"] == request.state:
                    continue
                allowed = STATE_TRANSITIONS.get(request.state, ())
                if values["state"] not in allowed:
                    raise osv.except_osv(
                        _("Invalid request state"),
                        _("The request state transition is not allowed."),
                    )
        return super(SomHolderChangeRequest, self).write(
            cursor, uid, ids, values, context=context
        )

    def _simulate_holder_change(self, cursor, uid, request_id, context=None):
        request = self.browse(cursor, uid, request_id, context=context)
        temporary_cursor = pooler.get_db(cursor.dbname).cursor()
        temporary_context = (context or {}).copy()
        temporary_context["is_dry_run"] = True
        try:
            request = self.browse(temporary_cursor, uid, request_id, context=temporary_context)
            _switching_id, polissa_id, mandate_id, _new_member_id = self._run_holder_change(
                temporary_cursor,
                uid,
                request,
                temporary=True,
                context=temporary_context,
            )
            if self._payment_method(request) == "tpv":
                reports = {
                    "report_snapshot": holder_change_reports.prepare_snapshot(
                        temporary_cursor, uid, self.pool, polissa_id, context=temporary_context
                    ),
                    "contract_pdf": False,
                    "mandate_pdf": False,
                }
            else:
                reports = self._render_reports(
                    temporary_cursor, uid, request, polissa_id, mandate_id,
                    context=temporary_context,
                )
        finally:
            temporary_cursor.rollback()
            temporary_cursor.close()
        return reports

    def _run_holder_change(self, cursor, uid, request, temporary=False, context=None):
        change_data = self._prepare_change_data(
            cursor, uid, request, temporary=temporary, context=context
        )
        execution = self._execute_m1_change(
            cursor, uid, request, change_data, temporary=temporary, context=context
        )
        self._apply_result_contract_values(
            cursor, uid, request, execution["polissa_id"], change_data, context=context
        )
        new_member_partner_id = change_data["is_new_member"] and change_data["partner_id"]
        return (
            execution["switching_id"],
            execution["polissa_id"],
            execution["mandate_id"],
            new_member_partner_id,
        )

    def _prepare_change_data(self, cursor, uid, request, temporary=False, context=None):
        if request.payload["linked_member"] == "already_member":
            resolved = self._resolve_existing_holder(
                cursor, uid, request.payload["linked_member_info"], context=context
            )
            if resolved != request.payload["resolved_holder"]:
                raise osv.except_osv(_("Member data changed"), _(
                    "The member data has changed. Please create a new request."))
        nocutoff_id = False
        if request.payload["especial_cases"].get("reason_electrodep"):
            nocutoff_id = self._indispensable_nocutoff_id(cursor, uid, context=context)
        partner_id = self._create_holder(cursor, uid, request, context=context)
        address_id = self._create_holder_address(
            cursor, uid, request, partner_id, context=context
        )
        member_partner_id, is_new_member, is_ct_ss_member = self._member_partner(
            cursor, uid, request, partner_id, context=context
        )
        payment_values = self._payment_values(
            cursor, uid, request, partner_id, temporary=temporary, context=context
        )
        return {
            "address_id": address_id,
            "is_ct_ss_member": is_ct_ss_member,
            "is_new_member": is_new_member,
            "member_partner_id": member_partner_id,
            "nocutoff_id": nocutoff_id,
            "partner_id": partner_id,
            "payment_values": payment_values,
        }

    def _execute_m1_change(
        self, cursor, uid, request, change_data, temporary=False, context=None
    ):
        switching_id, polissa_id = self._run_m1(
            cursor,
            uid,
            request,
            change_data["partner_id"],
            change_data["address_id"],
            change_data["payment_values"],
            temporary=temporary,
            context=context,
        )
        if temporary and request.owner_change_type == "S":
            # Subrogations keep the existing contract until M1 activation.
            # Project the future holder only inside the rolled-back simulation,
            # before preparing either the mandate or the contract reports.
            values = change_data["payment_values"].copy()
            if self._payment_method(request) == "tpv":
                values["bank"] = False
            values.update({
                "titular": change_data["partner_id"],
                "pagador": change_data["partner_id"],
                "pagador_sel": "titular",
                "notificacio": "titular",
                "altre_p": False,
                "direccio_pagament": change_data["address_id"],
                "direccio_notificacio": change_data["address_id"],
            })
            self.pool.get("giscedata.polissa").write(
                cursor, uid, polissa_id, values, context=context
            )
        mandate_id = self._create_mandate(
            cursor, uid, request, change_data["partner_id"], polissa_id,
            change_data["address_id"], change_data["payment_values"], context=context,
        )
        self._apply_post_m1_effects(
            cursor,
            uid,
            request,
            switching_id,
            change_data["partner_id"],
            change_data["member_partner_id"],
            change_data["address_id"],
            change_data["payment_values"],
            context=context,
        )
        self._apply_special_documents(
            cursor,
            uid,
            request,
            change_data["partner_id"],
            polissa_id,
            nocutoff_id=change_data["nocutoff_id"],
            context=context,
        )
        return {
            "mandate_id": mandate_id,
            "polissa_id": polissa_id,
            "switching_id": switching_id,
        }

    def _apply_result_contract_values(
        self, cursor, uid, request, polissa_id, change_data, context=None
    ):
        values = {
            "donatiu": request.payload["donation"],
        }
        member_partner_id = change_data["member_partner_id"]
        if member_partner_id:
            values["soci"] = member_partner_id
            if change_data["is_ct_ss_member"]:
                category_id = self.pool.get("ir.model.data").get_object_reference(
                    cursor,
                    uid,
                    "som_polissa_soci",
                    "origen_ct_sense_socia_category",
                )[1]
                values["category_id"] = [(4, category_id)]
        self.pool.get("giscedata.polissa").write(
            cursor, uid, polissa_id, values, context=context
        )
        if change_data["is_new_member"]:
            partner_obj = self.pool.get("res.partner")
            partner_obj.adopt_contracts_as_member(
                cursor, uid, change_data["partner_id"], context=context
            )
            if self._payment_method(request) == "remesa":
                partner = partner_obj.browse(
                    cursor, uid, change_data["partner_id"], context=context
                )
                partner_obj.create_member_fee_payment(
                    cursor,
                    uid,
                    partner.id,
                    holder_change_payload.clean_iban(request.payload["iban"]),
                    partner.ref,
                    "QUOTA-SOCIA-CANVI-TITULAR-{}".format(request.id),
                    context=context,
                )

    def _run_m1(
        self, cursor, uid, request, partner_id, address_id, payment_values,
        temporary=False, context=None,
    ):
        m1_payment_values, is_card_payment = self._m1_payment_values(
            cursor, uid, request, payment_values, context=context
        )
        values = self._m1_values(
            cursor, uid, request, partner_id, address_id, m1_payment_values, context=context
        )
        execution_context = (context or {}).copy()
        extra_values = {}
        signature_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if request.contract_number:
            extra_values["name"] = request.contract_number
        if extra_values:
            execution_context["new_contract_extra_vals"] = extra_values
        switching_ids = self.pool.get("giscedata.polissa").generate_M1_API(
            cursor, uid, request.polissa_id.id, values, context=execution_context
        )
        if len(switching_ids) != 1:
            raise osv.except_osv(
                _("M1 generation failed"),
                _("The holder change did not generate exactly one M1 case."),
            )
        switching = self.pool.get("giscedata.switching").browse(
            cursor, uid, switching_ids[0], context=context
        )
        if is_card_payment and request.owner_change_type == "S":
            # The wizard needed a temporary bank for validation. Never carry
            # the old payer's bank into the subrogation or create its mandate.
            self.pool.get("giscedata.switching.m1.01").write(
                cursor, uid, switching.get_pas().id, {"bank": False}, context=context
            )
        polissa_id = switching.polissa_ref_id.id
        if request.owner_change_type == "T":
            contract_values = {"data_firma_contracte": signature_date}
            if request.contract_number:
                contract_values["name"] = request.contract_number
            self.pool.get("giscedata.polissa").write(
                cursor,
                uid,
                polissa_id,
                contract_values,
                context=context,
            )
        # Subrogations retain the old payer until ATR activation. Their card
        # must be applied only after the new payer has been activated.
        if is_card_payment and request.owner_change_type != "S":
            self.pool.get("giscedata.polissa").write(
                cursor,
                uid,
                polissa_id,
                {
                    "payment_mode_id": payment_values["payment_mode_id"],
                    "tipo_pago": payment_values["tipo_pago"],
                    "creditcard": payment_values["creditcard"],
                },
                context=context,
            )
        return switching_ids[0], polissa_id

    def _m1_payment_values(self, cursor, uid, request, payment_values, context=None):
        values = payment_values.copy()
        is_card_payment = bool(values.pop("creditcard", None))
        if is_card_payment:
            # M1 cannot validate the recurrent card before the copied contract exists.
            values.update(self.pool.get("giscedata.polissa")._get_enginyers_payment_values(
                cursor, uid, context=context
            ))
            values["bank"] = request.polissa_id.bank.id
            # The bank helper also clears the card, but the M1 wizard has no card field.
            values.pop("creditcard", None)
        return values, is_card_payment

    def _m1_values(
        self, cursor, uid, request, partner_id, address_id, payment_values, context=None
    ):
        pricelist = request.polissa_id.llista_preu
        if not pricelist:
            raise osv.except_osv(_("Missing contract price list"), _(
                "The current contract needs a price list before preparing the holder change."))
        vat_kind = self.pool.get("res.partner").get_vat_type(
            cursor, uid, partner_id, context=context
        )
        values = {
            "change_atr": False,
            "change_adm": True,
            "owner_change_type": request.owner_change_type,
            "generate_new_contract": "create" if self._needs_new_contract(
                cursor, uid, request, context=context
            ) else "exists",
            "change_retail_tariff": False,
            # M1 uses this value for the new contract even when no tariff
            # change was requested. False would discard its current prices.
            "retail_tariff": pricelist.id,
            "activacio_cicle": "A",
            "owner": partner_id,
            "pagador": partner_id,
            "contact": partner_id,
            "cnae": request.polissa_id.cnae.id,
            "vat": holder_change_payload.normalize_holder_vat(
                self._contract_owner(request)
            )[2:],
            "vat_kind": vat_kind,
            "direccio_pagament": address_id,
            "direccio_notificacio": address_id,
        }
        wizard_obj = self.pool.get("giscedata.switching.mod.con.wizard")
        values.update(wizard_obj.get_partner_fields(cursor, uid, partner_id, "con"))
        values.update(wizard_obj.get_phone(cursor, uid, address_id))
        values.update(payment_values)
        if values["generate_new_contract"] == "exists":
            values["new_contract"] = request.polissa_id.id
        return values

    def _create_mandate(
        self, cursor, uid, request, partner_id, polissa_id, address_id, payment_values, context=None
    ):
        if self._payment_method(request) != "remesa":
            return False
        payment_mode = self.pool.get("payment.mode").browse(
            cursor, uid, payment_values["payment_mode_id"], context=context
        )
        mandate_obj = self.pool.get("payment.mandate")
        partner = self.pool.get("res.partner").browse(cursor, uid, partner_id, context=context)
        address = self.pool.get("res.partner.address").browse(
            cursor, uid, address_id, context=context
        )
        bank = self.pool.get("res.partner.bank").browse(
            cursor, uid, payment_values["bank"], context=context
        )
        mandate_context = dict(context or {}, lang=partner.lang, force_bank=bank)
        # Keep contract/company notes, but explicitly resolve the future debtor.
        # A subrogation's live contract still belongs to its previous payer.
        values = self.pool.get("giscedata.polissa").update_mandate_lang(
            cursor, uid, polissa_id, context=mandate_context
        )
        reference = values.pop("reference")
        debtor_address = (address.name_get(context=mandate_context)[0][1] or "").upper()
        debtor_contact = "{}, ".format(address.name).upper() if address.name else ""
        if debtor_contact:
            debtor_address = debtor_address.replace(debtor_contact, "")
        values.update({
            "name": request.mandate_number,
            "date": datetime.today().strftime("%Y-%m-%d"),
            "mandate_scheme": payment_mode.mandate_scheme or "core",
            "creditor_code": payment_mode.sepa_creditor_code,
            "debtor_name": partner.name,
            "debtor_vat": partner.vat,
            "debtor_address": debtor_address,
            "debtor_state": (address.state_id.name or "").upper(),
            "debtor_country": (address.country_id.name or "").upper(),
            "debtor_iban": bank.iban,
        })
        # create(reference=...) and update_from_reference() would overwrite
        # the debtor from the still-old live contract. Link it only afterwards.
        mandate_id = mandate_obj.create(
            cursor, uid, values, context=mandate_context
        )
        mandate_obj.write(
            cursor, uid, [mandate_id], {"reference": reference}, context=mandate_context
        )
        return mandate_id

    def _apply_post_m1_effects(
        self,
        cursor,
        uid,
        request,
        switching_id,
        partner_id,
        member_partner_id,
        address_id,
        payment_values,
        context=None,
    ):
        switching_obj = self.pool.get("giscedata.switching")
        polissa_obj = self.pool.get("giscedata.polissa")
        partner = self.pool.get("res.partner").browse(
            cursor, uid, partner_id, context=context
        )
        address = self.pool.get("res.partner.address").browse(
            cursor, uid, address_id, context=context
        )
        member = member_partner_id and self.pool.get("res.partner").browse(
            cursor, uid, member_partner_id, context=context
        ) or False
        iban = "-"
        if payment_values.get("bank"):
            iban = self.pool.get("res.partner.bank").browse(
                cursor, uid, payment_values["bank"], context=context
            ).iban
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # TODO: Revisar i actualitzar observacions
        observation = (
            "-- webforms diu: --\n"
            "****Canvi de titular amb soci vinculat ({} {})****\n"
            "Data de petició: {}\nNou Titular: {}\nNIF: {}\n"
            "Contacte: {} {}\nIBAN: {}\n-- webforms ha dit --"
        ).format(
            member and member.name or "-",
            member and member.ref or "-",
            timestamp,
            partner.name,
            partner.vat[2:],
            address.email or "",
            address.phone or address.mobile or "",
            iban,
        )
        old_polissa = polissa_obj.browse(
            cursor, uid, request.polissa_id.id, context=context
        )
        polissa_obj.write(
            cursor,
            uid,
            request.polissa_id.id,
            {
                "no_estimable": True,
                "observacions_estimacio": holder_change_payload.append_observation(
                    old_polissa.observacions_estimacio,
                    "\n(webforms)[{}] Canvi de titular".format(timestamp),
                ),
                "observacions": holder_change_payload.append_observation(
                    old_polissa.observacions, observation),
            },
            context=context,
        )
        switching = switching_obj.browse(cursor, uid, switching_id, context=context)
        payload = json.dumps(request.payload, sort_keys=True, indent=2)
        switching_obj.write(
            cursor,
            uid,
            switching_id,
            {
                "state": "draft" if request.owner_change_type == "S" else "open",
                "user_observations": holder_change_payload.append_observation(
                    switching.user_observations, payload
                ),
            },
            context=context,
        )

    def _create_holder(self, cursor, uid, request, context=None):
        if request.payload.get("linked_member") == "already_member":
            partner_id = request.payload["resolved_holder"]["partner_id"]
            if request.holder_edited_at:
                self.pool.get("res.partner").write(
                    cursor, uid, [partner_id],
                    {"lang": self._holder_language(cursor, uid, request, context=context)},
                    context=context,
                )
            return partner_id
        contract_owner = self._contract_owner(request)
        vat = holder_change_payload.normalize_holder_vat(contract_owner)
        partner_obj = self.pool.get("res.partner")
        values = {
            "name": holder_change_payload.holder_full_name(contract_owner),
            "vat": vat,
            "lang": self._holder_language(cursor, uid, request, context=context),
        }
        if not holder_change_payload.is_individual_holder(contract_owner):
            values["comment"] = " Persona representant: {}\n NIF representant: {}".format(
                contract_owner["proxy_name"], contract_owner["proxy_vat"]
            )
        partner_ids = partner_obj.search(
            cursor, uid, [("vat", "=", vat)], limit=1, context=context
        )
        if partner_ids:
            if request.holder_edited_at:
                partner_obj.write(
                    cursor, uid, partner_ids, {"lang": values["lang"]}, context=context
                )
            return partner_ids[0]
        return partner_obj.create(cursor, uid, values, context=context)

    def _holder_language(self, cursor, uid, request, context=None):
        language = self._contract_owner(request)["lang"]
        language_ids = self.pool.get("res.lang").search(
            cursor, uid, [("code", "=", language)], limit=1, context=context
        )
        return language if language_ids else request.polissa_id.titular.lang

    def _create_holder_address(self, cursor, uid, request, partner_id, context=None):
        if (request.payload.get("linked_member") == "already_member"
                and not request.holder_edited_at):
            return request.payload["resolved_holder"]["address_id"]
        contract_owner = self._contract_owner(request)
        address = contract_owner["address"]
        address_obj = self.pool.get("res.partner.address")
        domain = [
            ("partner_id", "=", partner_id),
            ("nv", "=", address["street"]),
            ("pnp", "=", address["number"]),
        ]
        if request.holder_edited_at:
            # Never silently discard corrected contacts or mutate shared addresses.
            domain.extend([
                ("email", "=", contract_owner["email"]),
                ("phone", "=", contract_owner["phone"]),
                ("zip", "=", address["postal_code"]),
                ("state_id", "=", address["state_id"]),
                ("id_municipi", "=", address["city_id"]),
            ])
            domain.extend((field, "=", address.get(key) or False) for field, key in (
                ("pt", "floor"), ("es", "stair"), ("pu", "door"), ("bq", "block"),
            ))
        address_ids = address_obj.search(
            cursor,
            uid,
            domain,
            limit=1,
            context=context,
        )
        # TODO: This works like webforms, but it may be better
        #       to update the existing address instead of reusing it.
        if address_ids:
            return address_ids[0]
        state = self.pool.get("res.country.state").browse(
            cursor, uid, address["state_id"], context=context
        )
        values = {
            "partner_id": partner_id,
            "name": holder_change_payload.holder_full_name(contract_owner),
            "nv": address["street"],
            "pnp": address["number"],
            "pt": address.get("floor"),
            "es": address.get("stair"),
            "pu": address.get("door"),
            "bq": address.get("block"),
            "zip": address["postal_code"],
            "id_municipi": address["city_id"],
            "id_poblacio": self._get_or_create_poblacio(
                cursor, uid, address["city_id"], context=context
            ),
            "state_id": address["state_id"],
            "country_id": state.country_id.id,
            "email": contract_owner["email"],
            "phone": contract_owner["phone"],
        }
        return address_obj.create(cursor, uid, values, context=context)

    def _iban_country(self, cursor, uid, iban, context=None):
        country_ids = self.pool.get("res.country").search(
            cursor, uid, [("code", "=", iban[:2])], limit=1, context=context
        )
        if not country_ids:
            raise osv.except_osv(_("Invalid IBAN"), _("The IBAN country is invalid."))
        return country_ids[0]

    def _get_or_create_poblacio(self, cursor, uid, municipi_id, context=None):
        poblacio_obj = self.pool.get("res.poblacio")
        municipi = self.pool.get("res.municipi").browse(
            cursor, uid, municipi_id, context=context
        )
        poblacio_ids = poblacio_obj.search(
            cursor,
            uid,
            [("municipi_id", "=", municipi_id), ("name", "=", municipi.name)],
            limit=1,
            context=context,
        )
        return poblacio_ids[0] if poblacio_ids else poblacio_obj.create(
            cursor,
            uid,
            {"municipi_id": municipi_id, "name": municipi.name},
            context=context,
        )

    def _member_partner(self, cursor, uid, request, holder_id, context=None):
        linked_member = request.payload["linked_member"]
        if linked_member == "already_member":
            return holder_id, False, False
        if linked_member == "sponsored":
            member = request.payload["linked_member_info"]
            return self._linked_member_partner(
                cursor, uid, member, context=context
            ), False, False
        if linked_member == "new_member":
            existing_member_ids = self.pool.get("somenergia.soci").search(
                cursor,
                uid,
                [("partner_id", "=", holder_id)],
                limit=1,
                context=context,
            )
            if existing_member_ids:
                return holder_id, False, False
            self.pool.get("res.partner").become_member(
                cursor, uid, holder_id, context=context
            )
            return holder_id, True, False
        ct_ss_member_id = self.pool.get("ir.model.data").get_object_reference(
            cursor, uid, "som_polissa_soci", "res_partner_soci_ct"
        )[1]
        return ct_ss_member_id, False, True

    def _linked_member_partner(self, cursor, uid, member, context=None):
        vat = holder_change_payload.normalize_holder_vat(member)
        member_ids = self.pool.get("somenergia.soci").search(
            cursor, uid, [("vat", "=", vat)], context=context
        )
        for member_record in self.pool.get("somenergia.soci").browse(
            cursor, uid, member_ids, context=context
        ):
            if member_record.www_soci == member["code"]:
                return member_record.partner_id.id
        raise osv.except_osv(
            _("Member not found"), _("The linked member does not exist or is inactive.")
        )

    def _payment_values(self, cursor, uid, request, partner_id, temporary=False, context=None):
        if self._payment_method(request) == "tpv":
            card_data = {
                "token": request.creditcard_token or "validation-token-{}".format(request.id),
                "masked_number": request.creditcard_masked_number or "**** **** **** 0000",
                "expiry_date": request.creditcard_expiry_date or "12/30",
                "cof_txnid": request.creditcard_cof_txnid or "validation-cof-{}".format(request.id),
            }
            card_id = self.pool.get("res.partner.creditcard").create(
                cursor, uid, dict(card_data, partner_id=partner_id), context=context
            )
            imd_obj = self.pool.get("ir.model.data")
            return {
                "payment_mode_id": imd_obj.get_object_reference(
                    cursor, uid, "som_card_payment", "payment_mode_card_recurrent"
                )[1],
                "tipo_pago": imd_obj.get_object_reference(
                    cursor, uid, "som_card_payment", "payment_type_card_recurrent"
                )[1],
                "creditcard": card_id,
            }

        iban = holder_change_payload.clean_iban(request.payload["iban"])
        bank_obj = self.pool.get("res.partner.bank")
        if not bank_obj.is_iban_valid(cursor, uid, iban):
            raise osv.except_osv(_("Invalid IBAN"), _("The IBAN is invalid."))
        country_id = self._iban_country(cursor, uid, iban, context=context)
        bank_ids = bank_obj.search(
            cursor,
            uid,
            [("partner_id", "=", partner_id), ("iban", "=", iban)],
            limit=1,
            context=context,
        )
        if bank_ids:
            bank_id = bank_ids[0]
        else:
            onchange = bank_obj.onchange_banco(
                cursor, uid, [], iban[4:].encode("ascii"), country_id, context or {}
            )
            if "value" not in onchange:
                raise osv.except_osv(
                    _("Invalid IBAN"),
                    onchange.get("warning", {}).get("message", _("The IBAN is invalid.")),
                )
            values = onchange["value"]
            values.update({
                "state": "iban",
                "iban": iban,
                "partner_id": partner_id,
                "country_id": country_id,
                "acc_country_id": country_id,
                "state_id": self._contract_owner(request)["address"]["state_id"],
            })
            bank_id = bank_obj.create(cursor, uid, values, context=context)
        values = self.pool.get("giscedata.polissa")._get_enginyers_payment_values(
            cursor, uid, context=context
        )
        values["bank"] = bank_id
        return values

    def _apply_special_documents(
        self,
        cursor,
        uid,
        request,
        partner_id,
        polissa_id,
        nocutoff_id=False,
        context=None,
    ):
        cases = request.payload["especial_cases"]
        category_code, description = holder_change_payload.special_case_document_spec(cases)
        target_model = "giscedata.polissa"
        target_id = polissa_id
        if cases.get("reason_electrodep"):
            target_id = self._get_or_create_electrodependency_document(
                cursor, uid, partner_id, polissa_id, context=context
            )
            target_model = "som.documents.sensibles"
            self.pool.get("giscedata.polissa").write(
                cursor,
                uid,
                polissa_id,
                {"nocutoff": nocutoff_id or self._indispensable_nocutoff_id(
                    cursor, uid, context=context
                )},
                context=context,
            )
        if not category_code:
            return

        self._copy_special_case_attachments(
            cursor,
            uid,
            request,
            category_code,
            description,
            target_model,
            target_id,
            context=context,
        )

    def _get_or_create_electrodependency_document(
        self, cursor, uid, partner_id, polissa_id, context=None
    ):
        category_id = self.pool.get("ir.model.data").get_object_reference(
            cursor,
            uid,
            "som_documents_sensibles",
            "documents_sensibles_category_electrodependent",
        )[1]
        document_obj = self.pool.get("som.documents.sensibles")
        document_ids = document_obj.search(
            cursor,
            uid,
            [("partner_id", "=", partner_id), ("categoria", "=", category_id)],
            context=context,
        )
        if document_ids:
            return document_ids[0]
        today = datetime.today().strftime("%Y-%m-%d")
        return document_obj.create(
            cursor,
            uid,
            {
                "name": self.pool.get("giscedata.polissa").read(
                    cursor, uid, polissa_id, ["name"], context=context
                )["name"],
                "data_recepcio": today,
                "darrera_data_valida": today,
                "partner_id": partner_id,
                "categoria": category_id,
            },
            context=context,
        )

    def _indispensable_nocutoff_id(self, cursor, uid, context=None):
        nocutoff_ids = self.pool.get("giscedata.polissa.nocutoff").search(
            cursor, uid, [("motiu", "like", "imprescindible")], limit=1, context=context
        )
        if not nocutoff_ids:
            raise osv.except_osv(
                _("Missing no-cutoff reason"),
                _("The indispensable supply no-cutoff reason is required."),
            )
        return nocutoff_ids[0]

    def _copy_special_case_attachments(
        self,
        cursor,
        uid,
        request,
        category_code,
        description,
        target_model,
        target_id,
        context=None,
    ):
        attachment_obj = self.pool.get("ir.attachment")
        attachment_ids = attachment_obj.search(
            cursor,
            uid,
            [
                ("res_model", "=", "som.holder.change.request"),
                ("res_id", "=", request.id),
            ],
            context=context,
        )
        for attachment in attachment_obj.browse(cursor, uid, attachment_ids, context=context):
            if attachment.category_id.code != category_code:
                continue
            copied_ids = attachment_obj.search(
                cursor,
                uid,
                [
                    ("res_model", "=", target_model),
                    ("res_id", "=", target_id),
                    ("category_id", "=", attachment.category_id.id),
                    ("datas_fname", "=", attachment.datas_fname),
                    ("description", "=", description),
                ],
                context=context,
            )
            if any(copied.datas == attachment.datas for copied in attachment_obj.browse(
                cursor, uid, copied_ids, context=context
            )):
                continue
            attachment_obj.create(
                cursor,
                uid,
                {
                    "name": attachment.name,
                    "datas": attachment.datas,
                    "datas_fname": attachment.datas_fname,
                    "category_id": attachment.category_id.id,
                    "description": description,
                    "res_model": target_model,
                    "res_id": target_id,
                },
                context=context,
            )

    def _render_reports(self, cursor, uid, request, polissa_id, mandate_id, context=None):
        contract_pdf, _format = netsvc.LocalService(
            "report.giscedata.polissa.contract.summary.full"
        ).create(cursor, uid, [polissa_id], {}, context=context)
        result = {"contract_pdf": base64.b64encode(contract_pdf)}
        if mandate_id:
            mandate_pdf, _format = netsvc.LocalService("report.report_mandato").create(
                cursor, uid, [mandate_id], {}, context=context
            )
            result["mandate_pdf"] = base64.b64encode(mandate_pdf)
        return result

    def _notify_completed_request(self, cursor, uid, request_id, context=None):
        request = self.browse(cursor, uid, request_id, context=context)
        for notification in self._completed_notification_specs(
            cursor, uid, request, context=context
        ):
            try:
                self._send_mail(
                    cursor,
                    uid,
                    notification["module"],
                    notification["xml_id"],
                    notification["model"],
                    notification["record_id"],
                    notification["recipient"],
                    from_email=notification["from_email"],
                    context=context,
                )
            except Exception as error:
                logger.exception("Unable to send holder change notification: %s", error)
                continue
            super(SomHolderChangeRequest, self).write(
                cursor, uid, [request_id], {notification["field"]: True}, context=context
            )

    def _completed_notification_specs(self, cursor, uid, request, context=None):
        switching = request.switching_id
        pas = switching.get_pas()
        notifications = []
        if not request.owner_notification_sent:
            notifications.append({
                "field": "owner_notification_sent",
                "module": "giscedata_switching" if request.owner_change_type == "T"
                else "som_polissa_condicions_generals",
                "xml_id": "notification_atr_M1_01" if request.owner_change_type == "T"
                else "notification_atr_M1_01_SS",
                "model": "giscedata.switching",
                "record_id": switching.id,
                "recipient": pas.direccio_notificacio.email,
                "from_email": "modifica@somenergia.coop",
            })
        if not request.old_owner_notification_sent:
            notifications.append({
                "field": "old_owner_notification_sent",
                "module": "som_switching",
                "xml_id": "email_validacio_dades_canvi_titular",
                "model": "giscedata.switching",
                "record_id": switching.id,
                "recipient": switching.mail_pagador_polissa,
                "from_email": "modifica@somenergia.coop",
            })
        if request.new_member_partner_id and not request.member_notification_sent:
            member_ids = self.pool.get("somenergia.soci").search(
                cursor,
                uid,
                [("partner_id", "=", request.new_member_partner_id.id)],
                limit=1,
                context=context,
            )
            if member_ids:
                notifications.append({
                    "field": "member_notification_sent",
                    "module": "som_polissa_soci",
                    "xml_id": "nou_soci_mail_webforms",
                    "model": "somenergia.soci",
                    "record_id": member_ids[0],
                    "recipient": False,
                    "from_email": False,
                })
        return notifications

    def _send_mail(
        self,
        cursor,
        uid,
        module,
        xml_id,
        src_model,
        record_id,
        recipient,
        from_email=False,
        context=None,
    ):
        imd_obj = self.pool.get("ir.model.data")
        template_id = imd_obj.get_object_reference(cursor, uid, module, xml_id)[1]
        template = self.pool.get("poweremail.templates").read(
            cursor, uid, template_id, ["enforce_from_account"], context=context
        )
        from_id = template.get("enforce_from_account", False)
        if from_email:
            from_ids = self.pool.get("poweremail.core_accounts").search(
                cursor, uid, [("email_id", "=", from_email)], limit=1, context=context
            )
            from_id = from_ids and from_ids[0] or False
        elif from_id:
            from_id = from_id[0]
        if not from_id:
            raise osv.except_osv(
                _("Missing sender account"), _("No sender account is configured."))
        mail_context = {
            "active_ids": [record_id],
            "active_id": record_id,
            "template_id": template_id,
            "src_model": src_model,
            "src_rec_ids": [record_id],
            "from": from_id,
            "state": "single",
            "priority": "2",
        }
        wizard_id = self.pool.get("poweremail.send.wizard").create(
            cursor,
            uid,
            {"state": "single", "priority": "2", "from": from_id, "to": recipient},
            context=mail_context,
        )
        return self.pool.get("poweremail.send.wizard").send_mail(
            cursor, uid, [wizard_id], context=mail_context
        )

    def _reserve_references(self, cursor, uid, request_id, context=None):
        request = self.browse(cursor, uid, request_id, context=context)
        values = {}
        if (
            self._needs_new_contract(cursor, uid, request, context=context)
            and not request.contract_number
        ):
            values["contract_number"] = self.pool.get("ir.sequence").get(
                cursor, uid, "giscedata.polissa"
            )
        if self._payment_method(request) == "remesa" and not request.mandate_number:
            values["mandate_number"] = uuid4().hex
        if values:
            super(SomHolderChangeRequest, self).write(
                cursor, uid, [request_id], values, context=context
            )

    def _needs_new_contract(self, cursor, uid, request, context=None):
        return request.owner_change_type == "T"

    def _payment_method(self, request):
        return request.payload["payment_type"]

    def _one_id(self, ids):
        if isinstance(ids, (list, tuple)):
            if len(ids) != 1:
                raise osv.except_osv(_("Invalid holder change"),
                                     _("Exactly one request is required."))
            return ids[0]
        return ids

    def _resolve_existing_holder(self, cursor, uid, member, context=None):
        """Resolve ERP data once; preparation/execution must match this snapshot."""
        member_context = dict(context or {}, active_test=True)
        partner_id = self._linked_member_partner(cursor, uid, member, context=member_context)
        member_ids = self.pool.get("somenergia.soci").search(
            cursor, uid,
            [("partner_id", "=", partner_id), ("baixa", "=", False), ("active", "=", True)],
            context=member_context,
        )
        if not member_ids:
            raise osv.except_osv(
                _("Member not found"), _("The linked member does not exist or is inactive."))
        partner_obj = self.pool.get("res.partner")
        partner = partner_obj.browse(cursor, uid, partner_id, context=member_context)
        address_id = partner_obj.address_get(
            cursor, uid, partner_id, adr_pref=["default"]
        ).get("default")
        if not address_id:
            raise osv.except_osv("INCOMPLETE_MEMBER_DATA", _(
                "The member needs a complete default address, email, phone and language."))
        address = self.pool.get("res.partner.address").browse(
            cursor, uid, address_id, context=member_context
        )
        if not all((
            partner.name, partner.vat, partner.lang, address.street, address.zip,
            address.country_id, address.state_id, address.id_municipi,
            address.email, address.phone or address.mobile,
        )):
            raise osv.except_osv("INCOMPLETE_MEMBER_DATA", _(
                "The member needs a complete default address, email, phone and language."))
        return {
            "partner_id": partner_id,
            "address_id": address_id,
            "contract_owner": {
                "name": partner.name,
                "vat": partner.vat,
                "lang": partner.lang,
                "email": address.email,
                "phone": address.phone or address.mobile,
                "address": {
                    "name": address.name,
                    "street": address.nv or address.street,
                    "number": address.pnp,
                    "floor": address.pt,
                    "stair": address.es,
                    "door": address.pu,
                    "block": address.bq,
                    "postal_code": address.zip,
                    "country_id": address.country_id.id,
                    "state_id": address.state_id.id,
                    "city_id": address.id_municipi.id,
                    "population_id": address.id_poblacio.id,
                },
            },
        }

    def _apply_subrogation_card_payment(self, cursor, uid, switching_id, context=None):
        request_ids = self.search(
            cursor, uid,
            [("switching_id", "=", switching_id), ("state", "=", "completed"),
             ("owner_change_type", "=", "S")],
            context=context,
        )
        for request in self.browse(cursor, uid, request_ids, context=context):
            if self._payment_method(request) != "tpv":
                continue
            contract = request.switching_id.polissa_ref_id
            owner = self._contract_owner(request)
            if contract.pagador.vat != holder_change_payload.normalize_holder_vat(owner):
                raise osv.except_osv(_("Invalid card data"), _(
                    "The activated contract payer does not match the card holder."))
            card_ids = self.pool.get("res.partner.creditcard").search(
                cursor, uid,
                [("partner_id", "=", contract.pagador.id), ("token", "=", request.creditcard_token),
                 ("cof_txnid", "=", request.creditcard_cof_txnid)],
                order="id desc", limit=1, context=context,
            )
            if not card_ids:
                raise osv.except_osv(_("Invalid card data"), _(
                    "The holder change payment card is missing or inactive."))
            imd_obj = self.pool.get("ir.model.data")
            values = {
                "creditcard": card_ids[0],
                "bank": False,
                "payment_mode_id": imd_obj.get_object_reference(
                    cursor, uid, "som_card_payment", "payment_mode_card_recurrent"
                )[1],
                "tipo_pago": imd_obj.get_object_reference(
                    cursor, uid, "som_card_payment", "payment_type_card_recurrent"
                )[1],
            }
            self.pool.get("giscedata.polissa").write(
                cursor, uid, contract.id, values, context=context
            )
            if contract.modcontractual_activa:
                self.pool.get("giscedata.polissa.modcontractual").write(
                    cursor, uid, contract.modcontractual_activa.id, values, context=context
                )
        return True

    def create(self, cursor, uid, values, context=None):
        values = values.copy()
        holder_values = holder_change_holder.initial_values(values.get("payload", {}))
        # RPC callers cannot supply working data different from the received payload.
        values.update(holder_values)
        values["documents_pending"] = False
        values["holder_edited_by"] = False
        values["holder_edited_at"] = False
        return super(SomHolderChangeRequest, self).create(
            cursor, uid, values, context=context
        )

    def _contract_owner(self, request):
        return holder_change_holder.owner_values(request)

    def _check_current_documents(self, request):
        if request.documents_pending:
            raise osv.except_osv(_("Documents pending regeneration"), _(
                "The holder data has changed. Regenerate the documents before continuing."))

    def _lock_requests(self, cursor, ids):
        if not isinstance(ids, (list, tuple)):
            ids = [ids]
        if not ids:
            return
        cursor.execute(
            "SELECT id FROM som_holder_change_request WHERE id IN %s ORDER BY id FOR UPDATE",
            (tuple(ids),),
        )

    def _check_holder_editable(self, request, allow_preparing=False):
        editable_states = (
            "received", "validation_error", "awaiting_payment", "awaiting_signature",
        )
        # Only preparation entry points holding the independent lock opt in.
        if allow_preparing:
            editable_states += ("preparing",)
        if request.state not in editable_states:
            raise osv.except_osv(_("Holder data locked"), _(
                "Holder data cannot be edited while preparing, processing or after completion."))
        if request.signature_process_id:
            raise osv.except_osv(_("Holder data locked"), _(
                "Cancel the signature before correcting the holder data."))

    def _write_holder_data(self, cursor, uid, ids, values, context=None):
        if set(values).difference(holder_change_holder.HOLDER_FIELDS):
            raise osv.except_osv(_("Holder data locked"), _(
                "Save holder data separately from workflow changes."))
        self._lock_requests(cursor, ids)
        for request in self.browse(
            cursor, uid, ids if isinstance(ids, (list, tuple)) else [ids], context=context
        ):
            current = self.read(cursor, uid, request.id, list(values), context=context)
            changed = {}
            for field, value in values.items():
                old = current[field]
                if isinstance(old, (tuple, list)):
                    old = old[0]
                if (old or False) != (value or False):
                    changed[field] = value
            if not changed:
                continue
            self._check_holder_editable(request)
            if holder_change_holder.IDENTITY_FIELDS.intersection(changed):
                original = holder_change_holder.received_owner(request.payload)
                if original.get("vat"):
                    partner_ids = self.pool.get("res.partner").search(
                        cursor, uid,
                        [("vat", "=", holder_change_payload.normalize_holder_vat(original))],
                        context=dict(context or {}, active_test=False),
                    )
                    if partner_ids:
                        raise osv.except_osv(_("Holder data locked"), _(
                            "To correct an existing holder's identity, update their partner "
                            "record and create a new request. "
                            "Contact details can be corrected here."))
            if "titular_vat" in changed and request.creditcard_token:
                new_vat = holder_change_validation.normalize_vat(changed["titular_vat"])
                if new_vat != holder_change_validation.normalize_vat(request.titular_vat):
                    raise osv.except_osv(_("Holder data locked"), _(
                        "The holder VAT cannot change after receiving card payment data."))
            # Keep both the original submission and an audit of every correction.
            audit = json.dumps({
                "before": dict((field, current[field]) for field in changed),
                "after": changed,
            }, sort_keys=True, ensure_ascii=False)
            self.pool.get("ir.attachment").create(cursor, uid, {
                "name": "holder-data-correction.json",
                "datas_fname": "holder-data-correction.json",
                "datas": base64.b64encode(audit.encode("utf-8")),
                "res_model": self._name, "res_id": request.id,
                "description": "Holder data correction",
            }, context=context)
            changed.update({
                "documents_pending": True, "contract_pdf": False, "mandate_pdf": False,
                "report_snapshot": False, "holder_edited_by": uid,
                "holder_edited_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            super(SomHolderChangeRequest, self).write(
                cursor, uid, [request.id], changed, context=context
            )
        return True

    def _validate_holder_for_documents(self, cursor, uid, request, context=None):
        payload = deepcopy(request.payload)
        payload.pop("resolved_holder", None)
        payload["contract_owner"] = self._contract_owner(request)
        if payload["linked_member"] == "already_member":
            payload["linked_member"] = "without_member"
        error = holder_change_validation.validate_required_fields(payload)
        owner = payload["contract_owner"]
        required = ["name", "vat", "email", "phone", "lang"]
        if request.payload["linked_member"] != "already_member" and owner.get("vat"):
            required.extend(
                ["surname"] if holder_change_payload.is_individual_holder(owner)
                else ["proxy_name", "proxy_vat"]
            )
        address_required = ["street", "number", "postal_code", "state_id", "city_id"]
        if error or not all(owner.get(key) for key in required) or not all(
            owner["address"].get(key) for key in address_required
        ) or not self.pool.get("res.lang").search(
            cursor, uid, [("code", "=", owner["lang"])], limit=1, context=context
        ):
            raise osv.except_osv(_("Invalid holder data"), _(
                "Complete the holder name, VAT, contact details, language and address."))
        if request.payload["linked_member"] != "already_member":
            error = holder_change_validation.validate_holder(payload)
            if error:
                raise osv.except_osv(_("Invalid holder data"), error["error"])
        if "@" not in owner["email"] or "." not in owner["email"].split("@")[-1]:
            raise osv.except_osv(_("Invalid holder data"), _("The holder email is invalid."))
        address = owner["address"]
        municipi = self.pool.get("res.municipi").browse(
            cursor, uid, address["city_id"], context=context
        )
        if municipi.state.id != address["state_id"]:
            raise osv.except_osv(_("Invalid holder data"), _(
                "The holder municipality does not belong to the selected province."))
        www_obj = self.pool.get("som.holder.change.www")
        # A previous validation error is not an active web request. Before
        # reopening it, serialize with web creation and reject a newer request.
        cursor.execute(
            "SELECT id FROM giscedata_polissa WHERE id = %s FOR UPDATE",
            (request.polissa_id.id,),
        )
        if self.search(cursor, uid, [
            ("polissa_id", "=", request.polissa_id.id), ("id", "!=", request.id),
            ("state", "in", ("received", "preparing", "awaiting_payment",
                             "awaiting_signature", "queued")),
        ], limit=1, context=context):
            raise osv.except_osv(_("Invalid holder data"), _(
                "There is already an active holder change request for this CUPS."))
        if www_obj._is_inactive_holder(cursor, uid, owner["vat"], context=context):
            raise osv.except_osv(_("Invalid holder data"), _("The new holder is inactive."))
        if holder_change_validation.normalize_vat(owner["vat"]) == (
            holder_change_validation.normalize_vat(request.polissa_id.titular.vat)
        ):
            raise osv.except_osv(_("Invalid holder data"), _(
                "The new holder must differ from the current holder."))
        error = www_obj._check_contract_modifiable(
            cursor, uid, request.polissa_id.id, context=context
        )
        if error:
            raise osv.except_osv(_("Invalid holder data"), error["error"])

    def regenerate_documents(self, cursor, uid, ids, context=None):
        request_id = self._one_id(ids)
        with self._document_preparation_lock(cursor, request_id):
            self._lock_requests(cursor, [request_id])
            request = self.browse(cursor, uid, request_id, context=context)
            self._check_holder_editable(request, allow_preparing=True)
            self._validate_holder_for_documents(cursor, uid, request, context=context)
            try:
                self._prepare_documents(cursor, uid, request_id, context=context)
            except Exception as error:
                logger.exception("Document regeneration failed for request %s", request_id)
                cursor.rollback()
                super(SomHolderChangeRequest, self).write(cursor, uid, [request_id], {
                    "state": "validation_error", "error_code": "SIMULATION_ERROR",
                    "error_message": str(error), "documents_pending": True,
                }, context=context)
        return True

    def cancel_signature_for_correction(self, cursor, uid, ids, context=None):
        request_id = self._one_id(ids)
        self._lock_requests(cursor, [request_id])
        request = self.browse(cursor, uid, request_id, context=context)
        if request.state != "awaiting_signature":
            raise osv.except_osv(_("Holder data locked"), _(
                "Only a request awaiting signature can be reopened for correction."))
        signature = request.signature_process_id
        if not signature:
            return True
        process_obj = self.pool.get("giscedata.signatura.process")
        # Same lock order as signing: request, then signature process.
        cursor.execute(
            "SELECT id FROM giscedata_signatura_process WHERE id = %s FOR UPDATE",
            (signature.id,),
        )
        if signature.signature_id and signature.status not in (
            "completed", "canceled", "declined", "expired", "error",
        ):
            process_obj.update(cursor, uid, [signature.id], context=context)
            signature = process_obj.browse(cursor, uid, signature.id, context=context)
        if signature.status == "completed":
            raise osv.except_osv(_("Holder data locked"), _(
                "Signed documents cannot be reopened for correction."))
        if signature.signature_id and signature.status not in (
            "canceled", "declined", "expired", "error",
        ):
            process_obj.cancel(cursor, uid, [signature.id], context=context)
            signature = process_obj.browse(cursor, uid, signature.id, context=context)
            if signature.status != "canceled":
                raise osv.except_osv(_("Holder data locked"), _(
                    "The signature could not be canceled. Holder data remains locked."))
        super(SomHolderChangeRequest, self).write(cursor, uid, [request_id], {
            "signature_process_id": False, "documents_pending": True,
            "contract_pdf": False, "mandate_pdf": False, "report_snapshot": False,
        }, context=context)
        return True

    def prepare_signature(self, cursor, uid, ids, context=None):
        request = self.browse(cursor, uid, self._one_id(ids), context=context)
        self._check_current_documents(request)
        self.pool.get("som.holder.change.www").sign_request(
            cursor, uid, request.id, request.cups, context=context
        )
        return True

    def _prepare_documents(self, cursor, uid, request_id, context=None):
        # The simulation uses a separate cursor. Persist a busy state before
        # committing so neither initial preparation nor regeneration races edits.
        super(SomHolderChangeRequest, self).write(cursor, uid, [request_id], {
            "state": "preparing", "documents_pending": True,
            "contract_pdf": False, "mandate_pdf": False, "report_snapshot": False,
        }, context=context)
        self._reserve_references(cursor, uid, request_id, context=context)
        cursor.commit()
        reports = self._simulate_holder_change(cursor, uid, request_id, context=context)
        request = self.browse(cursor, uid, request_id, context=context)
        if self._payment_method(request) == "tpv" and request.creditcard_token:
            reports.update(holder_change_reports.render_snapshot(
                reports["report_snapshot"], request.creditcard_masked_number, context=context
            ))
        state = "awaiting_payment" if (
            self._payment_method(request) == "tpv" and not request.creditcard_token
        ) else "awaiting_signature"
        super(SomHolderChangeRequest, self).write(
            cursor, uid, [request_id],
            dict(reports, state=state, error_code=False, error_message=False,
                 documents_pending=False), context=context,
        )
        return True

    def regenerate_and_send_signature(self, cursor, uid, ids, context=None):
        request_id = self._one_id(ids)
        # Regeneration and provider startup commit independently. Keep this
        # separate transaction open so a double-click cannot run both flows.
        with pooler.get_db(cursor.dbname).cursor() as action_cursor:
            action_cursor.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext(%s), %s)",
                ("som.holder.change.regenerate_and_send", request_id),
            )
            if not action_cursor.fetchone()[0]:
                raise osv.except_osv(_("Request busy"), _(
                    "The documents are already being regenerated and sent for signing."))
            self._lock_requests(cursor, [request_id])
            request = self.browse(cursor, uid, request_id, context=context)
            self._check_holder_editable(request)
            if self._payment_method(request) == "tpv" and not request.creditcard_token:
                raise osv.except_osv(_("Payment required"), _(
                    "Complete the card payment before regenerating and sending for signature."))
            self.regenerate_documents(cursor, uid, [request_id], context=context)
            request = self.browse(cursor, uid, request_id, context=context)
            # Regeneration records rendering failures instead of raising. Let
            # the form show that error, without starting a signature or email.
            if request.documents_pending:
                return True
            if request.state != "awaiting_signature" or not request.contract_pdf:
                raise osv.except_osv(_("Signature error"), _(
                    "The request is not ready for signing."))
            # Signature registration reads the PDFs through its own cursor.
            cursor.commit()
            self.prepare_signature(cursor, uid, [request_id], context=context)
            self.send_sign_email(cursor, uid, [request_id], context=context)
        return True

    @contextmanager
    def _document_preparation_lock(self, cursor, request_id):
        # The primary cursor commits before simulation. Separate ownership
        # survives that commit, but disappears automatically if the worker dies.
        # Acquire before row locks, then re-read the state under the row lock.
        with pooler.get_db(cursor.dbname).cursor() as preparation_cursor:
            preparation_cursor.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext(%s), %s)",
                ("som.holder.change.prepare_documents", request_id),
            )
            if not preparation_cursor.fetchone()[0]:
                raise osv.except_osv(_("Request busy"), _(
                    "The request documents are already being prepared. Try again when it finishes."
                ))
            yield

    _columns = {
        "create_date": fields.datetime("Creation date", readonly=True),
        "polissa_id": fields.many2one(
            "giscedata.polissa",
            "Contract",
            required=True,
            readonly=True,
            ondelete="restrict",
        ),
        "cups": fields.char(
            "CUPS", size=22, required=True, readonly=True, select=True
        ),
        "owner_change_type": fields.selection(
            [("T", "Transfer"), ("S", "Subrogation")],
            "Holder change type",
            required=True,
            readonly=True,
        ),
        "payload": fields.json("Request payload", required=True, readonly=True),
        "contract_number": fields.char("Reserved contract number", size=64, readonly=True),
        "mandate_number": fields.char("Reserved mandate number", size=64, readonly=True),
        "contract_pdf": fields.binary("Simulated contract", readonly=True),
        "report_snapshot": fields.json("Prepared card reports", readonly=True),
        "mandate_pdf": fields.binary("Simulated mandate", readonly=True),
        "creditcard_token": fields.char("Card token", size=256, readonly=True),
        "creditcard_masked_number": fields.char("Masked card number", size=32, readonly=True),
        "creditcard_expiry_date": fields.char("Card expiry date", size=16, readonly=True),
        "creditcard_cof_txnid": fields.char("Card COF transaction", size=128, readonly=True),
        "state": fields.selection(
            REQUEST_STATES, "State", required=True, readonly=True, select=True
        ),
        "signature_process_id": fields.many2one(
            "giscedata.signatura.process",
            "Signature process",
            readonly=True,
            ondelete="restrict",
        ),
        "new_member_partner_id": fields.many2one(
            "res.partner", "New member", readonly=True
        ),
        "owner_notification_sent": fields.boolean("Owner notification sent", readonly=True),
        "old_owner_notification_sent": fields.boolean("Payer notification sent", readonly=True),
        "member_notification_sent": fields.boolean("Member notification sent", readonly=True),
        "switching_id": fields.many2one(
            "giscedata.switching",
            "M1 case",
            readonly=True,
            ondelete="restrict",
        ),
        "result_polissa_id": fields.many2one(
            "giscedata.polissa",
            "Result contract",
            readonly=True,
            ondelete="restrict",
        ),
        "attempt_count": fields.integer("Execution attempts", readonly=True),
        "last_attempt_at": fields.datetime("Last attempt", readonly=True),
        "error_code": fields.char("Error code", size=64, readonly=True),
        "error_message": fields.text("Error message", readonly=True),
    }
    _columns.update(holder_change_holder.columns())

    _defaults = {
        "state": lambda *args: "received",
        "attempt_count": lambda *args: 0,
    }

    _order = "id desc"


SomHolderChangeRequest()
