# -*- coding: utf-8 -*-
from __future__ import absolute_import

from uuid import uuid4

from osv import osv


class GiscedataSignaturaProcess(osv.osv):
    _inherit = "giscedata.signatura.process"

    def update(self, cursor, uid, ids, context=None):
        savepoint = "holder_signature_update_{}".format(uuid4().hex)
        cursor.savepoint(savepoint)
        try:
            result = super(GiscedataSignaturaProcess, self).update(
                cursor, uid, ids, context=context
            )
            if result is False:
                # ERP can catch a lock error without recovering the transaction.
                cursor.rollback(savepoint)
                return False
        except Exception:
            cursor.rollback(savepoint)
            raise
        finally:
            cursor.release(savepoint)

        if not isinstance(ids, (list, tuple)):
            ids = [ids]
        request_obj = self.pool.get("som.holder.change.request")
        request_ids = request_obj.search(
            cursor, uid, [("signature_process_id", "in", ids)], context=context
        )
        for request_id in request_ids:
            request_obj._archive_signed_documents(
                cursor, uid, request_id, context=context
            )
        return result


GiscedataSignaturaProcess()
