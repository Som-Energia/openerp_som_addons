# -*- coding: utf-8 -*-
from __future__ import absolute_import

from datetime import datetime
from osv import osv


class SomTarifesWWW(osv.osv_memory):
    _name = "som.tarifes.www"
    _description = "Web tariff helpers"

    def get_offerable_pricelists_www(self, cursor, uid, context=None):
        """Return currently offerable sale pricelists for web applications."""
        pricelist_obj = self.pool.get("product.pricelist")
        today = datetime.today().strftime("%Y-%m-%d")
        domain = [
            ("type", "=", "sale"),
            "|", ("data_inici_ofertable", "=", False),
            ("data_inici_ofertable", "<=", today),
            "|", ("data_fi_ofertable", "=", False),
            ("data_fi_ofertable", ">=", today),
        ]
        ids = pricelist_obj.search(cursor, uid, domain, order="id", context=context)
        pricelists = pricelist_obj.browse(cursor, uid, ids, context=context)
        translations = {}
        for key, lang in (("ca", "ca_ES"), ("es", "es_ES"), ("en", "en_US")):
            lang_context = dict(context or {}, lang=lang)
            names = pricelist_obj.read(
                cursor, uid, ids, ["nom_comercial"], context=lang_context
            ) if ids else []
            translations[key] = dict((item["id"], item["nom_comercial"]) for item in names)

        result = []
        for pricelist in pricelists:
            if not pricelist.tarifes_atr_compatibles:
                continue
            tariff = pricelist.tarifes_atr_compatibles[0]
            result.append({
                "id": pricelist.id,
                "pricelist_type": pricelist.pricelist_type,
                "name": pricelist.name,
                "description": dict(
                    (key, translations[key].get(pricelist.id) or pricelist.name)
                    for key in ("ca", "es", "en")
                ),
                "access_tariff": tariff.name,
                "powers_length": sum(1 for period in tariff.periodes if period.tipus == "tp"),
                "geozone": pricelist.geozone,
                "min_power": tariff.pot_min,
                "max_power": tariff.pot_max,
                "date_from": pricelist.data_inici_ofertable,
                "date_end": pricelist.data_fi_ofertable,
            })
        return result


SomTarifesWWW()
