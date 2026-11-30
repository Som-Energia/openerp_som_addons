# -*- coding: utf-8 -*-
from __future__ import absolute_import

from oopgrade.oopgrade import MigrationHelper, load_data


def up(cursor, installed_version):
    if not installed_version:
        return

    module = "giscedata_facturacio_som"
    helper = MigrationHelper(cursor, module_name=module)
    helper.init_model("wizard.modificar.data.venc.bulk")
    data = helper.get_model("ir.model.data")
    access = helper.get_model("ir.model.access")
    references = data.search(cursor, 1, [
        ("module", "=", module), ("model", "=", "ir.model.access"),
        ("name", "in", ["access_wizard_bulk_due_dates_line_" + suffix
                        for suffix in ["r", "w", "u"]]),
    ])
    for reference in data.browse(cursor, 1, references):
        obsolete = access.search(cursor, 1, [
            ("id", "=", reference.res_id),
            ("model_id.model", "=", "wizard.modificar.data.venc.bulk.line"),
        ])
        if obsolete:
            access.unlink(cursor, 1, obsolete)
            data.unlink(cursor, 1, [reference.id])
    load_data(cursor, module, "security/ir.model.access.csv", mode="update")
    helper.update_xml("wizard/wizard_modificar_data_venc_bulk_view.xml")


def down(cursor, installed_version):
    pass


migrate = up
