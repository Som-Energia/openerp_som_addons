# -*- coding: utf-8 -*-
from __future__ import absolute_import

from oopgrade.oopgrade import load_data


def up(cursor, installed_version):
    if not installed_version:
        return
    # Update the wizard instructions only; never rescale existing campaign data.
    load_data(
        cursor, 'som_indexada', 'wizard/wizard_massive_k_change.xml',
        idref=None, mode='update'
    )


def down(cursor, installed_version):
    pass


migrate = up
