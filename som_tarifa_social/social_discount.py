# -*- coding: utf-8 -*-
from __future__ import absolute_import, division

from decimal import Decimal


class SocialDiscount(object):
    """Price-list discount in EUR/kWh shared by invoices and contracts."""

    def __init__(self, pool, cursor, uid):
        self.pool = pool
        self.cursor = cursor
        self.uid = uid

    def _rule(self, pricelist, product, start, end, allow_surcharge=False):
        """Prove a single product-specific rule under core price_get ordering.

        Core price_get exposes prices, not selected rule IDs. Do not emulate
        category/template matching here: earlier generic or qualified rules are unknown.
        A version boundary anywhere in the chain also makes the amount unknown.
        """
        version_obj = self.pool.get("product.pricelist.version")
        versions = version_obj.search(self.cursor, self.uid, [
            ("pricelist_id", "=", pricelist.id),
            ("active", "=", True),
            "|", ("date_start", "=", False), ("date_start", "<=", end),
            "|", ("date_end", "=", False), ("date_end", ">=", start),
        ], context={"active_test": False})
        if len(versions) != 1 or pricelist.currency_id.name != "EUR":
            return None
        version = version_obj.browse(self.cursor, self.uid, versions[0])
        if ((version.date_start and version.date_start > start)
                or (version.date_end and version.date_end < end)):
            return None
        candidates = []
        generic = []
        for item in version.items_id:
            if not item.product_id:
                generic.append(item)
                continue
            if item.product_id.id != product.id:
                continue
            if item.min_quantity > 1 or item.product_tmpl_id or item.categ_id:
                return None
            candidates.append(item)
        candidates.sort(key=lambda item: item.sequence)
        if not candidates:
            return None
        if len(candidates) > 1 and candidates[0].sequence == candidates[1].sequence:
            return None
        rule = candidates[0]
        if any(item.sequence <= rule.sequence for item in generic):
            return None
        if any([rule.price_round, rule.price_min_margin, rule.price_max_margin]):
            return None
        surcharge = Decimal(str(rule.price_surcharge or 0))
        fraction = Decimal(str(rule.price_discount or 0))
        if not surcharge.is_finite() or not fraction.is_finite():
            return None
        if surcharge and (not allow_surcharge or surcharge > 0 or fraction != 0):
            return None
        return rule

    def _prices(self, pricelist, product, start, end, visited, social_prices):
        """Return pre-discount base and engine price for a validated dated chain."""
        if pricelist.id in visited or (visited and pricelist.id in social_prices):
            return None
        rule = self._rule(
            pricelist, product, start, end, allow_surcharge=not visited)
        if rule is None:
            return None
        fraction = Decimal(str(rule.price_discount or 0))
        if not fraction.is_finite() or not Decimal("-1") <= fraction <= 0:
            return None
        if rule.base == -3:
            base = Decimal(str(rule.base_price))
        elif rule.base == -1 and rule.base_pricelist_id:
            prices = self._prices(
                rule.base_pricelist_id, product, start, end,
                visited + [pricelist.id], social_prices)
            base = prices[1] if prices is not None else None
        else:
            return None
        if base is None or not base.is_finite() or base < 0:
            return None
        expected = base * (1 + fraction) + Decimal(str(rule.price_surcharge or 0))
        if expected < 0:
            return None
        pricelist_obj = self.pool.get("product.pricelist")
        actual = pricelist_obj.price_get(
            self.cursor, self.uid, [pricelist.id], product.id, 1,
            context={"date": end})[pricelist.id]
        if actual is False or actual is None:
            return None
        actual = Decimal(str(actual))
        if not actual.is_finite() or abs(actual - expected) > Decimal("0.000000000001"):
            return None
        return base, actual

    def amount(self, pricelist, tarifa, mode, start, end, manual_k=False):
        """Return an exact decimal string, or None when no rule can be proven.

        Only mapped social prices with an explicit P1/K rule and stable
        effective versions are supported. Manual K, competing generic rules, dynamic or
        product-field bases, rounding, margins and base-chain surcharges remain unknown.
        """
        if not start or not end or start > end:
            return None
        polissa_obj = self.pool.get("giscedata.polissa")
        mapping = polissa_obj.mapping_tarifa_social(
            self.cursor, self.uid)
        if not pricelist or pricelist.id not in mapping.values():
            return None
        indexed = mode == "index"
        if indexed and manual_k:
            return None
        if mode not in ("atr", "index"):
            return None
        imd_obj = self.pool.get("ir.model.data")
        if indexed:
            product_id = imd_obj.get_object_reference(
                self.cursor, self.uid, "giscedata_facturacio_indexada", "product_factor_k")[1]
        else:
            tarifa_obj = self.pool.get("giscedata.polissa.tarifa")
            products = tarifa_obj.get_periodes_producte(
                self.cursor, self.uid, tarifa.id, "te")
            product_id = products.get("P1")
        if not product_id:
            return None
        product_obj = self.pool.get("product.product")
        product = product_obj.browse(self.cursor, self.uid, product_id)
        rule = self._rule(
            pricelist, product, start, end,
            allow_surcharge=True)
        if rule is None:
            return None
        # Never take an already socially discounted price as the base.
        if rule.base == -1:
            ordinary = [key for key, value in mapping.items() if value == pricelist.id]
            if not rule.base_pricelist_id or rule.base_pricelist_id.id not in ordinary:
                return None
        prices = self._prices(
            pricelist, product, start, end, [], mapping.values())
        if prices is None:
            return None
        base = prices[0]
        discount = abs(Decimal(str(rule.price_discount or 0)) * base
                       + Decimal(str(rule.price_surcharge or 0)))
        if indexed:
            # The K product price is EUR/kWh; the policy coefficient is EUR/MWh.
            amount = discount
        else:
            kwh_id = imd_obj.get_object_reference(
                self.cursor, self.uid, "giscedata_polissa", "uom_eneg_elec")[1]
            source_uom = product.uos_id or product.uom_id
            uom_obj = self.pool.get("product.uom")
            kwh = uom_obj.browse(self.cursor, self.uid, kwh_id)
            if source_uom.category_id.id != kwh.category_id.id:
                return None
            amount = discount
            source_factor = Decimal(str(source_uom.factor_inv_data or source_uom.factor))
            target_factor = Decimal(str(kwh.factor_inv_data or kwh.factor))
            if (not source_factor.is_finite() or not target_factor.is_finite()
                    or source_factor <= 0 or target_factor <= 0):
                return None
            # Match _compute_price's UOM ratio, without its six-digit financial
            # rounding: a positive metadata discount must never become zero.
            amount = (amount / source_factor if source_uom.factor_inv_data
                      else amount * source_factor)
            amount = (amount * target_factor if kwh.factor_inv_data
                      else amount / target_factor)
        return format(amount.normalize(), "f")
