# -*- coding: utf-8 -*-
from __future__ import absolute_import

import pooler
from oopgrade.oopgrade import load_data


def up(cursor, installed_version):
    if not installed_version:
        return
    pool = pooler.get_pool(cursor.dbname)
    pool.get("product.pricelist")._auto_init(
        cursor, context={"module": "som_webforms_helpers"}
    )
    pool.get("som.tarifes.www")._auto_init(
        cursor, context={"module": "som_webforms_helpers"}
    )
    load_data(
        cursor, "som_webforms_helpers", "security/ir.model.access.csv",
        idref=None, mode="update"
    )
    load_data(
        cursor, "som_webforms_helpers", "views/product_pricelist_view.xml",
        idref=None, mode="update"
    )


def down(cursor, installed_version):
    pass


migrate = up
