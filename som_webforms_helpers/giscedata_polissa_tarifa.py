# -*- coding: utf-8 -*-
from __future__ import absolute_import

# Existing legacy helpers in this module still use Python 2 semantics intentionally.
# The PR-specific Python 3 compatibility job checks the whole changed file.
# pylint: disable=old-division,dict-keys-not-iterating,round-builtin

from osv import osv
from tools import config
from datetime import datetime, timedelta
import calendar
from enerdata.contracts import get_tariff_by_code
from som_webforms_helpers.exceptions import som_webforms_exceptions
from decimal import Decimal, ROUND_HALF_UP


class GiscedataPolissaTarifa(osv.osv):
    _name = "giscedata.polissa.tarifa"
    _inherit = "giscedata.polissa.tarifa"

    _cosfi = [("0", "0 - 0.80"), ("85", "0.80 - 0.95")]

    _desc_tipus = {
        "tp": "potencia",
        "te": "energia",
        "tr": "reactiva",
        "ep": "exces_potencia",
        "epm": "exces_potencia_per_maximetre",
        "ex": "excedent_autoconsum",
        "ac": "energia_autoconsumida",
        "rc": "reactiva_capacitiva",
        "ec": "energia_carrecs",
        "pc": "potencia_carrecs",
        "gkwh": "generation_kWh",
    }

    def get_products(self, cursor, uid, tarifa, context=None):
        """
        Obtains products for a tariff.
        There are instances for each energy('te') and power('tp') item and its respectives periods (P1, P2, P3, ...),
        from which product_id are obtained.
        Also each one of these instances can contains other products related with: autoconsum, excedent, reactive, gkwh.
        Output dictionary format:
            key: product_id (for each instance 'te', 'tp', and its periods)
            {
                'name': period name (P1, P2, P3, ...)
                'products': list of tuples (tipus, product_id) where tipus can be one key of _desc_tipus dictionary
            }
        This output format allows to recover correspondig products for a concrete pricelist version
        """  # noqa: E501
        fact_obj = self.pool.get("giscedata.facturacio.factura")
        facturador_obj = self.pool.get("giscedata.facturacio.facturador")
        periode_productes = {}
        for periode in tarifa.periodes:
            products = []
            periode_productes[periode.product_id.id] = {"name": periode.name}
            products.append((periode.tipus, periode.product_id.id))
            if periode.tipus == "te" and periode.product_gkwh_id:
                product_gkwh_id = fact_obj.get_gkwh_period(
                    cursor, uid, periode.product_id.id, context=context
                )
                if product_gkwh_id:
                    products.append(("gkwh", product_gkwh_id, periode.product_id.id))
            if periode.product_reactiva_id:
                products.append(("tr", False, periode.product_reactiva_id.id))
            if periode.product_exces_pot_id:
                products.append(("ep", periode.product_exces_pot_id.id))
            if periode.product_exces_pot_max_id:
                products.append(("epm", periode.product_exces_pot_max_id.id))
            if periode.product_excedent_ac_id:
                product_id = facturador_obj.get_productes_autoconsum(
                    cursor, uid, tipus="excedent", tarifa_id=tarifa.id, context=context
                )[periode.name]
                products.append(("ex", product_id))
            if periode.product_autoconsum_ac_id:
                product_id = facturador_obj.get_productes_autoconsum(
                    cursor, uid, tipus="autoconsum", tarifa_id=tarifa.id, context=context
                )[periode.name]
                products.append(("ac", product_id))
            if periode.product_reactiva_capacitiva_id:
                products.append(("rc", periode.product_reactiva_capacitiva_id.id))
            if periode.product_energia_carrecs_id:
                products.append(("ec", periode.product_energia_carrecs_id.id))
            if periode.product_potencia_carrecs_id:
                products.append(("pc", periode.product_potencia_carrecs_id.id))

            periode_productes[periode.product_id.id]["products"] = products

        return periode_productes

    def get_bo_social_price(
        self, cursor, uid, pricelist, fiscal_position=None, with_taxes=False, context=None
    ):
        """
        Price for the bosocial is a specific item of the pricelist
        """
        imd_obj = self.pool.get("ir.model.data")
        prod_obj = self.pool.get("product.product")

        bs_id = imd_obj.get_object_reference(
            cursor, uid, "giscedata_repercusio_bo_social", "bosocial_BS01")[1]
        prod = prod_obj.browse(cursor, uid, bs_id)

        price = pricelist.price_get(bs_id, 1, 1, context)[pricelist.id]
        if with_taxes:
            price = prod.add_taxes(price, fiscal_position, direccio_pagament=None, titular=None)

        return price, prod.uom_id

    def get_comptador_price(
        self, cursor, uid, pricelist, fiscal_position=None, with_taxes=False, context=None
    ):
        """
        Price for the merter is a specific item of the pricelist
        """
        imd_obj = self.pool.get("ir.model.data")
        prod_obj = self.pool.get("product.product")

        comptador_id = imd_obj.get_object_reference(
            cursor, uid, "giscedata_lectures", "alq_conta_tele"
        )[1]

        price = pricelist.price_get(comptador_id, 1, 1, context)[pricelist.id]

        default_comptador_id = prod_obj.search(cursor, uid, [("default_code", "=", "ALQ01")])

        prod = prod_obj.browse(cursor, uid, comptador_id)
        if with_taxes:
            if default_comptador_id:
                comptador_id = default_comptador_id[0]

            price = prod_obj.add_taxes(
                cursor,
                uid,
                comptador_id,
                price,
                fiscal_position,
                direccio_pagament=None,
                titular=None,
            )

        return price, prod.uom_id

    def _get_som_price_version_list(
        self, cursor, uid, municipi_id, pricelist_list, date_from, date_to, context
    ):
        """
        Somenergia pricelist depends on state is INSULAR or PENINSULAR which is detrmined by municipi_id.
        """  # noqa: E501
        municipi_obj = self.pool.get("res.municipi")
        pricelist_municipi = municipi_obj.filter_compatible_pricelists(
            cursor, uid, municipi_id=municipi_id, pricelist_list=pricelist_list, context=context
        )

        price_version_list = []
        for item in pricelist_municipi:
            versions = item.version_id
            for version in versions:
                date_start = version.date_start
                date_end = version.date_end
                if (
                    version.active
                    and (not date_end or date_from <= date_end)
                    and (not date_start or date_to >= date_start)
                ):
                    price_version_list.append(version)

        return price_version_list

    def _get_general_price_version_list(self, cursor, uid, pricelist_list, date_from, date_to):
        """
        Some prices are calculated using other pricelists different from somenergia pricelists
        """
        pricelist_general = [item for item in pricelist_list if item.name == "TARIFAS ELECTRICIDAD"]

        general_price_version_list = []
        if pricelist_general:
            versions = pricelist_general[0].version_id
            for version in versions:
                date_start = version.date_start
                date_end = version.date_end
                if (
                    version.active
                    and (not date_end or date_from <= date_end)
                    and (not date_start or date_to >= date_start)
                ):
                    general_price_version_list.append(version)

        return general_price_version_list

    def _get_default_fiscal_position_id(self, cursor, uid, date_from, date_to):
        prop_obj = self.pool.get("ir.property")
        fp_obj = self.pool.get("account.fiscal.position")

        fiscal_position_data = []

        prop_id = prop_obj.search(
            cursor, uid, [("name", "=", "property_account_position"), ("res_id", "=", False)]
        )
        if isinstance(prop_id, list):
            prop_id = prop_id[0]
        prop = prop_obj.browse(cursor, uid, prop_id)
        if prop.value:
            fiscal_position_id = int(prop.value.split(",")[1])
            fiscal_position = fp_obj.browse(cursor, uid, fiscal_position_id)
            fiscal_position_data.append((date_from, date_to, fiscal_position))

        return fiscal_position_data

    def _get_fiscal_position_reduced(self, cursor, uid, max_power, date_from, date_to):
        conf_obj = self.pool.get("res.config")
        imd_obj = self.pool.get("ir.model.data")
        fp_obj = self.pool.get("account.fiscal.position")
        omie_obj = self.pool.get('giscedata.monthly.price.omie')

        fiscal_position_data = []

        iva_10_active = eval(conf_obj.get(
            cursor, uid, 'charge_iva_10_percent_when_available', '0'
        ))

        has_to_charge_iva_10 = False
        if iva_10_active:
            try:
                has_to_charge_iva_10 = omie_obj.has_to_charge_10_percent_requeriments_oficials(
                    cursor, uid, datetime.strftime(datetime.today(), '%Y-%m-%d'), max_power / 1000)
            except Exception:
                pass

        if has_to_charge_iva_10:
            start_date_iva_reduit = conf_obj.get(
                cursor, uid, "charge_iva_10_percent_when_start_date", "2021-06-01"
            )
            end_date_iva_reduit = conf_obj.get(
                cursor, uid, "charge_iva_10_percent_end_date", "2024-12-31"
            )
            fiscal_position_id = imd_obj.get_object_reference(
                cursor, uid, "som_polissa_condicions_generals", "fp_iva_reduit"
            )[1]
            fiscal_position = fp_obj.browse(cursor, uid, fiscal_position_id)
            fiscal_position_data.append(
                (start_date_iva_reduit, end_date_iva_reduit, fiscal_position)
            )

        return fiscal_position_data

    def _get_fiscal_position_igic(self, cursor, uid, date_from, date_to, home):
        """
        IGIC is different for individual living place or enterprise
        """
        conf_obj = self.pool.get("res.config")
        fp_obj = self.pool.get("account.fiscal.position")

        fiscal_position_data = []

        if not date_from and not date_to:
            date_from = date_to = datetime.today().strftime("%Y-%m-%d")

        taxes_ids_by_period = conf_obj.get(cursor, uid, "fiscal_position_igic", [])

        for start_date_igic, end_date_igic, home_igic_tax_id, industrial_igic_tax_id in eval(
            taxes_ids_by_period
        ):
            if end_date_igic >= date_from and start_date_igic <= date_to:
                fiscal_position_id = home_igic_tax_id if home else industrial_igic_tax_id
                fiscal_position = fp_obj.browse(cursor, uid, fiscal_position_id)
                fiscal_position_data.append((start_date_igic, end_date_igic, fiscal_position))

        return fiscal_position_data

    def _get_fiscal_position(
        self, cursor, uid, fiscal_position_id, date_from, date_to, max_power, municipi_id, home
    ):
        """
        Fiscal position depends on the contract.
        But when general prices are calculated fiscal position is different for CANARIAS(IGIC) and PENINSULA.
        Also because of a BOE fiscal position was reduced during some months.
        """  # noqa: E501
        municipi_obj = self.pool.get("res.municipi")
        fp_obj = self.pool.get("account.fiscal.position")

        date_to = datetime.today().strftime("%Y-%m-%d") if not date_to else date_to

        fiscal_position_data = []

        fiscal_position_reduced_data = self._get_fiscal_position_reduced(
            cursor, uid, max_power, date_from, date_to
        )
        fiscal_position_data.extend(fiscal_position_reduced_data)

        if not fiscal_position_reduced_data:
            if not fiscal_position_id:
                municipi = municipi_obj.browse(cursor, uid, municipi_id)
                if municipi.subsistema_id.code != "PE":
                    # IGIC
                    fiscal_position_igic_data = self._get_fiscal_position_igic(
                        cursor, uid, date_from, date_to, home
                    )
                    fiscal_position_data.extend(fiscal_position_igic_data)
                else:
                    fiscal_position_default_data = self._get_default_fiscal_position_id(
                        cursor, uid, date_from, date_to
                    )
                    fiscal_position_data.extend(fiscal_position_default_data)
            else:
                fiscal_position = fp_obj.browse(cursor, uid, fiscal_position_id)
                fiscal_position_data.append((date_from, date_to, fiscal_position))

        return fiscal_position_data

    def _get_reactiva_cosfi_prices(self, cursor, uid, pricelist, context=None):
        fact_obj = self.pool.get("giscedata.facturacio.facturador")

        price_cosfi = []

        for cosfi in self._cosfi:
            price = fact_obj.calc_cosfi_price(cursor, uid, cosfi[0], pricelist.id, context)
            price_cosfi.append({"cosfi": cosfi, "price": price})

        return price_cosfi

    def _get_reactiva_price(self, cursor, uid, general_price_version_list, price_version, context):
        """
        Energy reactive prices are calculated using a pricelist different from somenergia pricelists.
        general_price_version_list_in_range contains pricelist versions in the range of somenergia pricelist dates.
        """  # noqa: E501
        reactiva_prices = []
        general_price_version_list_in_range = [
            item
            for item in general_price_version_list
            if (
                not item.date_end
                or not price_version.date_start
                or price_version.date_start <= item.date_end
            )
            and (
                not item.date_start
                or not price_version.date_end
                or price_version.date_end >= item.date_start
            )
        ]

        for general_price_version in general_price_version_list_in_range:

            cosfi_items = self._get_reactiva_cosfi_prices(
                cursor, uid, general_price_version.pricelist_id, context=context
            )
            for cosfi_item in cosfi_items:
                cosfi_desc = general_price_version.name
                cosfi_value = cosfi_item["cosfi"][1]
                cosfi_price = cosfi_item["price"]

                reactiva_price = (cosfi_price, "kVArh", cosfi_desc, cosfi_value)
                reactiva_prices.append(reactiva_price)

        return reactiva_prices

    def _get_max_power_by_tariff(self, tariff_name):
        """
        Use enerdata module to obtain max_power of a tariff
        """
        tariff_max_power = None
        tarifa_enerdata = get_tariff_by_code(tariff_name)
        if tarifa_enerdata:
            tarifa_enerdata = tarifa_enerdata()
            tariff_max_power = tarifa_enerdata.get_max_power()
            tariff_max_power *= 1000
        return tariff_max_power

    def _combine_pricelist_fiscal_position(self, pricelists, fiscal_positions):
        """
        Fiscal_positions are necessary to calculate taxes of prodducts in a pricelist
        This fuction combine pricelists with fiscal_positions depending on dates
        """
        pricelist_data = []

        if fiscal_positions:
            ordered_fiscal_position = sorted(
                fiscal_positions, key=lambda element: (element[0], element[1])
            )
            pricelists.sort(key=lambda element: (element.date_start, element.date_end))

            for pl in pricelists:
                for fp_date_start, fp_date_end, fp in ordered_fiscal_position:
                    if fp_date_end >= pl.date_start or pl.date_end or fp_date_start <= pl.date_end:
                        fp = dict(fp=fp, fp_date_start=fp_date_start, fp_date_end=fp_date_end)

                        pricelist_data.append((pl, fp))
        else:
            for pl in pricelists:
                pricelist_data.append((pl, None))

        return pricelist_data

    def traceback_info(self, exception):
        import traceback
        import sys

        exc_type, exc_value, exc_tb = sys.exc_info()
        return traceback.format_exception(exc_type, exc_value, exc_tb)

    def get_tariff_prices_www(
        self,
        cursor,
        uid,
        tariff_id,
        municipi_id,
        max_power=None,
        fiscal_position_id=None,
        with_taxes=False,
        home=True,
        date_from=False,
        date_to=False,
        context=None,
    ):
        try:
            return self.get_tariff_prices_by_range(
                cursor,
                uid,
                tariff_id,
                municipi_id,
                max_power,
                fiscal_position_id,
                with_taxes,
                home,
                date_from,
                date_to,
                context,
            )
        except som_webforms_exceptions.SomWebformsException as e:
            return dict(
                error=e.text,
                error_code=e.code,
                trace=self.traceback_info(e),
            )

        except Exception as e:
            return dict(
                error=str(e),
                error_code="Unexpected",
                trace=self.traceback_info(e),
            )

    def get_tariff_prices_by_range(  # noqa: C901
        self,
        cursor,
        uid,
        tariff_id,
        municipi_id,
        max_power=None,
        fiscal_position_id=None,
        with_taxes=False,
        home=True,
        date_from=False,
        date_to=False,
        context=None,
    ):
        """
        Returns a dictionary with the prices of the given tariff.
        Example of return value:
        {
            'bo_social': {
                {'value': 0.123, 'uom': '€/dia'}
            },
            'comptador': {
                {'value': 0.123, 'uom': '€/mes'}
            },
            'te': {
                'P1': {'value': 0.123, 'uom': '€/KW dia'}
            },
            'tp': {
                'P1': {'value': 0.123, 'uom': '€/KW dia'},
                'P2': {'value': 0.234, 'uom': '€/KW dia'}
            },
            ...
        }

        """
        if context is None:
            context = {}
        context["pricelist_base_price"] = 0.0

        try:
            if isinstance(tariff_id, (list, tuple)):
                tariff_id = tariff_id[0]

            tariff_obj = self.pool.get("giscedata.polissa.tarifa")
            uom_obj = self.pool.get("product.uom")
            prod_obj = self.pool.get("product.product")

            # get default pricelist for this tariff
            tariff = tariff_obj.browse(cursor, uid, tariff_id)
            pricelist_list = tariff.llistes_preus_comptatibles

            today = datetime.today().strftime("%Y-%m-%d")
            if not date_from and not date_to:
                date_from = date_to = today

            som_price_version_list = self._get_som_price_version_list(
                cursor, uid, municipi_id, pricelist_list, date_from, date_to, context
            )

            if not som_price_version_list:
                raise som_webforms_exceptions.TariffNonExists()

            general_price_version_list = self._get_general_price_version_list(
                cursor, uid, pricelist_list, date_from, date_to
            )

            fiscal_positions_data = []
            if with_taxes:
                if not max_power:
                    max_power = self._get_max_power_by_tariff(tariff.name)

                fiscal_positions_data = self._get_fiscal_position(
                    cursor,
                    uid,
                    fiscal_position_id,
                    date_from,
                    date_to,
                    max_power,
                    municipi_id,
                    home,
                )

            som_price_list_version_data = self._combine_pricelist_fiscal_position(
                som_price_version_list, fiscal_positions_data
            )

            periodes_products = self.get_products(cursor, uid, tariff, context=None)

            price_by_date_range = {"current": {}, "history": []}
            for price_version, fiscal_position_data in som_price_list_version_data:

                context["date"] = price_version.date_start

                preus = {}  # dictionary to be returned

                product_price_list = price_version.pricelist_id

                fiscal_position = None
                if fiscal_position_data:
                    fiscal_position = fiscal_position_data["fp"]

                reactive_prices_without_taxes = self._get_reactiva_price(
                    cursor, uid, general_price_version_list, price_version, context
                )

                for item in price_version.items_id:

                    product_id = item.product_id.id

                    if product_id not in periodes_products.keys():
                        continue

                    name = periodes_products[product_id]["name"]

                    tipus_products = periodes_products[product_id]["products"]

                    for tipus_product in tipus_products:

                        tipus = tipus_product[0]
                        product_tipus_id = tipus_product[1]

                        if self._desc_tipus[tipus] not in preus:
                            preus[self._desc_tipus[tipus]] = {}

                        if tipus != "tr":
                            # taxes for gkwh are calculated later and taxes for autoconsum
                            # are not calculated
                            apply_taxes = with_taxes and tipus not in ["gkwh"]

                            value, discount, uom_id = product_price_list.get_atr_price(
                                tipus=tipus,
                                product_id=product_tipus_id,
                                fiscal_position=fiscal_position,
                                context=context,
                                with_taxes=apply_taxes,
                                direccio_pagament=None,
                                titular=None,
                            )

                        if tipus == "gkwh" and with_taxes:
                            tax_product = tipus_product[2]

                            value = prod_obj.add_taxes(
                                cursor,
                                uid,
                                tax_product,
                                value,
                                fiscal_position,
                                direccio_pagament=None,
                                titular=None,
                            )

                        reactive_prices = []
                        if tipus == "tr":
                            if with_taxes:
                                tax_product = tipus_product[2]

                                for reactive_price in reactive_prices_without_taxes:
                                    reactive_price_list = list(reactive_price)
                                    reactive_price_list[0] = prod_obj.add_taxes(
                                        cursor,
                                        uid,
                                        tax_product,
                                        reactive_price_list[0],
                                        fiscal_position,
                                        direccio_pagament=None,
                                        titular=None,
                                    )
                                    reactive_prices.append(tuple(reactive_price_list))
                            else:
                                reactive_prices = reactive_prices_without_taxes

                            for cosfi_price, unit, cosfi_desc, cosfi_value in reactive_prices:
                                if not cosfi_desc in preus[self._desc_tipus["tr"]]:  # noqa: E713
                                    preus[self._desc_tipus["tr"]][cosfi_desc] = {}

                                preus[self._desc_tipus["tr"]][cosfi_desc][cosfi_value] = {
                                    "value": round(cosfi_price, config.get("price_accuracy", 6)),
                                    "unit": "€/{}".format(unit),
                                }
                        else:
                            # units of measure
                            uom = uom_obj.browse(cursor, uid, uom_id)
                            preus[self._desc_tipus[tipus]][name] = {
                                "value": round(value, config.get("price_accuracy", 6)),
                                "unit": "€/{}".format(uom.name if uom.name != "PCE" else "kWh"),
                            }

                    value, uom = self.get_bo_social_price(
                        cursor,
                        uid,
                        product_price_list,
                        fiscal_position=fiscal_position,
                        with_taxes=with_taxes,
                        context=context,
                    )
                    preus["bo_social"] = {
                        "value": round(value, config.get("price_accuracy", 6)),
                        "unit": "€/{}".format(uom.name),
                    }

                    value, uom = self.get_comptador_price(
                        cursor,
                        uid,
                        product_price_list,
                        fiscal_position=fiscal_position,
                        with_taxes=with_taxes,
                        context=context,
                    )
                    preus["comptador"] = {
                        "value": round(value, config.get("price_accuracy", 6)),
                        "unit": "€{}".format(
                            ("/" + uom.name.split("/")[1]) if "/" in uom.name else ""
                        ),
                    }

                    preus["version_name"] = price_version.name
                    preus["start_date"] = price_version.date_start
                    preus["end_date"] = price_version.date_end
                    preus["fiscal_position"] = False
                    if fiscal_position_data:
                        preus["fiscal_position"] = {
                            "name": fiscal_position_data["fp"].name,
                            "date_from": fiscal_position_data["fp_date_start"],
                            "date_to": fiscal_position_data["fp_date_end"],
                        }

                if not price_version.date_end or price_version.date_end >= today:
                    price_by_date_range["current"] = preus
                else:
                    price_by_date_range["history"].append(preus)

            return price_by_date_range

        except som_webforms_exceptions.SomWebformsException as e:
            raise e
        except Exception as e:
            raise e

    def get_tariff_prices(  # noqa: C901
        self,
        cursor,
        uid,
        tariff_id,
        municipi_id,
        max_power=None,
        fiscal_position_id=None,
        with_taxes=False,
        date=False,
        context=None,
    ):
        """
        Returns a dictionary with the prices of the given tariff.
        Example of return value:
        {
            'bo_social': {
                {'value': 0.123, 'uom': '€/dia'}
            },
            'comptador': {
                {'value': 0.123, 'uom': '€/mes'}
            },
            'te': {
                'P1': {'value': 0.123, 'uom': '€/KW dia'}
            },
            'tp': {
                'P1': {'value': 0.123, 'uom': '€/KW dia'},
                'P2': {'value': 0.234, 'uom': '€/KW dia'}
            },
            ...
        }

        """
        if context is None:
            context = {}
        context["pricelist_base_price"] = 0.0

        if isinstance(tariff_id, (list, tuple)):
            tariff_id = tariff_id[0]

        tariff_obj = self.pool.get("giscedata.polissa.tarifa")
        uom_obj = self.pool.get("product.uom")
        prod_obj = self.pool.get("product.product")

        # get default pricelist for this tariff
        tariff = tariff_obj.browse(cursor, uid, tariff_id)
        pricelist_list = tariff.llistes_preus_comptatibles

        today = datetime.today().strftime("%Y-%m-%d")
        date_from = date_to = date
        if not date_from and not date_to:
            date_from = date_to = today

        som_price_version_list = self._get_som_price_version_list(
            cursor, uid, municipi_id, pricelist_list, date_from, date_to, context
        )

        if not som_price_version_list:
            raise osv.except_osv("Warning !", "Tariff pricelist not found")

        general_price_version_list = self._get_general_price_version_list(
            cursor, uid, pricelist_list, date_from, date_to
        )

        fiscal_positions_data = []
        if with_taxes:
            if not max_power:
                max_power = self._get_max_power_by_tariff(tariff.name)

            fiscal_positions_data = self._get_fiscal_position(
                cursor, uid, fiscal_position_id, date_from, date_to, max_power, municipi_id, True
            )

        som_price_list_version_data = self._combine_pricelist_fiscal_position(
            som_price_version_list, fiscal_positions_data
        )

        periodes_products = self.get_products(cursor, uid, tariff, context=None)

        for price_version, fiscal_position_data in som_price_list_version_data:

            context["date"] = price_version.date_start

            preus = {}  # dictionary to be returned

            product_price_list = price_version.pricelist_id

            fiscal_position = None
            if fiscal_position_data:
                fiscal_position = fiscal_position_data["fp"]

            reactive_prices_without_taxes = self._get_reactiva_price(
                cursor, uid, general_price_version_list, price_version, context
            )

            for item in price_version.items_id:

                product_id = item.product_id.id

                if product_id not in periodes_products.keys():
                    continue

                name = periodes_products[product_id]["name"]

                tipus_products = periodes_products[product_id]["products"]

                for tipus_product in tipus_products:

                    tipus = tipus_product[0]
                    product_tipus_id = tipus_product[1]

                    if tipus not in preus:
                        preus[tipus] = {}

                    if tipus != "tr":
                        # taxes for gkwh are calculated later and taxes for autoconsum
                        # are not calculated
                        apply_taxes = with_taxes and tipus not in ["gkwh"]

                        value, discount, uom_id = product_price_list.get_atr_price(
                            tipus=tipus,
                            product_id=product_tipus_id,
                            fiscal_position=fiscal_position,
                            context=context,
                            with_taxes=apply_taxes,
                            direccio_pagament=None,
                            titular=None,
                        )

                    if tipus == "gkwh" and with_taxes:
                        tax_product = tipus_product[2]

                        value = prod_obj.add_taxes(
                            cursor,
                            uid,
                            tax_product,
                            value,
                            fiscal_position,
                            direccio_pagament=None,
                            titular=None,
                        )

                    reactive_prices = []
                    if tipus == "tr":
                        if with_taxes:
                            tax_product = tipus_product[2]

                            for reactive_price in reactive_prices_without_taxes:
                                reactive_price_list = list(reactive_price)
                                reactive_price_list[0] = prod_obj.add_taxes(
                                    cursor,
                                    uid,
                                    tax_product,
                                    reactive_price_list[0],
                                    fiscal_position,
                                    direccio_pagament=None,
                                    titular=None,
                                )
                                reactive_prices.append(tuple(reactive_price_list))
                        else:
                            reactive_prices = reactive_prices_without_taxes

                        for cosfi_price, unit, cosfi_desc, cosfi_value in reactive_prices:
                            if not cosfi_desc in preus["tr"]:  # noqa: E713
                                preus["tr"][cosfi_desc] = {}

                            preus["tr"][cosfi_desc][cosfi_value] = {
                                "value": round(cosfi_price, config.get("price_accuracy", 6)),
                                "uom": "€/{}".format(unit),
                            }
                    else:
                        # units of measure
                        uom = uom_obj.browse(cursor, uid, uom_id)
                        preus[tipus][name] = {
                            "value": round(value, config.get("price_accuracy", 6)),
                            "uom": "€/{}".format(uom.name if uom.name != "PCE" else "kWh"),
                        }

                value, uom = self.get_bo_social_price(
                    cursor,
                    uid,
                    product_price_list,
                    fiscal_position=fiscal_position,
                    with_taxes=with_taxes,
                    context=context,
                )
                preus["bo_social"] = {
                    "value": round(value, config.get("price_accuracy", 6)),
                    "uom": "€/{}".format(uom.name),
                }

                value, uom = self.get_comptador_price(
                    cursor,
                    uid,
                    product_price_list,
                    fiscal_position=fiscal_position,
                    with_taxes=with_taxes,
                    context=context,
                )
                preus["comptador"] = {
                    "value": round(value, config.get("price_accuracy", 6)),
                    "uom": "€{}".format(("/" + uom.name.split("/")[1]) if "/" in uom.name else ""),
                }

                preus["version_name"] = price_version.name
                preus["start_date"] = price_version.date_start
                preus["end_date"] = price_version.date_end

        return preus

    def _validate_modcons(self, modcon_data):
        """
        Validate that modcon_data are continuous.
        date_start of next modcon_data is equal to
        date_end of current modcon plus 1 day
        """
        consistent_data = True
        ant = modcon_data[0]

        for modcon in modcon_data[1:]:
            next_day = datetime.strptime(ant[4], "%Y-%m-%d") + timedelta(days=1)
            initial_day = datetime.strptime(modcon[3], "%Y-%m-%d")
            if initial_day == next_day:
                ant = modcon
            else:
                consistent_data = False
                break
        return consistent_data

    def _get_simulation_days_in_month(self, context=None):
        if context is None:
            context = {}
        anchor_date = context.get("date") or datetime.today().strftime("%Y-%m-%d")
        date_obj = datetime.strptime(anchor_date, "%Y-%m-%d")
        return calendar.monthrange(date_obj.year, date_obj.month)[1]

    def _round_2(self, value):
        return float(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))

    def _get_simulation_inputs_by_polissa(
        self, cursor, uid, polissa_id, context
    ):
        incomplete = som_webforms_exceptions.IncompleteSimulationPolicy
        if not polissa_id:
            raise incomplete()

        policy_obj = self.pool.get("giscedata.polissa")
        policy_ids = policy_obj.search(
            cursor, uid, [("id", "=", polissa_id)], context=context
        )
        if not policy_ids:
            raise incomplete()

        policy = policy_obj.browse(cursor, uid, policy_ids[0], context=context)
        tariff = policy.tarifa
        cups = policy.cups
        municipality = cups and cups.id_municipi
        subsystem = municipality and municipality.subsistema_id
        cnae = policy.cnae
        mode = policy.mode_facturacio
        power_periods = policy.potencies_periode
        if not all(
            (tariff, cups, municipality, subsystem, cnae, cnae and cnae.name, mode, power_periods)
        ):
            raise incomplete()

        powers = {}
        for power_period in power_periods:
            period = power_period.periode_id
            if not period or not period.name or power_period.potencia is None:
                raise incomplete()
            try:
                power_kw = float(power_period.potencia)
            except (TypeError, ValueError):
                raise incomplete()
            powers[period.name.lower()] = power_kw * 1000

        pricelists = {"atr": "periods", "index": "index"}
        if mode not in pricelists:
            raise som_webforms_exceptions.InvalidSimulationPricelist()

        fiscal_position = policy.fiscal_position_id
        fiscal_position_id = fiscal_position.id if fiscal_position else False
        max_power_kw = max([power / 1000.0 for power in powers.values()])
        home = not fiscal_position and cnae.name == "9820" and max_power_kw < 10
        return (
            tariff.id,
            municipality.id,
            powers,
            pricelists[mode],
            fiscal_position_id,
            home,
        )

    def _calculate_simulation_www(
        self,
        cursor,
        uid,
        tariff_id,
        municipi_id,
        powers,
        pricelist,
        fiscal_position=None,
        with_taxes=None,
        home=None,
        context=None,
    ):
        if context is None:
            context = {}

        if pricelist not in ["index", "periods"]:
            raise som_webforms_exceptions.InvalidSimulationPricelist()

        powers = dict((period.lower(), power) for period, power in powers.items())
        power_values = [float(power) for power in powers.values() if power is not None]
        max_power = max(power_values) if power_values else 0.0
        max_power_kw = max_power / 1000.0
        if max_power_kw < 1 or max_power_kw > 100:
            raise som_webforms_exceptions.InvalidSimulationPowers()

        consumption_obj = self.pool.get("som.annual.consumption.estimate")
        coeff_obj = self.pool.get("som.annual.coefficient")
        avg_price_obj = self.pool.get("som.last.month.average.price")

        tariff = "2.0TD" if max_power <= 15000 else "3.0TD"
        coeff_tariff = tariff + "_" + pricelist

        coeff = coeff_obj.get_current_coefficient(cursor, uid, coeff_tariff, context=context)
        if not coeff:
            raise som_webforms_exceptions.MissingSimulationConfig()

        annual_kwh = consumption_obj.get_consumption_by_power(
            cursor, uid, max_power_kw, context=context
        )
        if annual_kwh is False:
            raise som_webforms_exceptions.MissingSimulationConfig()

        monthly_kwh = annual_kwh / 12.0
        if pricelist == 'index':
            p1_kwh = monthly_kwh * coeff["p1_ratio"]
            p2_kwh = monthly_kwh * coeff["p2_ratio"]
            p3_kwh = monthly_kwh * coeff["p3_ratio"]
            p4_kwh = monthly_kwh * coeff["p4_ratio"]
            p5_kwh = monthly_kwh * coeff["p5_ratio"]
            p6_kwh = monthly_kwh * coeff["p6_ratio"]

        if pricelist == 'periods':
            p1_kwh = annual_kwh * coeff["p1_ratio"]
            p2_kwh = annual_kwh * coeff["p2_ratio"]
            p3_kwh = annual_kwh * coeff["p3_ratio"]
            p4_kwh = annual_kwh * coeff["p4_ratio"]
            p5_kwh = annual_kwh * coeff["p5_ratio"]
            p6_kwh = annual_kwh * coeff["p6_ratio"]

        anchor_date = context.get("date") or datetime.today().strftime("%Y-%m-%d")
        range_context = context.copy()
        price_data = self.get_tariff_prices_by_range(
            cursor,
            uid,
            tariff_id,
            municipi_id,
            max_power,
            fiscal_position,
            with_taxes,
            home,
            anchor_date,
            anchor_date,
            context=range_context,
        )

        current = price_data.get("current", {})

        if pricelist == "index":
            avg_price = avg_price_obj.get_current_price(
                cursor, uid, tariff, "index", context=context)
            if not avg_price:
                raise som_webforms_exceptions.MissingSimulationConfig()
            energy_eur = (
                p1_kwh * avg_price["p1_price"]
                + p2_kwh * avg_price["p2_price"]
                + p3_kwh * avg_price["p3_price"]
                + p4_kwh * avg_price["p4_price"]
                + p5_kwh * avg_price["p5_price"]
                + p6_kwh * avg_price["p6_price"]
            )

        if pricelist == "periods":
            avg_price = avg_price_obj.get_current_price(
                cursor, uid, tariff, "ssaa", context=context)
            if not avg_price:
                raise som_webforms_exceptions.MissingSimulationConfig()
            energy_eur = (
                p1_kwh * ((current.get("energia", {}).get("P1", {})
                           ).get("value", 0.0) + avg_price["p1_price"])
                + p2_kwh * ((current.get("energia", {}).get("P2", {})
                             ).get("value", 0.0) + avg_price["p2_price"])
                + p3_kwh * ((current.get("energia", {}).get("P3", {})
                             ).get("value", 0.0) + avg_price["p3_price"])
                + p4_kwh * ((current.get("energia", {}).get("P4", {})
                             ).get("value", 0.0) + avg_price["p4_price"])
                + p5_kwh * ((current.get("energia", {}).get("P5", {})
                             ).get("value", 0.0) + avg_price["p5_price"])
                + p6_kwh * ((current.get("energia", {}).get("P6", {})
                             ).get("value", 0.0) + avg_price["p6_price"])
            )
            energy_eur = energy_eur / 12

        power_prices = current.get("potencia", {})
        days_in_month = self._get_simulation_days_in_month(context={"date": anchor_date})

        power_eur = 0.0
        for period_name, period_info in power_prices.items():
            period_kw = float(powers.get(period_name.lower()) or 0.0) / 1000.0
            power_eur += period_kw * period_info["value"] * days_in_month

        # comprovar quin import retorna 3.0 sobretot
        meter_eur = current.get("comptador", {}).get("value", 0.0)
        social_bonus_eur = current.get("bo_social", {}).get("value", 0.0) * days_in_month

        energy_eur = self._round_2(energy_eur)
        power_eur = self._round_2(power_eur)
        meter_eur = self._round_2(meter_eur)
        social_bonus_eur = self._round_2(social_bonus_eur)

        total_eur = energy_eur + power_eur + meter_eur + social_bonus_eur

        return {
            "estimated_monthly_kwh": int(round(monthly_kwh)),
            "estimated_monthly_total_eur": float(self._round_2(total_eur)),
            "breakdown": {
                "energy_eur": float(energy_eur),
                "power_eur": float(power_eur),
                "meter_eur": float(meter_eur),
                "social_bonus_eur": float(social_bonus_eur),
                "taxes_applied": bool(with_taxes),
            },
        }

    def get_simulation_www(
        self,
        cursor,
        uid,
        tariff_id,
        municipi_id,
        powers,
        pricelist,
        fiscal_position=None,
        with_taxes=None,
        home=None,
        context=None,
    ):
        return self._calculate_simulation_www(
            cursor,
            uid,
            tariff_id,
            municipi_id,
            powers,
            pricelist,
            fiscal_position,
            with_taxes,
            home,
            context,
        )

    def get_simulation_by_polissa_www(
        self, cursor, uid, polissa_id, with_taxes=None, context=None
    ):
        inputs = self._get_simulation_inputs_by_polissa(
            cursor, uid, polissa_id, context
        )
        return self._calculate_simulation_www(
            cursor,
            uid,
            inputs[0],
            inputs[1],
            inputs[2],
            inputs[3],
            inputs[4],
            with_taxes,
            inputs[5],
            context,
        )

    def _get_dades_modcontractuals(self, modcon_data):
        """
        modcon_data format: (tariff_id, fiscal_position_id, potencia, date_start, date_end)
        Order contract modifications by date_start and date_end
        Validate that contract modifications are continuous
        Reduce contract modifications: while tariff_id, fiscal_postion_id and potencia remain the same
            modify date_end. For example:
            input:
                (43, False, 3.4, '2021-06-01', '2023-11-21'),
                (1, False, 3.4, '2019-09-02', '2021-05-31'),
                (1, False, 6.6, '2014-12-17', '2019-09-01'),
                (1, False, 6.6, '2014-09-17', '2014-12-16'),
                (1, False, 6.6, '2011-11-22', '2014-09-16')
            output:
                (43, False, 3.4, '2021-06-01', '2023-11-21'),
                (1, False, 3.4, '2019-09-02', '2021-05-31'),
                (1, False, 6.6, '2011-11-22', '2019-09-01')
        """  # noqa: E501
        ordered_modcon_data = sorted(modcon_data, key=lambda element: (element[3], element[4]))

        consistent_data = self._validate_modcons(ordered_modcon_data)

        if not consistent_data:
            raise som_webforms_exceptions.InvalidModcons()

        reduced_modcon_data = []
        if consistent_data:
            ant = list(ordered_modcon_data[0])
            last = list(ordered_modcon_data[-1])
            for c in ordered_modcon_data:
                if len(set(list(c)[0:3] + list(ant)[0:3])) == 3:
                    ant[4] = c[4]
                    continue
                reduced_modcon_data.append(tuple(ant))
                ant = list(c)

            if len(set(list(last)[0:3] + list(ant)[0:3])) == 3:
                ant[4] = last[4]
            reduced_modcon_data.append(tuple(ant))

        return reduced_modcon_data

    def get_tariff_prices_by_contract_id_www(
        self, cursor, uid, contract_id, with_taxes=False, context=None
    ):
        try:
            return self.get_tariff_prices_by_contract_id(
                cursor, uid, contract_id, with_taxes, context
            )
        except som_webforms_exceptions.SomWebformsException as e:
            return dict(
                error=e.text,
                error_code=e.code,
                trace=self.traceback_info(e),
            )

        except Exception as e:
            return dict(
                error=str(e),
                error_code="Unexpected",
                trace=self.traceback_info(e),
            )

    def get_tariff_prices_by_contract_id(
        self, cursor, uid, contract_id, with_taxes=False, context=None
    ):
        """
        Return today's prices for the contract's active contractual modification.
        Format of return value:
            key: active tariff_id
            values: a dictionary with 'current' and 'history' items
            'current': can be {} or prices of current price list
            'history': always an empty list
        """
        pol_obj = self.pool.get("giscedata.polissa")
        rp_obj = self.pool.get("res.partner")

        try:
            polissa = pol_obj.browse(cursor, uid, contract_id)

            municipi_id = polissa.titular.address[0].id_municipi.id
            home = rp_obj.is_enterprise_vat(polissa.titular.vat)
            modcontractual = polissa.modcontractual_activa

            if not modcontractual:
                raise som_webforms_exceptions.ContractWithoutModcons()

            tariff_id = modcontractual.tarifa.id
            fiscal_position_id = (
                modcontractual.fiscal_position_id.id if modcontractual.fiscal_position_id else False
            )
            max_power = modcontractual.potencia * 1000 if modcontractual.potencia else 10000
            today = datetime.today().strftime("%Y-%m-%d")

            price_by_date_range = self.get_tariff_prices_by_range(
                cursor,
                uid,
                tariff_id,
                municipi_id,
                max_power,
                fiscal_position_id,
                with_taxes,
                home,
                today,
                today,
                (context or {}).copy(),
            )

            return {
                str(tariff_id): {
                    "current": price_by_date_range["current"],
                    "history": [],
                }
            }

        except som_webforms_exceptions.SomWebformsException as e:
            raise e
        except Exception as e:
            raise e

    def get_last_month_average_prices_www(
        self, cursor, uid, tariff, price_type, context=None
    ):
        """Return the latest stored averages in EUR/kWh, without adding taxes.

        The date is the stored price date, not necessarily the previous month.
        Each of the six periods contains value and uom (EUR/kWh), including
        zero prices. No internal IDs are exposed. Errors follow the other
        webforms price helpers.
        """
        try:
            if tariff not in ("2.0TD", "3.0TD"):
                raise som_webforms_exceptions.InvalidAveragePriceTariff()
            if price_type not in ("index", "ssaa"):
                raise som_webforms_exceptions.InvalidAveragePriceType()

            average_price_obj = self.pool.get("som.last.month.average.price")
            average = average_price_obj.get_current_price(
                cursor, uid, tariff, price_type, context=context
            )
            if not average:
                raise som_webforms_exceptions.MissingSimulationConfig()

            return {
                "tariff": average["tariff"],
                "type": average["type"],
                "date": average["date"],
                "prices": dict(
                    ("P%d" % period, {
                        "value": average["p%d_price" % period],
                        "uom": u"€/kWh",
                    })
                    for period in range(1, 7)
                ),
            }
        except som_webforms_exceptions.SomWebformsException as e:
            return dict(
                error=e.text,
                error_code=e.code,
                trace=self.traceback_info(e),
            )
        except Exception as e:
            return dict(
                error=str(e),
                error_code="Unexpected",
                trace=self.traceback_info(e),
            )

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


GiscedataPolissaTarifa()
