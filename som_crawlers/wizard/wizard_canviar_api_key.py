# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import osv, fields


class WizardCanviarApiKey(osv.osv_memory):

    _name = "wizard.canviar.api.key"

    def canviar_api_key(self, cursor, uid, ids, context=None):
        if not context:
            return False

        if not isinstance(ids, (tuple, list)):
            ids = [ids]

        conf_obj = self.pool.get("som.crawlers.config")
        wizard = self.browse(cursor, uid, ids[0], context=context)
        for config_id in context.get("active_ids", []):
            conf_obj.change_field_value(
                cursor, uid, config_id, "api_key", "API-Key", wizard.api_key,
                context=context,
            )

        return {"type": "ir.actions.act_window_close"}

    _columns = {
        "api_key": fields.char("API-Key", size=512, required=True),
    }


WizardCanviarApiKey()
