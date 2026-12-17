# -*- coding: utf-8 -*-
from __future__ import absolute_import

from destral import testing
from osv import osv


class TestContractConditions(testing.OOTestCaseWithCursor):
    def setUp(self):
        super(TestContractConditions, self).setUp()
        pool = self.openerp.pool
        self.social = pool.get("som.polissa.tarifa.social")
        self.pol = pool.get("giscedata.polissa")
        ref = pool.get("ir.model.data").get_object_reference
        self.pol_id = ref(
            self.cursor, self.uid, "giscedata_polissa", "polissa_tarifa_018"
        )[1]
        self.category = ref(
            self.cursor, self.uid, "som_tarifa_social", "categ_tarifa_social"
        )[1]
        self.prices = self.pol.mapping_tarifa_social(self.cursor, self.uid)
        self.regular = next(iter(self.prices))
        self.company = "ESG12345674"
        self.individual = "ES12345678Z"

    def conditions(self, price, vat):
        return self.social.get_contract_conditions(
            self.cursor, self.uid, self.pol_id, price, vat
        )

    def add_category(self):
        self.pol.write(self.cursor, self.uid, self.pol_id, {"category_id": [(4, self.category)]})

    def test_social_prices_take_precedence_over_category(self):
        self.add_category()
        for price in self.prices.values():
            self.assertEqual(self.conditions(price, self.individual), {"variant": "domestic"})
            self.assertEqual(self.conditions(price, self.company), {"variant": "foundation_form"})

    def test_regular_price_requires_company_and_category(self):
        self.assertFalse(self.conditions(self.regular, self.company))
        self.add_category()
        self.assertFalse(self.conditions(self.regular, self.individual))

    def test_eie_uses_policy_energy(self):
        self.add_category()
        self.social.create(self.cursor, self.uid, {"pol_id": self.pol_id, "kwh": 1234.5})
        self.assertEqual(
            self.conditions(self.regular, self.company),
            {"variant": "foundation_eie", "kwh": 1234.5},
        )

    def test_missing_energy_blocks_incomplete_contract(self):
        self.add_category()
        with self.assertRaises(osv.except_osv):
            self.conditions(self.regular, self.company)
