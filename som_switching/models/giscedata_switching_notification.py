# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import osv


class GiscedataSwitchingNotificacionsConfig(osv.osv):

    _name = "giscedata.switching.notificacio.config"
    _inherit = "giscedata.switching.notificacio.config"

    def check_is_notificable(self, cursor, uid, pas, context=None):
        if pas.sw_id.proces_id.name == "M1" and pas._nom_pas == "03":
            # Apply before super: generic rules and the global setting must
            # not enable automatic notifications for unsupported incidents.
            if not self.pool.get(
                "giscedata.switching.m1.03"
            ).is_notification_supported(cursor, uid, pas.id, context=context):
                return False
        return super(
            GiscedataSwitchingNotificacionsConfig, self
        ).check_is_notificable(cursor, uid, pas, context=context)


GiscedataSwitchingNotificacionsConfig()
