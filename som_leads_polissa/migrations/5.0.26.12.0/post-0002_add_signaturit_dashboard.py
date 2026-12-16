# -*- coding: utf-8 -*-
from __future__ import absolute_import

import logging

from oopgrade.oopgrade import load_data  # pyright: ignore[reportMissingImports]


def up(cursor, installed_version):
    if not installed_version:
        return

    logger = logging.getLogger('openerp.migration')
    logger.info("Loading Signaturit dashboard")
    load_data(
        cursor, 'som_leads_polissa', 'views/som_dashboard_signaturit.xml',
        idref=None, mode='update'
    )


def down(cursor, installed_version):
    pass


migrate = up
