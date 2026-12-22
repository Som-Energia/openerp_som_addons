# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import fields, osv


class ProductPricelist(osv.osv):
    _name = "product.pricelist"
    _inherit = "product.pricelist"

    _columns = {
        "pricelist_type": fields.char("Pricelist type", size=64),
        "geozone": fields.selection([
            ("PENINSULA", u"Península"),
            ("BALEARES", "Balears"),
            ("CANARIAS", u"Canàries"),
        ], "Geographical zone"),
    }


ProductPricelist()
