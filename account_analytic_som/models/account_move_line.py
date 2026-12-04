# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import osv


class AccountMoveLine(osv.osv):
    _name = "account.move.line"
    _inherit = "account.move.line"

    def onchange_account_id(
        self, cursor, uid, ids, account_id=False, partner_id=False
    ):
        result = super(AccountMoveLine, self).onchange_account_id(
            cursor, uid, ids, account_id, partner_id
        )
        values = result["value"]
        # Older analytic defaults return the invoice-line field name.
        if "account_analytic_id" in values:
            analytic_id = values.pop("account_analytic_id")
            values.setdefault("analytic_account_id", analytic_id)
        return result

    def get_default_analytic_account(self, cursor, uid, line_id, context=None):
        """Resolve the default using the accounting date and billed tariff."""
        line = self.browse(cursor, uid, line_id, context=context)
        tariff_id = False
        if line.move_id:
            # Use the invoice's own entry, excluding collections and group moves.
            invoice_obj = self.pool.get("giscedata.facturacio.factura")
            invoice_ids = invoice_obj.search(
                cursor, uid, [("move_id", "=", line.move_id.id)],
                limit=2, context=context,
            )
            if len(invoice_ids) == 1:
                invoice = invoice_obj.browse(cursor, uid, invoice_ids[0], context=context)
                tariff_id = invoice.tarifa_acces_id.id
        rule = self.pool.get("account.analytic.default").account_get(
            cursor, uid, account_id=line.account_id.id,
            partner_id=line.partner_id.id, product_id=line.product_id.id,
            user_id=uid, date=line.date, access_tariff_id=tariff_id, context=context,
        )
        return rule.analytic_id.id if rule and rule.analytic_id else False


AccountMoveLine()
