from __future__ import absolute_import
from osv import osv


class GiscedataCupsPs(osv.osv):
    _name = "giscedata.cups.ps"
    _inherit = "giscedata.cups.ps"

    def update_dir_from_ref(self, cursor, uid, cups_ids, context=None):
        if context is None:
            context = {}

        if context.get('is_dry_run'):
            return False

        return super(GiscedataCupsPs, self).update_dir_from_ref(
            cursor, uid, cups_ids, context=context
        )


GiscedataCupsPs()
