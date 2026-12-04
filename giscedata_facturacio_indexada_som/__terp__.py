# -*- coding: utf-8 -*-
{
    "name": "Facturació indexada SOM",
    "description": """Aquest mòdul adapta la facturació indexada a les
  necessitats: de Som Energía
  * PHF pròpia
""",
    "version": "0-dev",
    "author": "GISCE",
    "category": "Master",
    "test_depends": [
        "giscedata_tarifas_peajes_20210601",
        "giscedata_tarifas_cargos_20210601",
        "giscedata_tarifas_pagos_capacidad_20210601",
    ],
    "depends": [
        'base',
        'giscedata_facturacio_indexada',
        'giscedata_reganecu',
        'giscedata_repercussio_servei_ajust',
    ],
    "init_xml": [],
    "demo_xml": ['giscedata_facturacio_indexada_som_demo.xml'],
    "update_xml": [
        'giscedata_polissa_view.xml',
        'giscedata_facturacio_indexada_som_data.xml',
        'indexed_formula_data.xml',
    ],
    "active": False,
    "installable": True
}
