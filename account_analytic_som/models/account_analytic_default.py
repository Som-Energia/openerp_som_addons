# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import fields, osv


class AccountAnalyticDefault(osv.osv):
    _name = "account.analytic.default"
    _inherit = "account.analytic.default"

    @classmethod
    def domain_get(cls, **kwargs):
        domain = super(AccountAnalyticDefault, cls).domain_get(**kwargs)
        # An omitted product is unrestricted; an explicitly missing one is not.
        if "product_id" in kwargs and not kwargs["product_id"]:
            domain.append(("product_id", "=", False))
        tariff_id = kwargs.get("access_tariff_id")
        if tariff_id:
            domain += ["|", ("access_tariff_id", "=", tariff_id)]
        domain.append(("access_tariff_id", "=", False))
        return domain

    @classmethod
    def best_index_get(cls, rule):
        index = super(AccountAnalyticDefault, cls).best_index_get(rule)
        return index + int(bool(rule.account_id)) + int(bool(rule.access_tariff_id))

    _columns = {
        "access_tariff_id": fields.many2one(
            "giscedata.polissa.tarifa", "Access Tariff", ondelete="restrict",
            help="Matches the access tariff recorded on the electricity invoice.",
        ),
    }


AccountAnalyticDefault()
