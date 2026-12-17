# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import fields, osv
from tools.translate import _


class SomPolissaTarifaSocial(osv.osv):
    _name = "som.polissa.tarifa.social"
    _description = "Descompte social per pòlissa"
    _rec_name = "pol_id"

    def get_contract_conditions(self, cursor, uid, pol_id, pricelist_id, vat, context=None):
        """Use the price list and holder of the contract being printed."""
        if not vat or not pricelist_id:
            return False

        pol_obj = self.pool.get("giscedata.polissa")
        enterprise = self.pool.get("res.partner").is_enterprise_vat(vat)
        social_prices = pol_obj.mapping_tarifa_social(cursor, uid, context=context)
        if pricelist_id in social_prices.values():
            return {"variant": "foundation_form" if enterprise else "domestic"}

        if not enterprise:
            return False

        category_id = self.pool.get("ir.model.data").get_object_reference(
            cursor, uid, "som_tarifa_social", "categ_tarifa_social"
        )[1]
        pol = pol_obj.read(cursor, uid, pol_id, ["llista_preu", "category_id"], context=context)
        # A pending regular price can be printed before the active category is removed.
        if category_id not in pol["category_id"] or pol_obj._regular_price_removes_social_category(
            cursor, uid, pol, social_prices.values(), category_id
        ):
            return False

        ids = self.search(cursor, uid, [("pol_id", "=", pol_id)], context=context)
        if not ids:
            raise osv.except_osv(
                _("Descompte social"),
                _("Cal informar els kWh del descompte social de la pòlissa %s.") % pol_id,
            )
        kwh = self.read(cursor, uid, ids[0], ["kwh"], context=context)["kwh"]
        return {"variant": "foundation_eie", "kwh": kwh}

    _columns = {
        "pol_id": fields.many2one(
            "giscedata.polissa", "Pòlissa", required=True, ondelete="cascade"
        ),
        "kwh": fields.float("Energia (kWh)", required=True),
    }

    _sql_constraints = [
        ("unique_pol_id", "unique(pol_id)", "Ja hi ha un registre per a aquesta pòlissa."),
        ("nonnegative_kwh", "check(kwh >= 0)", "Els kWh no poden ser negatius."),
    ]


SomPolissaTarifaSocial()
