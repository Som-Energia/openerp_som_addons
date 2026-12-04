# -*- coding: utf-8 -*-
{
    "name": "Giscedata Facturació Factura (SomEnergia)",
    "description": """Este módulo añade las siguientes funcionalidades:
    * Extiende giscedata_facturacio""",
    "version": "0-dev",
    "author": "SomEnergia",
    "category": "GISCE extend",
    "depends": [
        "giscedata_facturacio",
        "giscedata_facturacio_impagat"
    ],
    "init_xml": [],
    "demo_xml": [],
    "update_xml": [
        "security/ir.model.access.csv",
        "wizard/wizard_modificar_data_venc_bulk_view.xml",
        "wizard/wizard_fraccionar_via_extralines_view.xml",
        "wizard/wizard_model_list_from_file_data.xml",
        "giscedata_facturacio_data.xml",
        "giscedata_polissa_view.xml",
    ],
    "active": False,
    "installable": True,
}
