# -*- coding: utf-8 -*-
from __future__ import absolute_import

from destral import testing
from destral.transaction import Transaction
from giscedata_polissa.giscedata_polissa import CONTRACT_STATES, CONTRACT_STATES_ACTIVE


class TestSomWebformsHelpersPolissa(testing.OOTestCase):
    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user

        self.polissa_obj = self.openerp.pool.get("giscedata.polissa")
        self.helper_obj = self.openerp.pool.get("som.polissa.webforms.helpers")
        self.imd_obj = self.openerp.pool.get("ir.model.data")

    def tearDown(self):
        self.txn.stop()

    def _open_polissa(self, xml_ref):
        polissa_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_polissa", xml_ref
        )[1]

        self.polissa_obj.send_signal(self.cursor, self.uid, [polissa_id], ["validar", "contracte"])

        return polissa_id

    def test_www_get_iban(self):
        polissa_id = self._open_polissa("polissa_domestica_0100")
        result = self.helper_obj.www_get_iban(self.cursor, self.uid, polissa_id)
        self.assertEqual(result, "**** **** **** **** **** 9397")

    def test_www_check_iban(self):
        correct_iban = "ES3120170806126133002095"
        incorrect_iban = "ES2222170806122222222222"
        result = self.helper_obj.www_check_iban(self.cursor, self.uid, correct_iban)
        self.assertEqual(result, correct_iban)
        result = self.helper_obj.www_check_iban(self.cursor, self.uid, incorrect_iban)
        self.assertEqual(result, False)

    def test_www_set_iban(self):
        polissa_id = self._open_polissa("polissa_domestica_0100")
        new_iban = "ES31 2017 0806 1261 3300 2095"
        self.helper_obj.www_set_iban(self.cursor, self.uid, polissa_id, new_iban)
        new_iban_pol = self.polissa_obj.read(self.cursor, self.uid, polissa_id, ["bank"])["bank"][1]
        self.assertEqual(new_iban_pol, new_iban)

    def _active_contract_fixture(self):
        polissa_id = self.imd_obj.get_object_reference(
            self.cursor, self.uid, "som_polissa", "polissa_domestica_0100"
        )[1]
        self.polissa_obj.write(
            self.cursor, self.uid, [polissa_id], {"state": "activa"}
        )
        polissa = self.polissa_obj.read(
            self.cursor, self.uid, polissa_id, ["titular", "pagador"]
        )
        partner_obj = self.openerp.pool.get("res.partner")
        vat = partner_obj.read(
            self.cursor, self.uid, polissa["titular"][0], ["vat"]
        )["vat"]
        return polissa_id, polissa, vat

    def test_www_has_active_contract_for_each_active_state(self):
        polissa_id, _, vat = self._active_contract_fixture()
        for state in CONTRACT_STATES_ACTIVE:
            self.polissa_obj.write(
                self.cursor, self.uid, [polissa_id], {"state": state}
            )
            self.assertIs(
                self.helper_obj.www_has_active_contract(self.cursor, self.uid, vat),
                True,
                state,
            )

    def test_www_has_active_contract_excludes_other_states(self):
        polissa_id, _, vat = self._active_contract_fixture()
        for state, _ in CONTRACT_STATES:
            if state in CONTRACT_STATES_ACTIVE:
                continue
            self.polissa_obj.write(
                self.cursor, self.uid, [polissa_id], {"state": state}
            )
            self.assertIs(
                self.helper_obj.www_has_active_contract(self.cursor, self.uid, vat),
                False,
                state,
            )

    def test_www_has_active_contract_normalizes_vat(self):
        _, _, vat = self._active_contract_fixture()
        for value in (vat, vat[2:], vat.lower(), " es {} ".format(vat[2:].lower())):
            self.assertIs(
                self.helper_obj.www_has_active_contract(self.cursor, self.uid, value),
                True,
                value,
            )

    def test_www_has_active_contract_requires_exact_vat(self):
        _, _, vat = self._active_contract_fixture()
        for value in (vat[:-1], vat + "0", vat[2:-1], "%", "_"):
            self.assertIs(
                self.helper_obj.www_has_active_contract(self.cursor, self.uid, value),
                False,
                value,
            )

    def test_www_has_active_contract_rejects_empty_vat(self):
        for value in (None, False, "", " ", "ES"):
            self.assertIs(
                self.helper_obj.www_has_active_contract(self.cursor, self.uid, value),
                False,
            )

    def test_www_has_active_contract_excludes_payer_only(self):
        _, polissa, _ = self._active_contract_fixture()
        partner_obj = self.openerp.pool.get("res.partner")
        payer_vat = partner_obj.read(
            self.cursor, self.uid, polissa["pagador"][0], ["vat"]
        )["vat"]
        self.assertTrue(payer_vat)
        self.assertNotEqual(polissa["titular"][0], polissa["pagador"][0])
        self.polissa_obj.write(
            self.cursor,
            self.uid,
            self.polissa_obj.search(
                self.cursor, self.uid, [("titular", "=", polissa["pagador"][0])]
            ),
            {"state": "baixa"},
        )
        self.assertIs(
            self.helper_obj.www_has_active_contract(self.cursor, self.uid, payer_vat),
            False,
        )

    def test_www_has_active_contract_for_partner_without_contracts(self):
        partner_obj = self.openerp.pool.get("res.partner")
        partner_obj.create(
            self.cursor, self.uid, {"name": "Partner without contracts", "vat": "ES12345678Z"}
        )
        self.assertIs(
            self.helper_obj.www_has_active_contract(self.cursor, self.uid, "12345678Z"),
            False,
        )

    def test_www_has_active_contract_for_unknown_vat(self):
        partner_obj = self.openerp.pool.get("res.partner")
        vat = "ES18441844F"
        self.assertFalse(partner_obj.search(self.cursor, self.uid, [("vat", "=", vat)]))
        self.assertIs(
            self.helper_obj.www_has_active_contract(self.cursor, self.uid, vat),
            False,
        )
