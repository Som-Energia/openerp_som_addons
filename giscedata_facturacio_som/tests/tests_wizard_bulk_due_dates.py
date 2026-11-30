# -*- coding: utf-8 -*-
from __future__ import absolute_import
from datetime import date, timedelta
import json
from uuid import uuid4

from destral import testing
import netsvc
import mock
import psycopg2
from osv import osv
from osv.orm import orm_memory
from six import text_type


ID_INEXISTENT = 2147483647


class TestWizardBulkDueDates(testing.OOTestCaseWithCursor):
    def test_only_parent_model_and_ordinary_date_api_remain(self):
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        self.assertNotIn("line_ids", wizard._columns)
        self.assertIsNone(self.openerp.pool.get("wizard.modificar.data.venc.bulk.line"))
        ids, context = self._selection()
        wizard_id = wizard.create(self.cursor, self.uid, {
            "slot_01_nova_data": "2030-01-01",
        }, context=context)
        wizard.write(self.cursor, self.uid, [wizard_id], {"slot_01_nova_data": None})
        self.assertFalse(wizard.browse(self.cursor, self.uid, wizard_id).slot_01_nova_data)
        before = self._persisted_accounting_graph()
        self.assertIs(wizard.modificar(self.cursor, self.uid, [wizard_id]), True)
        self.assertEqual(self._persisted_accounting_graph(), before)
        self._assert_summary(wizard_id, len(ids), 0, [
            (factura_id, "Sense data nova") for factura_id in ids
        ])

    def _prepare_open_invoices(self, count=2, second_journal_id=None):
        cursor, uid = self.cursor, self.uid
        pool = self.openerp.pool
        imd_obj = pool.get("ir.model.data")
        factura_obj = pool.get("giscedata.facturacio.factura")
        invoice_obj = pool.get("account.invoice")
        line_obj = pool.get("account.invoice.line")
        fiscalyear_obj = pool.get("account.fiscalyear")
        period_obj = pool.get("account.period")

        def reference(module, name):
            return imd_obj.get_object_reference(cursor, uid, module, name)[1]

        factura_ids = [
            reference("giscedata_facturacio", "factura_0001"),
            reference("giscedata_facturacio", "factura_0002"),
        ]
        while len(factura_ids) < count:
            factura_ids.append(factura_obj.copy(cursor, uid, factura_ids[0]))
        if second_journal_id is not None:
            factura_obj.write(
                cursor, uid, [factura_ids[1]], {"journal_id": second_journal_id}
            )
        facturas = factura_obj.browse(cursor, uid, factura_ids)
        self.assertEqual(facturas[0].polissa_id.id, facturas[1].polissa_id.id)
        if second_journal_id is None:
            self.assertEqual(facturas[0].journal_id.id, facturas[1].journal_id.id)
        else:
            self.assertEqual(facturas[1].journal_id.id, second_journal_id)
        original_journal_ids = [factura.journal_id.id for factura in facturas]
        invoice_ids = [factura.invoice_id.id for factura in facturas]
        self.assertNotEqual(invoice_ids[0], invoice_ids[1])

        # Posting and postponement defaults both need a current fiscal year.
        year = date.today().year
        invoice_date = date(year, 1, 15)
        date_invoice = invoice_date.isoformat()
        fiscalyear_ids = fiscalyear_obj.search(cursor, uid, [
            ("date_start", "<=", date(year, 1, 1).isoformat()),
            ("date_stop", ">=", date(year, 12, 31).isoformat()),
        ])
        if not fiscalyear_ids:
            fiscalyear_id = fiscalyear_obj.create(cursor, uid, {
                "name": "Bulk due dates {}".format(year),
                "code": str(year),
                "date_start": date(year, 1, 1).isoformat(),
                "date_stop": date(year, 12, 31).isoformat(),
                "company_id": facturas[0].company_id.id,
            })
            fiscalyear_obj.create_period(cursor, uid, [fiscalyear_id])
        period_ids = period_obj.search(cursor, uid, [
            ("date_start", "<=", date_invoice),
            ("date_stop", ">=", date_invoice),
            ("state", "=", "draft"),
        ])
        self.assertTrue(period_ids, "Fixture requires an open accounting period")
        # Demo monthly periods are marked special; normalize only our period.
        period_obj.write(cursor, uid, [period_ids[0]], {"special": False})
        period = period_obj.browse(cursor, uid, period_ids[0])
        self.assertFalse(period.special)
        self.assertEqual(period.state, "draft")

        payment_term_id = pool.get("account.payment.term").create(cursor, uid, {
            "name": "Bulk due dates: 30 days",
            "line_ids": [(0, 0, {
                "name": "Balance in 30 days",
                "value": "balance",
                "days": 30,
                "days2": 0,
            })],
        })
        product = pool.get("product.product").browse(
            cursor, uid, reference("product", "product_product_pc1")
        )
        income_account_id = product.categ_id.property_account_income_categ.id
        self.assertTrue(income_account_id)
        original_due_date = (invoice_date + timedelta(days=30)).isoformat()
        # Keep explicit fixture dates instead of the configured posting date.
        pool.get("res.config").set(cursor, uid, "fact_change_date_out_acc_inv", "0")
        residuals = []
        for invoice_id in invoice_ids:
            invoice_obj.write(cursor, uid, [invoice_id], {
                "date_invoice": date_invoice,
                "period_id": period_ids[0],
                "payment_term": payment_term_id,
                "date_due": original_due_date,
            })
            # Retain demo lines, supplying the accounting data posting needs.
            invoice = invoice_obj.browse(cursor, uid, invoice_id)
            self.assertEqual(invoice.state, "draft")
            self.assertTrue(invoice.invoice_line)
            line_obj.write(cursor, uid, [line.id for line in invoice.invoice_line], {
                "account_id": income_account_id,
                "quantity": 1,
                "price_unit": 450,
            })
            netsvc.LocalService("workflow").trg_validate(
                uid, "account.invoice", invoice_id, "invoice_open", cursor
            )
            invoice = invoice_obj.browse(cursor, uid, invoice_id)
            self.assertEqual(invoice.state, "open")
            self.assertEqual(invoice.date_invoice, date_invoice)
            self.assertFalse(invoice.reconciled)
            self.assertGreater(invoice.residual, 0)
            self.assertEqual(invoice.residual, invoice.amount_total)
            self.assertEqual(invoice.date_due, original_due_date)
            payment_line_ids = invoice.move_line_id_payment_get()
            self.assertEqual(len(payment_line_ids), 1)
            payment_line = pool.get("account.move.line").browse(
                cursor, uid, payment_line_ids[0]
            )
            self.assertEqual(payment_line.account_id.type, "receivable")
            self.assertFalse(payment_line.reconcile_id)
            self.assertFalse(payment_line.reconcile_partial_id)
            residuals.append(invoice.residual)

        # All real-accounting preconditions must pass before feature lookup.
        facturas = factura_obj.browse(cursor, uid, factura_ids)
        self.assertEqual(facturas[0].polissa_id.id, facturas[1].polissa_id.id)
        self.assertEqual(
            [factura.journal_id.id for factura in facturas], original_journal_ids
        )
        return factura_ids, invoice_ids, original_journal_ids, residuals, invoice_date

    def _assert_individual_due_dates(
        self, offsets, reverse=False, without_context=False, toolbar_context=False
    ):
        cursor, uid = self.cursor, self.uid
        pool = self.openerp.pool
        factura_ids, invoice_ids, original_journal_ids, residuals, invoice_date = (
            self._prepare_open_invoices()
        )
        invoice_obj = pool.get("account.invoice")
        requested_dates = [
            (invoice_date + timedelta(days=offset)).isoformat() for offset in offsets
        ]
        context = {
            "active_model": "giscedata.facturacio.factura",
            "active_ids": factura_ids,
        }
        if toolbar_context:
            context.pop("active_model")
            context["active_id"] = factura_ids[0]
        if reverse:
            context["active_ids"] = list(reversed(factura_ids))
        wizard_obj = pool.get("wizard.modificar.data.venc.bulk")
        values = self._date_values(factura_ids, requested_dates)
        values["journal_id"] = original_journal_ids[0]
        wizard_id = wizard_obj.create(cursor, uid, values, context=context)
        if toolbar_context:
            before = self._persisted_accounting_graph()
            for invalid in [
                dict(context, active_ids=factura_ids[:1]),
                dict(context, active_model="account.invoice"),
            ]:
                with self.assertRaises(osv.except_osv):
                    wizard_obj.modificar(cursor, uid, [wizard_id], context=invalid)
                self.assertEqual(self._persisted_accounting_graph(), before)
        self.assertIs(
            wizard_obj.modificar(
                cursor, uid, [wizard_id], context=None if without_context else context
            ), True
        )

        actual_dates = []
        for index, invoice_id in enumerate(invoice_ids):
            invoice = invoice_obj.browse(cursor, uid, invoice_id)
            actual_dates.append(invoice.date_due)
            self.assertEqual(invoice.date_due, requested_dates[index])
            self.assertEqual(invoice.journal_id.id, original_journal_ids[index])
            self.assertEqual(invoice.state, "open")
            self.assertFalse(invoice.reconciled)
            self.assertEqual(invoice.residual, residuals[index])
            receivable_lines = [
                line for line in invoice.move_id.line_id
                if line.account_id.id == invoice.account_id.id
            ]
            self.assertEqual(len(receivable_lines), 1)
            self.assertEqual(receivable_lines[0].date_maturity, requested_dates[index])
            payment_line_ids = invoice.move_line_id_payment_get()
            self.assertEqual(len(payment_line_ids), 1)
            payment_line = pool.get("account.move.line").browse(
                cursor, uid, payment_line_ids[0]
            )
            self.assertEqual(payment_line.date_maturity, requested_dates[index])
        self.assertEqual(actual_dates, requested_dates)
        self.assertNotEqual(actual_dates[0], actual_dates[1])

    def test_modificar_applies_individual_due_dates(self):
        self._assert_individual_due_dates([60, 90])

    def test_modificar_maps_reversed_rows_to_their_invoices(self):
        self._assert_individual_due_dates([120, 45], reverse=True)

    def test_modificar_preserves_reference_draft_rejection(self):
        factura_ids, context = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        wizard_id = wizard_obj.create(
            self.cursor, self.uid, self._date_values(factura_ids), context=context
        )
        before = self._accounting_state(factura_ids)
        with self.assertRaises(osv.except_osv):
            wizard_obj.modificar(self.cursor, self.uid, [wizard_id], context=context)
        self.assertEqual(self._accounting_state(factura_ids), before)

    def _selection(self):
        imd_obj = self.openerp.pool.get("ir.model.data")
        ids = [
            imd_obj.get_object_reference(
                self.cursor, self.uid, "giscedata_facturacio", name
            )[1]
            for name in ["factura_0001", "factura_0002"]
        ]
        return ids, {"active_model": "giscedata.facturacio.factura", "active_ids": ids}

    def _facturas(self, ids):
        return self.openerp.pool.get("giscedata.facturacio.factura").browse(
            self.cursor, self.uid, ids
        )

    def _date_values(self, ids, dates=None):
        by_id = dict(zip(ids, dates if dates is not None else ["2026-04-15"] * len(ids)))
        ordered = sorted(self._facturas(ids), key=lambda source: (
            source.data_inici or "", source.data_final or "", source.id
        ))
        return dict(("slot_%02d_nova_data" % slot, by_id[source.id])
                    for slot, source in enumerate(ordered, 1))

    def _accounting_state(self, ids):
        pool = self.openerp.pool
        return (
            pool.get("giscedata.facturacio.factura").read(
                self.cursor, self.uid, ids,
                ["date_due", "state", "residual", "journal_id", "move_id"]
            ),
            pool.get("account.move").search(self.cursor, self.uid, []),
            pool.get("account.move.line").search(self.cursor, self.uid, []),
        )

    def _wizard(self, ids=None, values=None):
        factura_ids, context = self._selection()
        if ids is not None:
            context["active_ids"] = ids
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        return wizard_obj.create(
            self.cursor, self.uid, values or {}, context=context
        )

    def test_defaults_are_chronological_with_readonly_source_metadata(self):
        ids, context = self._selection()
        context["active_ids"] = list(reversed(ids))
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        defaults = wizard_obj.default_get(
            self.cursor, self.uid, list(wizard_obj._columns), context=context
        )
        facturas = self._facturas(ids)
        self.assertEqual(defaults["polissa_id"], facturas[0].polissa_id.id)
        self.assertEqual(json.loads(defaults["grid_order"]), ids)
        for slot, factura in enumerate(facturas, 1):
            for field in ["number", "data_inici", "data_final", "amount_total", "date_due"]:
                self.assertEqual(defaults["slot_%02d_%s" % (slot, field)], getattr(factura, field))
            self.assertEqual(defaults["slot_%02d_original_journal" % slot], factura.journal_id.name)
        wizard_id = self._wizard(values=self._date_values(ids))
        wizard = wizard_obj.browse(self.cursor, self.uid, wizard_id)
        self.assertEqual(len(json.loads(wizard.grid_order)), 2)
        self.assertEqual(json.loads(wizard.grid_order), ids)
        for field in [
            "number", "data_inici", "data_final", "amount_total",
            "date_due", "original_journal",
        ]:
            self.assertTrue(wizard_obj._columns["slot_01_" + field].readonly)

    def test_opening_rejects_invalid_context_and_missing_invoices(self):
        ids, context = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        before = self._accounting_state(ids)
        for invalid in [
            None, {}, {"active_model": context["active_model"], "active_ids": []},
            {"active_model": "account.invoice", "active_ids": ids},
            dict(context, active_ids=[ids[0], ids[0]]),
            dict(context, active_ids=[ids[0], ID_INEXISTENT]),
            {"active_id": ids[0]},
            {"active_id": ids[0], "active_ids": []},
            {"active_ids": [ids[0], ids[0]]},
            {"active_ids": [ids[0], ID_INEXISTENT]},
            {"active_ids": [True]}, {"active_ids": ["invalid"]},
            {"active_ids": [ids[0]], "active_model": None},
        ]:
            with self.assertRaises(osv.except_osv):
                wizard_obj.default_get(self.cursor, self.uid, ["grid_order"], context=invalid)
            with self.assertRaises(osv.except_osv):
                wizard_obj.create(self.cursor, self.uid, {}, context=invalid)
        self.assertEqual(self._accounting_state(ids), before)

    def test_opening_rejects_mixed_contracts_without_accounting(self):
        ids, context = self._selection()
        other_contract = self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_0002"
        )[1]
        self.openerp.pool.get("giscedata.facturacio.factura").write(
            self.cursor, self.uid, [ids[1]], {"polissa_id": other_contract}
        )
        self.assertNotEqual(
            self._facturas(ids)[0].polissa_id.id, self._facturas(ids)[1].polissa_id.id
        )
        before = self._accounting_state(ids)
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        with self.assertRaises(osv.except_osv):
            wizard_obj.default_get(self.cursor, self.uid, ["grid_order"], context=context)
        with self.assertRaises(osv.except_osv):
            self._wizard()
        self.assertEqual(self._accounting_state(ids), before)

    def _assert_rejected_without_accounting(self, operation, ids):
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        before = self._accounting_state(ids)
        with mock.patch.object(
            factura_obj, "defer_payment", wraps=factura_obj.defer_payment
        ) as defer:
            with self.assertRaises(osv.except_osv):
                operation()
            defer.assert_not_called()
        self.assertEqual(self._accounting_state(ids), before)

    def test_confirmation_rejects_changed_context_before_accounting(self):
        ids, context = self._selection()
        wizard_id = self._wizard(values=self._date_values(ids))
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        for invalid in [
            dict(context, active_ids=ids[:1]),
            dict(context, active_ids=[ids[0], ids[0]]),
            dict(context, active_ids=[]),
            dict(context, active_model="account.invoice"),
        ]:
            self._assert_rejected_without_accounting(
                lambda: wizard_obj.modificar(
                    self.cursor, self.uid, [wizard_id], context=invalid
                ), ids
            )

    def test_confirmation_revalidates_live_contracts(self):
        ids, context = self._selection()
        wizard_id = self._wizard(values=self._date_values(ids))
        other_contract = self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_0002"
        )[1]
        self.openerp.pool.get("giscedata.facturacio.factura").write(
            self.cursor, self.uid, [ids[1]], {"polissa_id": other_contract}
        )
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        self._assert_rejected_without_accounting(
            lambda: wizard_obj.modificar(self.cursor, self.uid, [wizard_id], context=context),
            ids
        )

    def test_confirmation_without_context_uses_protected_selection(self):
        self._assert_individual_due_dates([75, 100], reverse=True, without_context=True)

    def test_snapshot_and_slot_order_cannot_be_reassigned(self):
        ids, context = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        wizard_id = self._wizard(values=self._date_values(ids))
        for values in [
            {"selected_factura_ids": [(6, 0, ids[:1])]},
            {"polissa_id": False},
            {"grid_order": json.dumps(list(reversed(ids)))},
            {"slot_01_amount_total": 0}, {"slot_01_date_due": "2027-01-01"},
        ]:
            self._assert_rejected_without_accounting(
                lambda: wizard_obj.write(self.cursor, self.uid, [wizard_id], values), ids
            )

    def test_create_ignores_forged_snapshot_and_metadata(self):
        ids, context = self._selection()
        wizard_id = self._wizard(values={
            "polissa_id": False, "selected_factura_ids": [(6, 0, ids[:1])],
            "slot_01_number": "FORGED", "slot_01_amount_total": -999,
            "grid_order": json.dumps(list(reversed(ids))),
        })
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk").browse(
            self.cursor, self.uid, wizard_id
        )
        self.assertEqual(sorted(row.id for row in wizard.selected_factura_ids), sorted(ids))
        self.assertEqual(wizard.polissa_id.id, self._facturas(ids)[0].polissa_id.id)
        self.assertEqual(wizard.slot_01_number, self._facturas(ids)[0].number)
        self.assertEqual(wizard.slot_01_amount_total, self._facturas(ids)[0].amount_total)
        self.assertEqual(json.loads(wizard.grid_order), ids)

    def test_confirmation_rejects_missing_duplicate_or_foreign_slot_identities(self):
        ids, context = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        wizard_id = self._wizard(values=self._date_values(ids))
        original = wizard_obj.datas[wizard_id]["grid_order"]
        try:
            for invalid in [ids[:1], [ids[0], ids[0]], [ids[0], ID_INEXISTENT]]:
                wizard_obj.datas[wizard_id]["grid_order"] = json.dumps(invalid)
                self._assert_rejected_without_accounting(
                    lambda: wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), ids
                )
        finally:
            wizard_obj.datas[wizard_id]["grid_order"] = original

    def test_confirmation_rejects_deleted_source(self):
        ids, context = self._selection()
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        copied_id = factura_obj.copy(self.cursor, self.uid, ids[1])
        wizard_id = self._wizard(ids=[ids[0], copied_id])
        factura_obj.unlink(self.cursor, self.uid, [copied_id])
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        self._assert_rejected_without_accounting(
            lambda: wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), ids
        )

    def test_invoice_permissions_are_checked_at_opening_and_confirmation(self):
        ids, context = self._selection()
        wizard_id = self._wizard(values=self._date_values(ids))
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        original_check = factura_obj.check_perm
        for denied_operation in ["read", "write"]:
            before = self._accounting_state(ids)

            def check(cursor, uid, operation, **kwargs):
                if operation == denied_operation:
                    raise osv.except_osv("Access denied", "Test permission restriction")
                return original_check(cursor, uid, operation, **kwargs)
            with mock.patch.object(factura_obj, "check_perm", side_effect=check) as guard:
                with mock.patch.object(factura_obj, "defer_payment") as defer:
                    with self.assertRaises(osv.except_osv):
                        wizard_obj.default_get(
                            self.cursor, self.uid, ["grid_order"], context=context
                        )
                    with self.assertRaises(osv.except_osv):
                        wizard_obj.modificar(self.cursor, self.uid, [wizard_id])
                    defer.assert_not_called()
                self.assertTrue(guard.called)
            self.assertEqual(self._accounting_state(ids), before)

    def test_twelve_invoices_are_processed_with_ordinary_parent_dates(self):
        # The approved hard-12 cap replaces the former >14 acceptance scenario.
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices(count=12)
        self.assertEqual(len(ids), 12)
        self.assertEqual(len(set(ids)), 12)
        dates = [(invoice_date + timedelta(days=60 + index)).isoformat() for index in range(12)]
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        opening = wizard_obj.default_get(
            self.cursor, self.uid, ["grid_order"], context={"active_ids": ids}
        )
        ordered_ids = json.loads(opening["grid_order"])
        values = dict(("slot_%02d_nova_data" % (index + 1), dates[ids.index(factura_id)])
                      for index, factura_id in enumerate(ordered_ids))
        values["journal_id"] = journals[0]
        wizard_id = self._wizard(ids=ids, values=values)
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        self.assertEqual(
            len(json.loads(wizard_obj.browse(self.cursor, self.uid, wizard_id).grid_order)), 12
        )
        self.assertIs(wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), True)
        for index, factura in enumerate(self._facturas(ids)):
            self.assertEqual(factura.date_due, dates[index])
            self.assertEqual(factura.state, "open")
            self.assertEqual(factura.residual, residuals[index])
            self.assertEqual(factura.journal_id.id, journals[index])

    def test_record_visibility_is_rechecked_before_accounting(self):
        ids, context = self._selection()
        wizard_id = self._wizard(values=self._date_values(ids))
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        with mock.patch.object(factura_obj, "search", return_value=ids[:1]):
            self._assert_rejected_without_accounting(
                lambda: wizard_obj.default_get(
                    self.cursor, self.uid, ["grid_order"], context=context
                ), ids
            )
            self._assert_rejected_without_accounting(
                lambda: wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), ids
            )

    def test_editing_dates_through_parent_preserves_selection(self):
        ids, context = self._selection()
        wizard_id = self._wizard()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        wizard_obj.write(self.cursor, self.uid, [wizard_id], {
            "slot_01_nova_data": "2026-08-15",
        })
        wizard = wizard_obj.browse(self.cursor, self.uid, wizard_id)
        self.assertEqual(wizard.slot_01_nova_data, "2026-08-15")
        self.assertEqual(json.loads(wizard.grid_order), ids)
        other_wizard_id = self._wizard()
        self.assertFalse(wizard_obj.browse(
            self.cursor, self.uid, other_wizard_id
        ).slot_01_nova_data)

    def test_defaults_sort_by_billing_dates_then_id(self):
        ids, context = self._selection()
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        factura_obj.write(self.cursor, self.uid, [ids[0]], {
            "data_inici": "2016-05-01", "data_final": "2016-05-31",
        })
        rows = wizard_obj.default_get(
            self.cursor, self.uid, ["grid_order"], context=context
        )["grid_order"]
        self.assertEqual(json.loads(rows), list(reversed(ids)))
        factura_obj.write(self.cursor, self.uid, ids, {
            "data_inici": "2016-05-01", "data_final": "2016-05-31",
        })
        rows = wizard_obj.default_get(
            self.cursor, self.uid, ["grid_order"],
            context=dict(context, active_ids=list(reversed(ids)))
        )["grid_order"]
        self.assertEqual(json.loads(rows), sorted(ids))

    def test_confirmation_rejects_even_unanimous_contract_reassignment(self):
        ids, context = self._selection()
        wizard_id = self._wizard()
        other_contract = self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_0002"
        )[1]
        self.openerp.pool.get("giscedata.facturacio.factura").write(
            self.cursor, self.uid, ids, {"polissa_id": other_contract}
        )
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        self._assert_rejected_without_accounting(
            lambda: wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), ids
        )

    def _assert_native_cleanup_allows_creation(self, automatic):
        ids, context = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        old_wizards = set(wizard_obj.datas)
        check_id = wizard_obj.check_id
        before = self._accounting_state(ids)
        try:
            expired_id = self._wizard()
            wizard_obj.datas[expired_id]["internal.date_access"] = 0
            if automatic:
                wizard_obj.check_id = wizard_obj._check_time - 1
            else:
                # Cleanup is global to the pool, not private to the calling user.
                wizard_obj.vaccum(self.cursor, self.uid + 1, force_vacuum=True)
            live_id = self._wizard()
            live = wizard_obj.browse(self.cursor, self.uid, live_id)
            self.assertEqual(json.loads(live.grid_order), ids)
            self.assertEqual(live.selected_count, 2)
            self.assertNotIn(expired_id, wizard_obj.datas)
            self.assertEqual(self._accounting_state(ids), before)
        finally:
            # SQL rollback cannot clean memory rows; discard only this test's rows.
            orm_memory.unlink(
                wizard_obj, self.cursor, self.uid, list(set(wizard_obj.datas) - old_wizards)
            )
            wizard_obj.check_id = check_id

    def test_native_vacuum_cleans_other_users_expired_parents(self):
        self._assert_native_cleanup_allows_creation(automatic=False)

    def test_create_vacuums_expired_parents(self):
        self._assert_native_cleanup_allows_creation(automatic=True)

    def test_independent_parent_dates_do_not_depend_on_reading_user(self):
        ids, context = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        old_wizards = set(wizard_obj.datas)
        try:
            first_id, second_id = self._wizard(), self._wizard()
            first, second = wizard_obj.browse(self.cursor, self.uid + 1, [first_id, second_id])
            self.assertNotEqual(first.id, second.id)
            self.assertEqual(json.loads(first.grid_order), ids)
            self.assertEqual(json.loads(second.grid_order), ids)
            wizard_obj.write(self.cursor, self.uid, [first_id], {"slot_01_nova_data": "2026-09-01"})
            self.assertEqual(wizard_obj.browse(
                self.cursor, self.uid, first_id
            ).slot_01_nova_data, "2026-09-01")
            second = wizard_obj.browse(self.cursor, self.uid, second_id)
            self.assertFalse(second.slot_01_nova_data)
        finally:
            orm_memory.unlink(
                wizard_obj, self.cursor, self.uid, list(set(wizard_obj.datas) - old_wizards)
            )

    def _skipped_accounting_state(self, ids):
        pool = self.openerp.pool
        facturas = self._facturas(ids)
        invoice_ids = [factura.invoice_id.id for factura in facturas]
        move_ids = set()
        for factura in facturas:
            if factura.move_id:
                move_ids.add(factura.move_id.id)
            move_ids.update(line.move_id.id for line in factura.payment_ids)
        line_obj = pool.get("account.move.line")
        line_ids = line_obj.search(self.cursor, self.uid, [("move_id", "in", list(move_ids))])
        lines = line_obj.read(self.cursor, self.uid, line_ids, [
            "move_id", "account_id", "partner_id", "journal_id", "debit", "credit",
            "date", "date_maturity", "reconcile_id", "reconcile_partial_id",
        ])
        reconcile_ids = set(
            line[field][0] for line in lines
            for field in ["reconcile_id", "reconcile_partial_id"] if line[field]
        )
        return (
            pool.get("account.invoice").read(self.cursor, self.uid, invoice_ids, [
                "date_due", "state", "residual", "reconciled",
                "journal_id", "move_id", "payment_ids",
            ]),
            pool.get("account.move").read(self.cursor, self.uid, sorted(move_ids), [
                "name", "journal_id", "date", "state", "line_id",
            ]),
            lines,
            pool.get("account.move.reconcile").read(self.cursor, self.uid, sorted(reconcile_ids), [
                "name", "line_id", "line_partial_ids",
            ]),
        )

    def _assert_summary(self, wizard_id, selected, updated, skipped):
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk").browse(
            self.cursor, self.uid, wizard_id
        )
        self.assertEqual(wizard.state, "end")
        self.assertEqual(wizard.selected_count, selected)
        self.assertEqual(wizard.updated_count, updated)
        self.assertEqual(wizard.unchanged_count, len(skipped))
        self.assertIn("Seleccionades: {}".format(selected), wizard.info)
        self.assertIn("actualitzades: {}".format(updated), wizard.info)
        self.assertIn("sense canvis: {}".format(len(skipped)), wizard.info)
        for factura_id, reason in skipped:
            factura = self._facturas([factura_id])[0]
            identifier = factura.number or str(factura.id)
            self.assertIn("{}: {}".format(identifier, reason), wizard.info)

    def test_mixed_changed_blank_and_equal_dates_report_only_real_changes(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices(count=3)
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        ids[1] = factura_obj.copy(self.cursor, self.uid, ids[1])
        self.assertEqual(self._facturas(ids)[1].state, "draft")
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        new_date = (invoice_date + timedelta(days=85)).isoformat()
        equal_date = self._facturas(ids)[2].date_due
        wizard_id = self._wizard(ids=ids, values=dict(
            self._date_values(ids, [new_date, False, equal_date]), journal_id=journals[0]
        ))
        before = self._skipped_accounting_state(ids[1:])
        with mock.patch.object(
            factura_obj, "defer_payment", wraps=factura_obj.defer_payment
        ) as defer:
            self.assertIs(wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), True)
            self.assertEqual(defer.call_count, 1)
            self.assertEqual(defer.call_args[0][2:], (ids[0], journals[0], new_date))
        self.assertEqual(self._skipped_accounting_state(ids[1:]), before)
        changed = self._facturas(ids)[0]
        self.assertEqual(changed.date_due, new_date)
        self.assertEqual(changed.state, "open")
        self.assertFalse(changed.reconciled)
        self.assertEqual(changed.residual, residuals[0])
        self.assertEqual(changed.journal_id.id, journals[0])
        payment_line_ids = changed.invoice_id.move_line_id_payment_get()
        self.assertEqual(len(payment_line_ids), 1)
        payment_line = self.openerp.pool.get("account.move.line").browse(
            self.cursor, self.uid, payment_line_ids[0]
        )
        self.assertEqual(payment_line.date_maturity, new_date)
        self.assertTrue(payment_line.reconcile_partial_id)
        self._assert_summary(wizard_id, 3, 1, [
            (ids[1], "Sense data nova"), (ids[2], "La data nova coincideix amb l'actual"),
        ])

    def _assert_all_skipped(self, wizard_id, ids, reasons):
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        reconcile_obj = self.openerp.pool.get("account.move.reconcile")
        before = self._accounting_state(ids), self._skipped_accounting_state(ids)
        reconcile_ids = reconcile_obj.search(self.cursor, self.uid, [])
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        self.assertFalse(wizard_obj.browse(self.cursor, self.uid, wizard_id).journal_id)
        with mock.patch.object(
            factura_obj, "defer_payment", wraps=factura_obj.defer_payment
        ) as defer:
            self.assertIs(wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), True)
            defer.assert_not_called()
        self.assertEqual((self._accounting_state(ids), self._skipped_accounting_state(ids)), before)
        self.assertEqual(reconcile_obj.search(self.cursor, self.uid, []), reconcile_ids)
        self._assert_summary(wizard_id, len(ids), 0, list(zip(ids, reasons)))
        self.assertIn(
            "No hi ha canvis per aplicar.", wizard_obj.browse(self.cursor, self.uid, wizard_id).info
        )

    def test_all_blank_draft_rows_skip_reference_eligibility_without_journal(self):
        ids, context = self._selection()
        self.assertEqual([factura.state for factura in self._facturas(ids)], ["draft", "draft"])
        self._assert_all_skipped(
            self._wizard(values={"journal_id": False}), ids, ["Sense data nova"] * 2
        )

    def test_all_equal_posted_rows_are_unchanged_without_journal(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        wizard_id = self._wizard(values=dict(
            self._date_values(ids, [factura.date_due for factura in self._facturas(ids)]),
            journal_id=False
        ))
        self._assert_all_skipped(wizard_id, ids, ["La data nova coincideix amb l'actual"] * 2)

    def _assert_confirmation_uses_current_due_date(self, matches_current):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        original_date = self._facturas(ids)[0].date_due
        external_date = (invoice_date + timedelta(days=95)).isoformat()
        requested_date = external_date if matches_current else original_date
        wizard_id = self._wizard(values=dict(
            self._date_values(ids, [requested_date, False]), journal_id=journals[0]
        ))
        factura_obj.defer_payment(self.cursor, self.uid, ids[0], journals[0], external_date)
        self.assertEqual(self._facturas(ids)[0].date_due, external_date)
        displayed_date = wizard_obj.browse(self.cursor, self.uid, wizard_id).slot_01_date_due
        self.assertEqual(displayed_date, original_date)
        self.assertNotEqual(displayed_date, external_date)
        if matches_current:
            # This fixture now has real postponement/reconciliation history to preserve.
            self.assertTrue(self._skipped_accounting_state(ids)[3])
            wizard_obj.write(self.cursor, self.uid, [wizard_id], {"journal_id": False})
            self._assert_all_skipped(wizard_id, ids, [
                "La data nova coincideix amb l'actual", "Sense data nova",
            ])
        else:
            before = self._skipped_accounting_state(ids[1:])
            with mock.patch.object(
                factura_obj, "defer_payment", wraps=factura_obj.defer_payment
            ) as defer:
                self.assertIs(wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), True)
                self.assertEqual(defer.call_count, 1)
                self.assertEqual(defer.call_args[0][2:], (ids[0], journals[0], original_date))
            self.assertEqual(self._skipped_accounting_state(ids[1:]), before)
            factura = self._facturas(ids)[0]
            self.assertEqual(factura.date_due, original_date)
            self.assertEqual(factura.residual, residuals[0])
            self.assertEqual(factura.state, "open")
            self.assertEqual(factura.journal_id.id, journals[0])
            self._assert_summary(wizard_id, 2, 1, [(ids[1], "Sense data nova")])

    def test_requested_date_equal_to_new_current_date_is_skipped(self):
        self._assert_confirmation_uses_current_due_date(matches_current=True)

    def test_requested_date_equal_only_to_displayed_date_is_processed(self):
        self._assert_confirmation_uses_current_due_date(matches_current=False)

    def test_later_invoice_or_wizard_failure_never_publishes_success(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        new_date = (invoice_date + timedelta(days=80)).isoformat()
        real_defer = factura_obj.defer_payment
        summary_fields = ["state", "info", "selected_count", "updated_count", "unchanged_count"]
        for split_wizards in [False, True]:
            groups = [[ids[0]], [ids[1]]] if split_wizards else [ids]
            wizard_ids = [
                self._wizard(ids=group, values=dict(
                    self._date_values(group, [new_date] * len(group)), journal_id=journals[0]
                ))
                for group in groups
            ]
            before = wizard_obj.read(self.cursor, self.uid, wizard_ids, summary_fields)

            def fail_later(cursor, uid, factura_id, journal_id, due_date, context=None):
                if factura_id == ids[0]:
                    return real_defer(
                        cursor, uid, factura_id, journal_id, due_date, context=context
                    )
                self.assertEqual(self._facturas(ids)[0].date_due, new_date)
                self.assertEqual(
                    wizard_obj.read(self.cursor, self.uid, wizard_ids, summary_fields), before
                )
                raise osv.except_osv("Test failure", "Later requested invoice failed")
            with mock.patch.object(factura_obj, "defer_payment", side_effect=fail_later) as defer:
                with self.assertRaises(osv.except_osv):
                    wizard_obj.modificar(self.cursor, self.uid, wizard_ids)
                self.assertEqual(defer.call_count, 2)
            self.assertEqual(
                wizard_obj.read(self.cursor, self.uid, wizard_ids, summary_fields), before
            )

    def test_summary_write_failure_does_not_leave_provisional_memory_success(self):
        ids, context = self._selection()
        wizard_ids = [self._wizard(ids=[item]) for item in ids]
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        fields = ["state", "info", "selected_count", "updated_count", "unchanged_count"]
        before = wizard_obj.read(self.cursor, self.uid, wizard_ids, fields)
        real_write = wizard_obj.write

        def fail_second_summary(cursor, uid, ids_to_write, values, context=None):
            if ids_to_write == [wizard_ids[1]]:
                raise osv.except_osv("Test failure", "Summary publication failed")
            return real_write(cursor, uid, ids_to_write, values, context=context)
        with mock.patch.object(wizard_obj, "write", side_effect=fail_second_summary):
            with mock.patch.object(
                factura_obj, "defer_payment", wraps=factura_obj.defer_payment
            ) as defer:
                with self.assertRaises(osv.except_osv):
                    wizard_obj.modificar(self.cursor, self.uid, wizard_ids)
                defer.assert_not_called()
        self.assertEqual(wizard_obj.read(self.cursor, self.uid, wizard_ids, fields), before)

    def _bank_journal_id(self):
        return self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor, self.uid, "account", "bank_journal"
        )[1]

    def test_journal_defaults_require_unanimity_and_preserve_explicit_choices(self):
        ids, context = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        source_journal = self._facturas(ids)[0].journal_id.id
        alternate_journal = self._bank_journal_id()
        self.assertNotEqual(source_journal, alternate_journal)
        for mixed in [False, True]:
            if mixed:
                factura_obj.write(
                    self.cursor, self.uid, [ids[1]], {"journal_id": alternate_journal}
                )
            expected = False if mixed else source_journal
            defaults = wizard_obj.default_get(
                self.cursor, self.uid, ["journal_id", "use_original_journal"], context=context
            )
            self.assertEqual(defaults["journal_id"], expected)
            self.assertFalse(defaults["use_original_journal"])
            wizard = wizard_obj.browse(self.cursor, self.uid, self._wizard())
            self.assertEqual(wizard.journal_id.id, expected)
            self.assertFalse(wizard.use_original_journal)
            for chosen in [alternate_journal, False]:
                explicit = wizard_obj.browse(
                    self.cursor, self.uid, self._wizard(values={"journal_id": chosen})
                )
                self.assertEqual(explicit.journal_id.id, chosen)
        self.assertFalse(wizard_obj._columns["journal_id"].required)
        self.assertFalse(wizard_obj._columns["journal_id"].readonly)

    def _alternate_sales_journal(self, code="BDALT"):
        ids, context = self._selection()
        return self.openerp.pool.get("account.journal").copy(
            self.cursor, self.uid, self._facturas(ids)[0].journal_id.id,
            {"name": "Bulk due dates {}".format(code), "code": code}
        )

    def _assert_journal_mode_accounting(self, use_original, change_after_open=False):
        alternate = self._alternate_sales_journal()
        ids, invoice_ids, source_journals, residuals, invoice_date = self._prepare_open_invoices(
            second_journal_id=alternate
        )
        self.assertNotEqual(source_journals[0], source_journals[1])
        common_journal = ID_INEXISTENT if change_after_open else self._bank_journal_id()
        self.assertNotIn(common_journal, source_journals)
        dates = [(invoice_date + timedelta(days=65 + index * 20)).isoformat() for index in range(2)]
        wizard_id = self._wizard(values=dict(
            self._date_values(ids, dates),
            use_original_journal=use_original, journal_id=common_journal
        ))
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        if change_after_open:
            previous_journal = source_journals[0]
            source_journals[0] = self._alternate_sales_journal(code="BDNEW")
            factura_obj.write(self.cursor, self.uid, [ids[0]], {"journal_id": source_journals[0]})
            self.assertEqual(self._facturas(ids)[0].journal_id.id, source_journals[0])
            self.assertEqual(
                wizard_obj.browse(self.cursor, self.uid, wizard_id).slot_01_original_journal,
                self.openerp.pool.get("account.journal").browse(
                    self.cursor, self.uid, previous_journal
                ).name
            )
            self.assertNotEqual(source_journals[0], previous_journal)
        expected_journals = source_journals if use_original else [common_journal] * 2
        move_obj = self.openerp.pool.get("account.move")
        before_moves = set(move_obj.search(self.cursor, self.uid, []))
        with mock.patch.object(
            factura_obj, "defer_payment", wraps=factura_obj.defer_payment
        ) as defer:
            self.assertIs(wizard_obj.modificar(self.cursor, self.uid, [wizard_id]), True)
            self.assertEqual(defer.call_count, 2)
            self.assertEqual(
                [call[0][2:] for call in defer.call_args_list],
                [(ids[index], expected_journals[index], dates[index]) for index in range(2)]
            )
        new_moves = set(move_obj.search(self.cursor, self.uid, [])) - before_moves
        self.assertEqual(len(new_moves), 2)
        self.assertEqual(
            sorted(move.journal_id.id for move in move_obj.browse(
                self.cursor, self.uid, list(new_moves)
            )),
            sorted(expected_journals)
        )
        for index, factura in enumerate(self._facturas(ids)):
            self.assertEqual(factura.date_due, dates[index])
            self.assertEqual(factura.journal_id.id, source_journals[index])
            self.assertEqual(factura.state, "open")
            self.assertEqual(factura.residual, residuals[index])
            self.assertFalse(factura.reconciled)
            receivable_lines = [
                line for line in factura.move_id.line_id
                if line.account_id.id == factura.account_id.id
            ]
            self.assertEqual(len(receivable_lines), 1)
            self.assertEqual(receivable_lines[0].date_maturity, dates[index])
            payment_lines = factura.invoice_id.move_line_id_payment_get()
            self.assertEqual(len(payment_lines), 1)
            self.assertEqual(
                self.openerp.pool.get("account.move.line").browse(
                    self.cursor, self.uid, payment_lines[0]
                ).date_maturity, dates[index]
            )
        self._assert_summary(wizard_id, 2, 2, [])

    def test_common_override_sets_real_move_headers_not_invoice_journals(self):
        self._assert_journal_mode_accounting(use_original=False)

    def test_original_mode_uses_distinct_journals_and_ignores_common_value(self):
        self._assert_journal_mode_accounting(use_original=True)

    def test_original_mode_uses_journal_changed_since_opening(self):
        self._assert_journal_mode_accounting(use_original=True, change_after_open=True)

    def test_common_mode_validates_every_processing_journal_before_accounting(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        for missing_or_invalid in [False, ID_INEXISTENT]:
            wizard_ids = [
                self._wizard(ids=[item], values=dict(
                    self._date_values([item]),
                    journal_id=journals[0] if index == 0 else missing_or_invalid
                ))
                for index, item in enumerate(ids)
            ]
            before = self._skipped_accounting_state(ids)
            self._assert_rejected_without_accounting(
                lambda: wizard_obj.modificar(self.cursor, self.uid, wizard_ids), ids
            )
            self.assertEqual(self._skipped_accounting_state(ids), before)

    def test_all_skipped_original_mode_does_not_require_any_journal(self):
        ids, context = self._selection()
        wizard_id = self._wizard(values={
            "use_original_journal": True, "journal_id": False,
        })
        self._assert_all_skipped(wizard_id, ids, ["Sense data nova"] * 2)

    def _persisted_accounting_graph(self):
        # Full rows and global ID sets catch deleted/rewired history and leaks,
        # including audit columns. Sequences are intentionally not transactional.
        tables = [
            "giscedata_facturacio_factura", "account_invoice", "account_move",
            "account_move_line", "account_move_reconcile",
        ]
        graph = {}
        for table in tables:
            self.cursor.execute("SELECT * FROM {} ORDER BY id".format(table))
            graph[table] = self.cursor.fetchall()
        return graph

    def _assert_later_failure_restores_graph(self, sql_failure=False, split_wizards=False):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        reconcile_obj = self.openerp.pool.get("account.move.reconcile")
        previous_date = (invoice_date + timedelta(days=55)).isoformat()
        new_date = (invoice_date + timedelta(days=100)).isoformat()
        # A second postponement deletes/replaces genuine partial reconciliation
        # history; rollback must resurrect it, not merely remove new rows.
        factura_obj.defer_payment(self.cursor, self.uid, ids[0], journals[0], previous_date)
        previous_partial = set(
            line.reconcile_partial_id.id for line in self._facturas(ids)[0].payment_ids
            if line.reconcile_partial_id
        )
        self.assertTrue(previous_partial)
        groups = [[ids[0]], [ids[1]]] if split_wizards else [ids]
        wizard_ids = [
            self._wizard(ids=group, values=self._date_values(group, [new_date] * len(group)))
            for group in groups
        ]
        fields = ["state", "info", "selected_count", "updated_count", "unchanged_count"]
        summaries = wizard_obj.read(self.cursor, self.uid, wizard_ids, fields)
        before = self._persisted_accounting_graph()
        before_read = self._skipped_accounting_state(ids)
        before_moves = set(self.openerp.pool.get("account.move").search(self.cursor, self.uid, []))
        real_defer = factura_obj.defer_payment
        observed = []
        original_detail = u"Later invoice rejected: échéance invàlida"

        def fail_later(cursor, uid, factura_id, journal_id, due_date, context=None):
            self.assertIs(cursor, self.cursor)
            if factura_id == ids[0]:
                return real_defer(cursor, uid, factura_id, journal_id, due_date, context=context)
            self.assertEqual(factura_id, ids[1])
            self.assertEqual(self._facturas(ids)[0].date_due, new_date)
            self.assertNotEqual(self._persisted_accounting_graph(), before)
            new_moves = set(self.openerp.pool.get("account.move").search(cursor, uid, []))
            self.assertEqual(len(new_moves - before_moves), 1)
            self.assertFalse(previous_partial.intersection(reconcile_obj.search(cursor, uid, [])))
            self.assertEqual(wizard_obj.read(cursor, uid, wizard_ids, fields), summaries)
            observed.append(factura_id)
            if sql_failure:
                # PostgreSQL really aborts this same transaction until rollback.
                try:
                    cursor.execute("SELECT 1 / 0")
                except psycopg2.Error as sql_error:
                    with self.assertRaises(psycopg2.InternalError):
                        cursor.execute("SELECT 1")
                    raise sql_error
            raise osv.except_osv("Payment rejected", original_detail)
        with mock.patch.object(factura_obj, "defer_payment", side_effect=fail_later) as defer:
            with self.assertRaises(Exception) as failure:
                wizard_obj.modificar(self.cursor, self.uid, wizard_ids)
            self.assertEqual(defer.call_count, 2)
        self.assertEqual(observed, [ids[1]])
        # These checks run immediately, BEFORE any caller/test teardown rollback.
        self.cursor.execute("SELECT 42")
        self.assertEqual(self.cursor.fetchone()[0], 42)
        self.assertEqual(self._persisted_accounting_graph(), before)
        self.assertEqual(self._skipped_accounting_state(ids), before_read)
        self.assertEqual(wizard_obj.read(self.cursor, self.uid, wizard_ids, fields), summaries)
        self.assertEqual(self._facturas(ids)[0].date_due, previous_date)
        self.assertIsInstance(failure.exception, osv.except_osv)
        message = text_type(failure.exception)
        identifier = self._facturas(ids)[1].number or str(ids[1])
        self.assertIn(identifier, message)
        self.assertIn(u"S'ha desfet tot el lot; no s'ha modificat cap factura.", message)
        self.assertIn("division by zero" if sql_failure else original_detail, message)

    def test_later_business_failure_restores_deleted_reconciliation_history(self):
        self._assert_later_failure_restores_graph()

    def test_later_sql_failure_restores_graph_across_wizards_and_recovers_cursor(self):
        self._assert_later_failure_restores_graph(sql_failure=True, split_wizards=True)

    def test_summary_failure_after_accounting_reports_stage_and_restores_graph(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        new_date = (invoice_date + timedelta(days=85)).isoformat()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        wizard_ids = [
            self._wizard(ids=[item], values=self._date_values([item], [new_date])) for item in ids
        ]
        fields = ["state", "info", "selected_count", "updated_count", "unchanged_count"]
        before_reports = wizard_obj.read(self.cursor, self.uid, wizard_ids, fields)
        before = self._persisted_accounting_graph()
        before_read = self._skipped_accounting_state(ids)
        real_write = wizard_obj.write
        observed = []

        def fail_second_report(cursor, uid, ids_to_write, values, context=None):
            if ids_to_write == [wizard_ids[1]]:
                self.assertEqual([item.date_due for item in self._facturas(ids)], [new_date] * 2)
                self.assertNotEqual(self._persisted_accounting_graph(), before)
                self.assertEqual(wizard_obj.browse(cursor, uid, wizard_ids[0]).state, "end")
                observed.append(ids_to_write)
                raise RuntimeError("Report storage failed")
            return real_write(cursor, uid, ids_to_write, values, context=context)
        with mock.patch.object(wizard_obj, "write", side_effect=fail_second_report):
            with self.assertRaises(osv.except_osv) as failure:
                wizard_obj.modificar(self.cursor, self.uid, wizard_ids)
        self.assertEqual(observed, [[wizard_ids[1]]])
        self.assertEqual(self._persisted_accounting_graph(), before)
        self.assertEqual(self._skipped_accounting_state(ids), before_read)
        self.assertEqual(wizard_obj.read(self.cursor, self.uid, wizard_ids, fields), before_reports)
        message = text_type(failure.exception)
        self.assertIn(u"Publicació del resum", message)
        self.assertIn("Report storage failed", message)
        self.assertIn(u"S'ha desfet tot el lot; no s'ha modificat cap factura.", message)
        for factura in self._facturas(ids):
            self.assertNotIn(factura.number, message)

    def test_cleanup_failure_propagates_without_claiming_complete_rollback(self):
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        wizard_id = self._wizard()
        for method in ["rollback", "release"]:
            # No accounting/report mutation here: deliberately broken cleanup
            # must escape, never a misleading successful-restoration message.
            with mock.patch.object(self.cursor, "savepoint", wraps=self.cursor.savepoint) as save:
                try:
                    with mock.patch.object(
                        wizard_obj, "write", side_effect=RuntimeError("Report failed")
                    ):
                        with mock.patch.object(
                            self.cursor, method, side_effect=RuntimeError("Cleanup failed")
                        ):
                            with self.assertRaises(RuntimeError) as failure:
                                wizard_obj.modificar(self.cursor, self.uid, [wizard_id])
                    self.assertEqual(str(failure.exception), "Cleanup failed")
                    self.assertNotIn("no invoice changed", str(failure.exception))
                finally:
                    name = save.call_args[0][0]
                    self.cursor.rollback(savepoint=name)
                    self.cursor.release(name)

        class FailedMemoryRestore(dict):
            def update(self, *args, **kwargs):
                raise RuntimeError("Memory restoration failed")
        original = wizard_obj.datas[wizard_id]
        wizard_obj.datas[wizard_id] = FailedMemoryRestore(original)
        try:
            with mock.patch.object(wizard_obj, "write", side_effect=RuntimeError("Report failed")):
                with self.assertRaises(RuntimeError) as failure:
                    wizard_obj.modificar(self.cursor, self.uid, [wizard_id])
            self.assertEqual(str(failure.exception), "Memory restoration failed")
            self.assertNotIn("no invoice changed", str(failure.exception))
        finally:
            wizard_obj.datas[wizard_id] = original

    def _equivalence_graph(self):
        graph = self._persisted_accounting_graph()
        for table, rows in graph.items():
            self.cursor.execute("SELECT * FROM {} LIMIT 0".format(table))
            columns = [column[0] for column in self.cursor.description]
            graph[table] = [dict(zip(columns, row)) for row in rows]
        return graph

    def _equivalence_outcome(self, ids, baseline):
        graph = self._equivalence_graph()
        identities = {}
        for table, rows in graph.items():
            # This replay keeps operation/line creation order, not a general
            # graph-isomorphism solver. Existing identities are never relabeled.
            old_ids = set(row["id"] for row in baseline[table])
            identities[table] = dict((item, ("existing", item)) for item in old_ids)
            new_ids = sorted(row["id"] for row in rows if row["id"] not in old_ids)
            identities[table].update(
                (item, ("created", index)) for index, item in enumerate(new_ids)
            )
        relations = {
            "invoice_id": "account_invoice", "move_id": "account_move",
            "reconcile_id": "account_move_reconcile",
            "reconcile_partial_id": "account_move_reconcile",
        }
        for table, rows in graph.items():
            for row in rows:
                created = identities[table][row["id"]][0] == "created"
                # Only audit timestamps and NEW sequence-derived names vary.
                for field in ["create_date", "write_date"]:
                    row.pop(field, None)
                if created and table in ["account_move", "account_move_reconcile"]:
                    row["name"] = "<generated sequence>"
                for field, target in dict(relations, id=table).items():
                    if row.get(field):
                        row[field] = identities[target][row[field]]
        invoices = [
            (factura.id, factura.date_due, factura.state, factura.residual,
             factura.reconciled, factura.journal_id.id,
             sorted(identities["account_move_line"][line.id] for line in factura.payment_ids))
            for factura in self._facturas(ids)
        ]
        return {"graph": graph, "invoices": invoices}

    def _run_equivalence_operation(self, obj, wizard_id, context, rejection, baseline):
        if rejection:
            with self.assertRaises(osv.except_osv) as failure:
                obj.modificar(self.cursor, self.uid, [wizard_id], context=context)
            self.assertIn(rejection, text_type(failure.exception))
            if obj._name == "wizard.modificar.data.venc":
                self.assertEqual(failure.exception.value, rejection)
            self.assertEqual(self._equivalence_graph(), baseline)
        else:
            self.assertIs(obj.modificar(
                self.cursor, self.uid, [wizard_id], context=context
            ), True)

    def _replay_due_date_wizards(self, ids, dates, journals, use_original=False, rejection=None):
        reference = self.openerp.pool.get("wizard.modificar.data.venc")
        bulk = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        memory = [(obj, set(obj.datas)) for obj in [reference, bulk]]
        baseline = self._equivalence_graph()
        savepoint = "equivalence_{}".format(uuid4().hex)
        self.cursor.savepoint(savepoint)
        try:
            for index, factura_id in enumerate(ids):
                context = {
                    "active_model": "giscedata.facturacio.factura", "active_ids": [factura_id],
                }
                wizard_id = reference.create(self.cursor, self.uid, {
                    "journal_id": journals[index], "nova_data": dates[index],
                }, context=context)
                self._run_equivalence_operation(reference, wizard_id, context, rejection, baseline)
            expected = self._equivalence_outcome(ids, baseline)
            self.cursor.rollback(savepoint=savepoint)
            self.assertEqual(self._equivalence_graph(), baseline)
            self.assertNotEqual([item.date_due for item in self._facturas(ids)], dates)
            wizard_id = self._wizard(ids=ids, values=dict(
                self._date_values(ids, dates),
                journal_id=journals[0], use_original_journal=use_original
            ))
            self._run_equivalence_operation(bulk, wizard_id, None, rejection, baseline)
            actual = self._equivalence_outcome(ids, baseline)
            if not rejection:
                self.assertEqual([item.date_due for item in self._facturas(ids)], dates)
            self.assertEqual(actual, expected, "Reference accounting differs")
            self.assertEqual(
                len(actual["graph"]["account_move"]),
                len(baseline["account_move"]) + (0 if rejection else len(ids))
            )
            return actual
        finally:
            self.cursor.rollback(savepoint=savepoint)
            self.cursor.release(savepoint)
            for obj, old_ids in reversed(memory):
                orm_memory.unlink(obj, self.cursor, self.uid, list(set(obj.datas) - old_ids))
                self.assertFalse(set(obj.datas) - old_ids)
            self.assertEqual(self._equivalence_graph(), baseline)

    def test_reference_equivalence_for_open_invoice(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        self._replay_due_date_wizards(
            ids[:1], [(invoice_date + timedelta(days=70)).isoformat()], journals[:1]
        )

    def test_reference_equivalence_for_distinct_dates_and_common_journal(self):
        alternate = self._alternate_sales_journal()
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices(
            second_journal_id=alternate
        )
        self.assertNotEqual(journals[0], journals[1])
        common = self._bank_journal_id()
        self._replay_due_date_wizards(ids, [
            (invoice_date + timedelta(days=offset)).isoformat() for offset in [70, 95]
        ], [common, common])

    def test_reference_equivalence_for_original_journals_and_reconciliation_history(self):
        alternate = self._alternate_sales_journal()
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices(
            second_journal_id=alternate
        )
        self.openerp.pool.get("giscedata.facturacio.factura").defer_payment(
            self.cursor, self.uid, ids[0], journals[0],
            (invoice_date + timedelta(days=50)).isoformat()
        )
        old_reconciles = set(
            line.reconcile_partial_id.id for line in self._facturas(ids)[0].payment_ids
            if line.reconcile_partial_id
        )
        self.assertTrue(old_reconciles)
        outcome = self._replay_due_date_wizards(ids, [
            (invoice_date + timedelta(days=offset)).isoformat() for offset in [80, 105]
        ], journals, use_original=True)
        remaining = [row["id"] for row in outcome["graph"]["account_move_reconcile"]]
        self.assertFalse(set(("existing", item) for item in old_reconciles).intersection(remaining))
        self.assertTrue(any(
            row["id"][0] == "created" for row in outcome["graph"]["account_move_reconcile"]
        ))

    def test_equivalence_guard_detects_reference_wizard_maturity_drift(self):
        # Synthetic sensitivity check ONLY: ordinary equivalence tests above
        # invoke both real operations with no substituted method/accounting.
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        reference = self.openerp.pool.get("wizard.modificar.data.venc")
        line_obj = self.openerp.pool.get("account.move.line")
        real_modificar = reference.modificar
        drift_date = (invoice_date + timedelta(days=200)).isoformat()
        observed = []

        def drift(cursor, uid, wizard_ids, context=None):
            result = real_modificar(cursor, uid, wizard_ids, context=context)
            payment_ids = self._facturas(ids)[0].invoice_id.move_line_id_payment_get()
            self.assertEqual(len(payment_ids), 1)
            line_obj.write(cursor, uid, payment_ids, {"date_maturity": drift_date})
            observed.extend(payment_ids)
            return result
        before = self._persisted_accounting_graph()
        with mock.patch.object(reference, "modificar", side_effect=drift):
            with self.assertRaises(AssertionError) as failure:
                self._replay_due_date_wizards(
                    ids[:1], [(invoice_date + timedelta(days=70)).isoformat()], journals[:1]
                )
        self.assertEqual(len(observed), 1)
        self.assertIn("Reference accounting differs", str(failure.exception))
        self.assertEqual(self._persisted_accounting_graph(), before)

    def test_reference_equivalence_preserves_draft_rejection(self):
        ids, context = self._selection()
        self.assertEqual(self._facturas(ids)[0].state, "draft")
        self._replay_due_date_wizards(
            ids[:1], ["2026-05-15"], [self._facturas(ids)[0].journal_id.id],
            rejection="Invoice must be open to postpone the payment"
        )

    def _pay_equivalence_invoice(self, full):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        invoice = self._facturas(ids)[0].invoice_id
        journal = self.openerp.pool.get("account.journal").browse(
            self.cursor, self.uid, self._bank_journal_id()
        )
        amount = residuals[0] if full else residuals[0] * 0.5
        invoice.pay_and_reconcile(
            amount, journal.default_debit_account_id.id, invoice.period_id.id,
            journal.id, None, None, None, context={"date_p": invoice.date_invoice}
        )
        invoice = self._facturas(ids)[0].invoice_id
        self.assertEqual(invoice.residual, residuals[0] - amount)
        self.assertEqual(invoice.state, "paid" if full else "open")
        self.assertEqual(invoice.reconciled, full)
        self.assertTrue(invoice.payment_ids)
        return ids, journals, invoice_date

    def test_reference_equivalence_preserves_genuinely_paid_rejection(self):
        ids, journals, invoice_date = self._pay_equivalence_invoice(full=True)
        self._replay_due_date_wizards(
            ids[:1], [(invoice_date + timedelta(days=70)).isoformat()], journals[:1],
            rejection="Invoice must be open to postpone the payment"
        )

    def test_reference_equivalence_for_genuine_partial_payment(self):
        ids, journals, invoice_date = self._pay_equivalence_invoice(full=False)
        self._replay_due_date_wizards(
            ids[:1], [(invoice_date + timedelta(days=70)).isoformat()], journals[:1]
        )

    def test_reference_equivalence_preserves_fractioned_payment_rejection(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        factura_obj = self.openerp.pool.get("giscedata.facturacio.factura")
        term_id = self.openerp.pool.get("account.payment.term").create(self.cursor, self.uid, {
            "name": "Equivalence: two instalments",
            "line_ids": [
                (0, 0, {"name": "Half", "value": "procent", "value_amount": 0.5, "days": 30}),
                (0, 0, {"name": "Balance", "value": "balance", "days": 60}),
            ],
        })
        factura_id = factura_obj.copy(self.cursor, self.uid, ids[0], {"payment_term": term_id})
        factura = self._facturas([factura_id])[0]
        self.assertEqual(factura.state, "draft")
        netsvc.LocalService("workflow").trg_validate(
            self.uid, "account.invoice", factura.invoice_id.id, "invoice_open", self.cursor
        )
        factura = self._facturas([factura_id])[0]
        self.assertEqual(factura.state, "open")
        self.assertEqual(len(factura.invoice_id.move_line_id_payment_get()), 2)
        self._replay_due_date_wizards(
            [factura_id], [(invoice_date + timedelta(days=100)).isoformat()], [journals[0]],
            rejection="Postpone fractioned payments are not supported"
        )

    def test_toolbar_context_without_active_model_opens_exact_selected_rows(self):
        ids, unused = self._selection()
        wizard_obj = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        memory = [(wizard_obj, set(wizard_obj.datas))]
        before = self._persisted_accounting_graph()
        source = self._facturas(ids)[0]
        try:
            for selected in [ids[:1], ids]:
                context = {"active_id": selected[0], "active_ids": selected}
                defaults = wizard_obj.default_get(self.cursor, self.uid, [
                    "polissa_id", "selected_count", "grid_order", "journal_id",
                    "slot_01_nova_data", "slot_02_nova_data",
                ], context=context)
                self.assertEqual(defaults["polissa_id"], source.polissa_id.id)
                self.assertEqual(defaults["selected_count"], len(selected))
                self.assertEqual(defaults["journal_id"], source.journal_id.id)
                self.assertEqual(json.loads(defaults["grid_order"]), selected)
                self.assertFalse(defaults["slot_01_nova_data"])
                self.assertFalse(defaults["slot_02_nova_data"])
                self.assertEqual(self._persisted_accounting_graph(), before)
                wizard_id = wizard_obj.create(
                    self.cursor, self.uid, defaults, context=context
                )
                wizard = wizard_obj.browse(self.cursor, self.uid, wizard_id)
                self.assertEqual(wizard.polissa_id.id, source.polissa_id.id)
                self.assertEqual(wizard.selected_count, len(selected))
                self.assertEqual(json.loads(wizard.grid_order), selected)
                self.assertFalse(wizard.slot_01_nova_data)
                self.assertFalse(wizard.slot_02_nova_data)
                self.assertEqual(self._persisted_accounting_graph(), before)
        finally:
            for obj, previous in reversed(memory):
                orm_memory.unlink(obj, self.cursor, self.uid, list(set(obj.datas) - previous))

    def test_toolbar_context_without_active_model_confirms_individual_dates(self):
        self._assert_individual_due_dates([65, 95], reverse=True, toolbar_context=True)

    def test_thirteen_invoices_rejected_at_open_create_and_confirmation(self):
        ids, context = self._selection()
        factura = self.openerp.pool.get("giscedata.facturacio.factura")
        while len(ids) < 13:
            ids.append(factura.copy(self.cursor, self.uid, ids[0]))
        context = dict(context, active_ids=ids)
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        before = self._persisted_accounting_graph()
        for operation in [
            lambda: wizard.default_get(self.cursor, self.uid, ["selected_count"], context=context),
            lambda: wizard.create(self.cursor, self.uid, {}, context=context),
        ]:
            self._assert_rejected_without_accounting(operation, ids)
        wizard_id = wizard.create(
            self.cursor, self.uid, {}, context=dict(context, active_ids=ids[:12])
        )
        self._assert_rejected_without_accounting(
            lambda: wizard.modificar(self.cursor, self.uid, [wizard_id], context=context), ids
        )
        original = wizard.datas[wizard_id]["selected_factura_ids"]
        try:
            wizard.datas[wizard_id]["selected_factura_ids"] = ids
            self._assert_rejected_without_accounting(
                lambda: wizard.modificar(self.cursor, self.uid, [wizard_id]), ids
            )
        finally:
            wizard.datas[wizard_id]["selected_factura_ids"] = original
        self.assertEqual(self._persisted_accounting_graph(), before)

    def test_parent_grid_defaults_create_write_clear_and_protected_displays(self):
        ids, context = self._selection()
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        names = ["grid_revision"] + [
            "slot_%02d_%s" % (slot, field) for slot in range(1, 13)
            for field in ["number", "data_inici", "data_final", "amount_total",
                          "original_journal", "date_due", "nova_data"]
        ]
        before = self._persisted_accounting_graph()
        for selected in [ids[:1], ids]:
            ctx = dict(context, active_ids=selected)
            defaults = wizard.default_get(self.cursor, self.uid, names, context=ctx)
            self.assertTrue(defaults["grid_revision"])
            for index, source in enumerate(self._facturas(selected), 1):
                prefix = "slot_%02d_" % index
                self.assertEqual(defaults[prefix + "number"], source.number)
                self.assertEqual(defaults[prefix + "date_due"], source.date_due)
                self.assertEqual(defaults[prefix + "original_journal"], source.journal_id.name)
                self.assertFalse(defaults[prefix + "nova_data"])
            self.assertFalse(defaults["slot_12_number"])
            defaults["slot_01_nova_data"] = "2030-02-01"
            defaults["slot_01_number"] = "FORGED"
            defaults["grid_order"] = json.dumps([ID_INEXISTENT])
            wizard_id = wizard.create(self.cursor, self.uid, defaults, context=ctx)
            record = wizard.browse(self.cursor, self.uid, wizard_id)
            self.assertEqual(record.slot_01_number, self._facturas(selected)[0].number)
            self.assertEqual(record.slot_01_nova_data, "2030-02-01")
            wizard.write(self.cursor, self.uid, [wizard_id], {"slot_01_nova_data": None})
            self.assertFalse(wizard.browse(self.cursor, self.uid, wizard_id).slot_01_nova_data)
            wizard.write(self.cursor, self.uid, [wizard_id], {
                "slot_01_nova_data": "2030-04-03",
            })
            self.assertEqual(wizard.browse(
                self.cursor, self.uid, wizard_id
            ).slot_01_nova_data, "2030-04-03")
            for values in [
                {"slot_12_nova_data": "2030-02-01"},
                {"slot_01_number": "FORGED"},
                {"grid_revision": "FORGED"},
                {"grid_order": json.dumps([ID_INEXISTENT])},
                {"selected_count": 0},
            ]:
                self._assert_rejected_without_accounting(
                    lambda: wizard.write(self.cursor, self.uid, [wizard_id], values), selected
                )
            self._assert_rejected_without_accounting(
                lambda: wizard.create(self.cursor, self.uid, {
                    "slot_12_nova_data": "2030-02-01",
                }, context=ctx), selected
            )
        self.assertEqual(self._persisted_accounting_graph(), before)

    def test_parent_grid_keeps_opening_order_when_billing_dates_change(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        context = {"active_ids": ids}
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        factura = self.openerp.pool.get("giscedata.facturacio.factura")
        fields = ["grid_revision", "slot_01_nova_data", "slot_02_nova_data"]
        defaults = wizard.default_get(self.cursor, self.uid, fields, context=context)
        requested = [(invoice_date + timedelta(days=day)).isoformat() for day in [80, 100]]
        defaults.update(slot_01_nova_data=requested[0], slot_02_nova_data=requested[1])
        wizard_id = wizard.create(self.cursor, self.uid, defaults, context=context)
        factura.write(self.cursor, self.uid, [ids[0]], {
            "data_inici": "2030-01-01", "data_final": "2030-01-31",
        })
        before = self._persisted_accounting_graph()
        # A stale unsaved form must not silently remap dates on create.
        self._assert_rejected_without_accounting(
            lambda: wizard.create(self.cursor, self.uid, defaults, context=context), ids
        )
        self.assertEqual(self._persisted_accounting_graph(), before)
        wizard.write(self.cursor, self.uid, [wizard_id], {"slot_01_nova_data": requested[0]})
        self.assertIs(wizard.modificar(self.cursor, self.uid, [wizard_id], context=context), True)
        for index, source in enumerate(self._facturas(ids)):
            self.assertEqual(source.date_due, requested[index])
            self.assertEqual(source.journal_id.id, journals[index])
            self.assertEqual(source.residual, residuals[index])
            self.assertEqual(source.state, "open")
            payment = self.openerp.pool.get("account.move.line").browse(
                self.cursor, self.uid, source.invoice_id.move_line_id_payment_get()[0]
            )
            self.assertEqual(payment.date_maturity, requested[index])

    def test_parent_date_clear_and_equal_skip_then_real_write_submission(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        context = {"active_ids": ids}
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        requested = (invoice_date + timedelta(days=130)).isoformat()
        wizard_id = wizard.create(self.cursor, self.uid, {
            "slot_01_nova_data": requested, "slot_02_nova_data": requested,
        }, context=context)
        wizard.write(self.cursor, self.uid, [wizard_id], {
            "slot_01_nova_data": None, "slot_02_nova_data": self._facturas(ids)[1].date_due,
        })
        before = self._persisted_accounting_graph()
        factura = self.openerp.pool.get("giscedata.facturacio.factura")
        with mock.patch.object(factura, "defer_payment", wraps=factura.defer_payment) as defer:
            self.assertIs(wizard.modificar(self.cursor, self.uid, [wizard_id]), True)
            defer.assert_not_called()
        self.assertEqual(self._persisted_accounting_graph(), before)
        self._assert_summary(wizard_id, 2, 0, [
            (ids[0], "Sense data nova"), (ids[1], "La data nova coincideix amb l'actual"),
        ])
        wizard.write(self.cursor, self.uid, [wizard_id], {
            "slot_01_nova_data": requested, "slot_02_nova_data": False,
        })
        self.assertIs(wizard.modificar(self.cursor, self.uid, [wizard_id]), True)
        for index, source in enumerate(self._facturas(ids)):
            self.assertEqual(source.journal_id.id, journals[index])
            self.assertEqual(source.residual, residuals[index])
        self.assertEqual(self._facturas(ids)[0].date_due, requested)
        self._assert_summary(wizard_id, 2, 1, [(ids[1], "Sense data nova")])

    def test_unused_slot_in_later_wizard_is_rejected_before_any_accounting(self):
        ids, invoice_ids, journals, residuals, invoice_date = self._prepare_open_invoices()
        wizard = self.openerp.pool.get("wizard.modificar.data.venc.bulk")
        requested = (invoice_date + timedelta(days=140)).isoformat()
        wizard_ids = [
            self._wizard(ids=[factura_id], values={"slot_01_nova_data": requested})
            for factura_id in ids
        ]
        before = self._persisted_accounting_graph()
        wizard.datas[wizard_ids[1]]["slot_02_nova_data"] = requested
        try:
            self._assert_rejected_without_accounting(
                lambda: wizard.modificar(self.cursor, self.uid, wizard_ids), ids
            )
            self.assertEqual(self._persisted_accounting_graph(), before)
            for wizard_id in wizard_ids:
                self.assertEqual(wizard.browse(self.cursor, self.uid, wizard_id).state, "init")
        finally:
            wizard.datas[wizard_ids[1]]["slot_02_nova_data"] = False
