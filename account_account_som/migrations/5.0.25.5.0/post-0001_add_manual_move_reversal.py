# -*- coding: utf-8 -*-
from __future__ import absolute_import

import logging
import os

import pooler
from addons import get_module_path
from oopgrade.oopgrade import load_data
from tools.translate import trans_load


def up(cursor, installed_version):
    if not installed_version:
        return

    module = "account_account_som"
    logger = logging.getLogger("openerp.migration")
    logger.info("Adding manual journal entry reversal to %s", module)

    pool = pooler.get_pool(cursor.dbname)
    for model in ("account.move", "wizard.reverse.manual.move"):
        pool.get(model)._auto_init(cursor, context={"module": module})

    for resource in ("wizard/reversal_view.xml", "security/ir.model.access-reversal.csv"):
        load_data(cursor, module, resource, mode="update")

    lang_obj = pool.get("res.lang")
    lang_ids = lang_obj.search(cursor, 1, [
        ("code", "in", ["ca_ES", "es_ES", "en_US"]),
        ("translatable", "=", True),
    ])
    translations = os.path.join(get_module_path(module), "i18n")
    for lang in lang_obj.browse(cursor, 1, lang_ids):
        trans_load(cursor, os.path.join(translations, lang.code + ".po"), lang.code)


def down(cursor, installed_version):
    pass


migrate = up
