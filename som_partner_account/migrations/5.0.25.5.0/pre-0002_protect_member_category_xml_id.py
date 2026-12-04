# -*- coding: utf-8 -*-
"""Mark the existing member category XML ID as noupdate without changing its target."""


def migrate(cursor, installed_version):
    if not installed_version:
        return

    cursor.execute("""
        UPDATE ir_model_data
           SET noupdate = TRUE
         WHERE module = 'som_partner_account'
           AND name = 'res_partner_category_soci'
           AND model = 'res.partner.category'
    """)
