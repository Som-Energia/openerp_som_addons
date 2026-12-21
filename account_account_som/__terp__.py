# -*- coding: utf-8 -*-
{
    "name": "Mòdul de comptes",
    "description": """
    This module provide :
        * Obligació que un compte comptable tingui pare
    """,
    "version": "0-dev",
    "author": "GISCE",
    "category": "SomEnergia",
    "depends": [
        "account",
        "account_analytic_distribution",
        "account_financial_report",
        "async_reports",
        "l10n_ES_remesas",
        "remeses_base",
        "base_extended_som",
    ],
    "init_xml": [],
    "demo_xml": [],
    "update_xml": [
        "account_view.xml",
        "wizard/wizard_account_balance_report_view.xml",
        "security/ir.model.access.csv",
        "wizard/reversal_view.xml",
        "security/ir.model.access-reversal.csv",
    ],
    "active": False,
    "installable": True,
}
