# -*- coding: utf-8 -*-
from __future__ import absolute_import
from decimal import Decimal
from osv import fields, osv
from tools.translate import _


class AccountMove(osv.osv):
    _name = "account.move"
    _inherit = "account.move"

    _columns = {
        "reversal_source_id": fields.many2one(
            "account.move", "Reversal of", readonly=True, ondelete="restrict"
        ),
    }

    def _analytic_totals(self, move):
        totals = {}
        for line in move.line_id:
            for analytic in line.analytic_lines:
                key = (
                    analytic.account_id.id, analytic.general_account_id.id,
                    analytic.journal_id.id, analytic.date,
                    analytic.product_id.id, analytic.product_uom_id.id,
                )
                totals[key] = totals.get(key, Decimal("0")) + Decimal(str(analytic.amount))
        return dict((key, value) for key, value in totals.items() if value)

    def reverse_manual_entry(self, cursor, uid, move_id, period_id, date, context=None):
        context = dict(context or {})
        self.check_perm(cursor, uid, "write", raise_exception=True, context=context)
        if not self.search(cursor, uid, [("id", "=", move_id)], context=context):
            raise osv.except_osv(_("Error"), _("The entry is not accessible."))
        cursor.execute("SELECT id FROM account_move WHERE id = %s FOR UPDATE", (move_id,))
        move = self.browse(cursor, uid, move_id, context=context)
        if move.state != "posted" or not move.line_id:
            raise osv.except_osv(_("Error"), _("Select a posted entry with journal items."))
        if date != move.date or period_id != move.period_id.id:
            raise osv.except_osv(
                _("Error"), _("The reversal must use the original date and period.")
            )
        if self.search(cursor, uid, [("reversal_source_id", "=", move_id)], context=context):
            raise osv.except_osv(_("Error"), _("This entry has already been reversed."))
        invoice_obj = self.pool.get("account.invoice")
        domain = [("move_id", "=", move_id)]
        if "group_move_id" in invoice_obj._columns:
            domain = ["|", ("move_id", "=", move_id), ("group_move_id", "=", move_id)]
        if invoice_obj.search(cursor, uid, domain, context=context):
            raise osv.except_osv(_("Error"), _("Invoice entries cannot be reversed here."))
        statement_line = self.pool.get("account.bank.statement.line")
        if statement_line.search(cursor, uid, [("move_ids", "in", [move_id])], context=context):
            raise osv.except_osv(_("Error"), _("Bank statement entries cannot be reversed here."))
        period = self.pool.get("account.period").browse(cursor, uid, period_id, context=context)
        if period.state != "draft" or not (period.date_start <= date <= period.date_stop):
            raise osv.except_osv(_("Error"), _("Choose an open period containing the date."))
        lines = []
        for line in move.line_id:
            if line.reconcile_id or line.reconcile_partial_id or line.statement_id:
                raise osv.except_osv(_("Error"), _(
                    "Reconciled or bank statement items are not supported."))
            if line.currency_id or line.tax_code_id or line.account_tax_id:
                raise osv.except_osv(_("Error"), _(
                    "Currency and tax items require manual review."))
            values = {
                "name": line.name, "account_id": line.account_id.id,
                "partner_id": line.partner_id.id, "debit": line.credit,
                "credit": line.debit, "ref": line.ref, "date": date,
                "date_maturity": line.date_maturity,
                "analytic_account_id": line.analytic_account_id.id or False,
                "product_id": line.product_id.id or False,
                "product_uom_id": line.product_uom_id.id or False,
                "quantity": line.quantity,
            }
            if "analytics_id" in self.pool.get("account.move.line")._columns:
                values["analytics_id"] = line.analytics_id.id or False
            lines.append((0, 0, values))
        original_analytics = self._analytic_totals(move)
        new_id = self.create(cursor, uid, {
            "journal_id": move.journal_id.id, "period_id": period_id,
            "date": date, "ref": move.name, "reversal_source_id": move_id,
            "line_id": lines,
        }, context=context)
        self.post(cursor, uid, [new_id], context=context)
        reversal = self.browse(cursor, uid, new_id, context=context)
        reversed_analytics = self._analytic_totals(reversal)
        if original_analytics != dict(
            (key, -value) for key, value in reversed_analytics.items()
        ):
            raise osv.except_osv(
                _("Error"), _("The generated analytic items do not reverse the original items.")
            )
        return new_id


AccountMove()
