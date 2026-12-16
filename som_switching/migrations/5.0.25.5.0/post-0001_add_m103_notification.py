# -*- coding: utf-8 -*-
from __future__ import absolute_import

from oopgrade.oopgrade import load_data


def up(cursor, installed_version):
    if not installed_version:
        return
    # Do not mark historical steps pending or change global notification flags.
    # noupdate preserves uploaded template content and a locally disabled rule.
    load_data(
        cursor, "som_switching",
        "giscedata_switching_m103_notification_data.xml",
        idref=None, mode="update",
    )


def down(cursor, installed_version):
    pass


migrate = up
