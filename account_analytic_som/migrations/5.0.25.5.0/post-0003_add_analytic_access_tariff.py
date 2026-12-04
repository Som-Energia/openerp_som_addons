# -*- coding: utf-8 -*-
from __future__ import absolute_import

import pooler
from oopgrade.oopgrade import load_data
from tools import config
from tools.translate import trans_load


def up(cursor, installed_version):
    if not installed_version or config.updating_all:
        return
    module = "account_analytic_som"
    pool = pooler.get_pool(cursor.dbname)
    pool.get("account.analytic.default")._auto_init(cursor, context={"module": module})
    load_data(
        cursor, module, "views/account_analytic_default_view.xml",
        idref=None, mode="update",
    )
    trans_load(
        cursor, "{}/{}/i18n/ca_ES.po".format(config["addons_path"], module), "ca_ES"
    )


def down(cursor, installed_version):
    pass


migrate = up
