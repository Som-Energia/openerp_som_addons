# -*- coding: utf-8 -*-
from __future__ import absolute_import

from datetime import datetime

from dateutil.relativedelta import relativedelta
from osv import osv


class GiscedataPolissaModcontractual(osv.osv):

    _inherit = "giscedata.polissa.modcontractual"

    def aplicar_modificacio(self, cursor, uid, mod_id, polissa_id=None):
        modcon = self.browse(cursor, uid, mod_id)
        target_polissa_id = polissa_id or modcon.polissa_id.id
        target_pricelist_id = modcon.llista_preu.id
        polissa_obj = self.pool.get("giscedata.polissa")
        imd_obj = self.pool.get("ir.model.data")
        category_id = imd_obj.get_object_reference(
            cursor, uid, "som_tarifa_social", "categ_tarifa_social"
        )[1]
        company_category_id = imd_obj.get_object_reference(
            cursor, uid, "som_polissa", "categ_tarifa_empresa"
        )[1]
        social_ids = polissa_obj.mapping_tarifa_social(cursor, uid).values()
        # Snapshot the effective policy before super replaces its price.
        previous = polissa_obj.read(
            cursor, uid, target_polissa_id, ["llista_preu", "category_id"],
        )
        previous_pricelist_id = (
            previous["llista_preu"][0] if previous["llista_preu"] else False
        )
        preserve_company_social = (
            company_category_id in previous["category_id"]
            and category_id in previous["category_id"]
        )
        result = super(GiscedataPolissaModcontractual, self).aplicar_modificacio(
            cursor, uid, mod_id, polissa_id=polissa_id
        )
        add_category = 4
        remove_category = 3
        polissa_vals = {}
        if target_pricelist_id in social_ids:
            category_command = (add_category, category_id)
            if previous_pricelist_id and previous_pricelist_id not in social_ids:
                anniversary = datetime.strptime(modcon.data_inici, "%Y-%m-%d")
                anniversary += relativedelta(years=1)
                polissa_vals.update({
                    "next_pricelist_id": previous_pricelist_id,
                    "data_renovacio": anniversary.strftime("%Y-%m-%d"),
                })
        elif not preserve_company_social and previous_pricelist_id in social_ids:
            category_command = (remove_category, category_id)
        else:
            return result
        polissa_vals["category_id"] = [category_command]
        polissa_obj.write(cursor, uid, [target_polissa_id], polissa_vals)
        if polissa_vals.get("next_pricelist_id"):
            self.send_social_activation_email(cursor, uid, target_polissa_id)
        return result

    def renovar(self, cursor, uid, ids, context=None):
        """Schedule social tariff expiry using the manual tariff change flow."""
        polissa_obj = self.pool.get("giscedata.polissa")
        social_tariff_ids = polissa_obj.mapping_tarifa_social(
            cursor, uid, context=context
        ).values()
        wizard_obj = self.pool.get("wizard.change.tariff.social")
        regular_modcon_ids = []

        modcons = self.read(
            cursor, uid, ids,
            ["llista_preu", "polissa_id", "state", "modcontractual_seg"],
            context=context,
        )
        for modcon in modcons:
            pricelist = modcon.get("llista_preu")
            if not pricelist or pricelist[0] not in social_tariff_ids:
                regular_modcon_ids.append(modcon["id"])
                continue

            # Do not create another pending change when a renewal is retried.
            if modcon["state"] != "actiu" or modcon["modcontractual_seg"]:
                continue

            wizard_id = wizard_obj.create(cursor, uid, {
                "polissa_id": modcon["polissa_id"][0],
                "change_type": "to_regular",
            }, context=context)
            wizard_obj.change_to_regular(
                cursor, uid, [wizard_id], context=context
            )

        return super(GiscedataPolissaModcontractual, self).renovar(
            cursor, uid, regular_modcon_ids, context=context
        )

    def send_social_activation_email(self, cursor, uid, polissa_id, context=None):
        template_id = self.pool.get("ir.model.data").get_object_reference(
            cursor, uid, "som_tarifa_social", "social_activation_email",
        )[1]
        ctx = dict(context or {}, prefetch=False)
        return self.pool.get("poweremail.templates").generate_mail(
            cursor, uid, template_id, polissa_id, context=ctx,
        )


GiscedataPolissaModcontractual()
