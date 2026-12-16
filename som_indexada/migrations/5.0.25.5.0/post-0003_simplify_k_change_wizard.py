# -*- coding: utf-8 -*-
from __future__ import absolute_import

import pooler
from oopgrade.oopgrade import load_data


def up(cursor, installed_version):
    if not installed_version:
        return
    pool = pooler.get_pool(cursor.dbname)
    pool.get('wizard.massive.k.change')._auto_init(
        cursor, context={'module': 'som_indexada'}
    )
    load_data(
        cursor, 'som_indexada', 'wizard/wizard_massive_k_change.xml',
        idref=None, mode='update'
    )


def down(cursor, installed_version):
    pass


migrate = up
