# -*- coding: utf-8 -*-
from __future__ import absolute_import

import logging

from oopgrade.oopgrade import MigrationHelper, load_data  # pyright: ignore[reportMissingImports]
from tools import config  # pyright: ignore[reportMissingImports]


def up(cursor, installed_version):
    if not installed_version or config.updating_all:
        return

    logger = logging.getLogger('openerp.migration')
    logger.info("Updating lead view and loading Signaturit dashboard")
    MigrationHelper(cursor, 'som_leads_polissa').update_xml_records(
        xml_path='views/giscedata_crm_lead_view.xml',
        update_record_ids=['giscedata_crm_leads_switching_som_view']
    )
    load_data(
        cursor, 'som_leads_polissa', 'views/som_dashboard_signaturit.xml',
        idref=None, mode='update'
    )


def down(cursor, installed_version):
    pass


migrate = up
