# -*- coding: utf-8 -*-
from __future__ import absolute_import
from osv import fields, osv
from tools.translate import _


class WizardReverseMove(osv.osv_memory):
    _name = "wizard.reverse.manual.move"
    _description = "Reverse a manual journal entry"

    def default_get(self, cursor, uid, fields_list, context=None):
        context = context or {}
        ids = context.get("active_ids") or (
            [context["active_id"]] if context.get("active_id") else [])
        if context.get("active_model", "account.move") != "account.move" or len(ids) != 1:
            raise osv.except_osv(_("Error"), _("Select exactly one journal entry."))
        result = super(WizardReverseMove, self).default_get(
            cursor, uid, fields_list, context=context)
        if "move_id" in fields_list:
            result["move_id"] = ids[0]
        move = self.pool.get("account.move").browse(cursor, uid, ids[0], context=context)
        if "date" in fields_list:
            result["date"] = move.date
        if "period_id" in fields_list:
            result["period_id"] = move.period_id.id
        return result

    def action_reverse(self, cursor, uid, ids, context=None):
        if len(ids) != 1:
            raise osv.except_osv(_("Error"), _("Select one reversal."))
        wizard = self.browse(cursor, uid, ids[0], context=context)
        move_id = self.pool.get("account.move").reverse_manual_entry(
            cursor, uid, wizard.move_id.id, wizard.period_id.id, wizard.date, context=context
        )
        return {
            "type": "ir.actions.act_window", "res_model": "account.move",
            "view_type": "form", "view_mode": "form", "res_id": move_id,
        }

    _columns = {
        "move_id": fields.many2one("account.move", "Original entry", required=True, readonly=True),
        "date": fields.date("Date", required=True, readonly=True),
        "period_id": fields.many2one("account.period", "Period", required=True, readonly=True),
    }


WizardReverseMove()
