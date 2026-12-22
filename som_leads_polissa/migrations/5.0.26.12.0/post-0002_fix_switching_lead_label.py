# -*- coding: utf-8 -*-
from __future__ import absolute_import

from oopgrade.oopgrade import MigrationHelper
from tools import config


def up(cursor, installed_version):
    if not installed_version or config.updating_all:
        return

    helper = MigrationHelper(cursor, "som_leads_polissa")
    helper.update_xml_records(
        xml_path="views/giscedata_crm_lead_view.xml",
        update_record_ids=["giscedata_crm_leads_switching_som_view"],
    )


def down(cursor, installed_version):
    pass


migrate = up
