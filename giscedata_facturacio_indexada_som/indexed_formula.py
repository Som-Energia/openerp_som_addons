# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import osv, fields


class GiscemiscFacturacioIndexedFormula(osv.osv):

    _name = "giscemisc.facturacio.indexed.formula"
    _inherit = "giscemisc.facturacio.indexed.formula"

    _columns = {
        'code': fields.char('Codi', size=128, required=True)
    }


GiscemiscFacturacioIndexedFormula()
