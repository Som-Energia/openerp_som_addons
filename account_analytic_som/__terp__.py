# -*- coding: utf-8 -*-
{
    "name": "Som manual entry analytics",
    "description": "Analytic accounts and defaults in manual journal entry lines.",
    "version": "0-dev",
    "author": "Som Energia",
    "category": "SomEnergia",
    "depends": [
        "account_analytic_default", "account_analytic_distribution", "giscedata_facturacio",
    ],
    "init_xml": [],
    "demo_xml": [],
    "update_xml": [
        "views/account_view.xml",
        "views/account_analytic_default_view.xml",
        "wizard/wizard_reassign_move_analytics_view.xml",
        "security/ir.model.access.csv",
    ],
    "active": False,
    "installable": True,
}
