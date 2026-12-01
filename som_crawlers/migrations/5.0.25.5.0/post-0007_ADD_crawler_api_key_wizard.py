# -*- coding: utf-8 -*-
from __future__ import absolute_import

from oopgrade.oopgrade import load_data


def up(cursor, installed_version):
    if not installed_version:
        return

    for data_file in (
        'views/som_crawlers_config_view.xml',
        'wizard/wizard_canviar_api_key.xml',
        'security/ir.model.access.csv',
    ):
        load_data(cursor, 'som_crawlers', data_file, idref=None, mode='update')


def down(cursor, installed_version):
    pass


migrate = up
