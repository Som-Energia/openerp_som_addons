# -*- coding: utf-8 -*-
from __future__ import absolute_import

import pooler
from oopgrade.oopgrade import load_data


def up(cursor, installed_version):
    if not installed_version:
        return

    module = "som_facturacio_comer"
    pool = pooler.get_pool(cursor.dbname)
    pool.get("giscedata.polissa")._auto_init(cursor, context={"module": module})
    load_data(cursor, module, "giscedata_polissa_renovacions_view.xml", idref=None, mode="update")


migrate = up
