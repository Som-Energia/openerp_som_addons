# -*- coding: utf-8 -*-
from __future__ import absolute_import

from tools.translate import trans_load_module


def up(cursor, installed_version):
    if not installed_version:
        return
    # Load catalogs for the languages already installed in this ERP.
    trans_load_module(cursor, 'som_indexada')


def down(cursor, installed_version):
    pass


migrate = up
