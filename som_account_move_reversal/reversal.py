# -*- coding: utf-8 -*-
from __future__ import absolute_import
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

    def reverse_manual_entry(self, cursor, uid, move_id, period_id, date, context=None):
        context = dict(context or {})
        self.check_perm(cursor, uid, "write", raise_exception=True, context=context)
        if not self.search(cursor, uid, [("id", "=", move_id)], context=context):
            raise osv.except_osv(_("Error"), _("The entry is not accessible."))
        cursor.execute("SELECT id FROM account_move WHERE id = %s FOR UPDATE", (move_id,))
        move = self.browse(cursor, uid, move_id, context=context)
        if move.state != "posted" or not move.line_id:
            raise osv.except_osv(_("Error"), _("Select a posted entry with journal items."))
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
            if (line.currency_id or line.tax_code_id or line.account_tax_id
                    or line.analytic_account_id or getattr(line, "analytics_id", False)):
                raise osv.except_osv(_("Error"), _(
                    "Currency, tax and analytic items require manual review."))
            lines.append((0, 0, {
                "name": line.name, "account_id": line.account_id.id,
                "partner_id": line.partner_id.id, "debit": line.credit,
                "credit": line.debit, "ref": line.ref, "date": date,
                "date_maturity": line.date_maturity,
            }))
        new_id = self.create(cursor, uid, {
            "journal_id": move.journal_id.id, "period_id": period_id,
            "date": date, "ref": move.name, "reversal_source_id": move_id,
            "line_id": lines,
        }, context=context)
        self.post(cursor, uid, [new_id], context=context)
        return new_id


AccountMove()
