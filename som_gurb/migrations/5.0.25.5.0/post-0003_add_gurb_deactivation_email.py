# -*- coding: utf-8 -*-
from __future__ import absolute_import

import logging
from oopgrade.oopgrade import load_data_records


def up(cursor, installed_version):
    if not installed_version:
        return

    logger = logging.getLogger('openerp.migration')
    cursor.execute(
        "SELECT id FROM ir_model_data WHERE module = %s AND name = %s",
        ('som_gurb', 'email_gurb_deactivation')
    )
    if cursor.fetchone():
        logger.info("GURB deactivation email already exists; keeping its content.")
        return

    logger.info("Creating GURB deactivation email template")
    load_data_records(
        cursor,
        'som_gurb',
        'data/som_gurb_email_template_data.xml',
        ['email_gurb_deactivation'],
        mode='update'
    )
    logger.info("GURB deactivation email template created successfully.")


def down(cursor, installed_version):
    pass


migrate = up
