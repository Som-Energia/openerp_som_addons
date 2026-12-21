# -*- coding: utf-8 -*-
from __future__ import absolute_import

import mock
from cups_base.cups_base import CupsBase
from destral import testing

from .base_som_lead_www import BaseSomLeadWwwTest


class TestCupsCadastre(testing.OOTestCaseWithCursor):
    def setUp(self):
        super(TestCupsCadastre, self).setUp()
        self.cups_obj = self.openerp.pool.get("giscedata.cups.ps")
        self.cups_ids = [42]

    def test_dry_run_does_not_call_cadastre(self):
        context = {"is_dry_run": True, "lang": "ca_ES"}

        with mock.patch.object(CupsBase, "update_dir_from_ref") as update:
            result = self.cups_obj.update_dir_from_ref(
                self.cursor, self.uid, self.cups_ids, context=context
            )

        self.assertIs(result, False)
        update.assert_not_called()
        self.assertEqual(context, {"is_dry_run": True, "lang": "ca_ES"})

    def test_normal_run_delegates_to_cadastre(self):
        context = {"lang": "ca_ES"}

        with mock.patch.object(
            CupsBase, "update_dir_from_ref", return_value="cadastre-result"
        ) as update:
            result = self.cups_obj.update_dir_from_ref(
                self.cursor, self.uid, self.cups_ids, context=context
            )

        update.assert_called_once_with(
            self.cursor, self.uid, self.cups_ids, context=context
        )
        self.assertEqual(result, "cadastre-result")
        self.assertEqual(context, {"lang": "ca_ES"})

    def test_false_dry_run_flag_still_calls_cadastre(self):
        context = {"is_dry_run": False}

        with mock.patch.object(CupsBase, "update_dir_from_ref") as update:
            self.cups_obj.update_dir_from_ref(
                self.cursor, self.uid, self.cups_ids, context=context
            )

        update.assert_called_once_with(
            self.cursor, self.uid, self.cups_ids, context=context
        )

    def test_missing_context_still_calls_cadastre(self):
        with mock.patch.object(CupsBase, "update_dir_from_ref") as update:
            self.cups_obj.update_dir_from_ref(
                self.cursor, self.uid, self.cups_ids
            )

        update.assert_called_once_with(
            self.cursor, self.uid, self.cups_ids, context={}
        )

    def test_normal_run_does_not_swallow_cadastre_errors(self):
        with mock.patch.object(
            CupsBase, "update_dir_from_ref", side_effect=RuntimeError("Cadastre unavailable")
        ):
            with self.assertRaises(RuntimeError):
                self.cups_obj.update_dir_from_ref(
                    self.cursor, self.uid, self.cups_ids
                )


class TestLeadCadastreDryRun(BaseSomLeadWwwTest):
    def setUp(self):
        super(TestLeadCadastreDryRun, self).setUp()
        self.cups_obj = self.get_model("giscedata.cups.ps")
        self.lead_obj = self.get_model("giscedata.crm.lead")
        self.www_obj = self.get_model("som.lead.www")
        self.get_model("res.config").set(
            self.cursor, self.uid, "rellenar_datos_catastro_al_crear_cups", "1"
        )
        self.cups_domain = [
            ("name", "like", self._basic_values["contract_info"]["cups"])
        ]
        self.assertFalse(self.cups_obj.search(
            self.cursor, self.uid, self.cups_domain
        ))

    def test_validation_skips_cadastre_but_real_activation_calls_it(self):
        with mock.patch.object(
            CupsBase, "update_dir_from_ref", side_effect=RuntimeError("Cadastre unavailable")
        ) as update:
            result = self.www_obj.create_lead(
                self.cursor, self.uid, self._basic_values
            )

            self.assertFalse(result["error"])
            update.assert_not_called()
            self.assertFalse(self.cups_obj.search(
                self.cursor, self.uid, self.cups_domain
            ))

            self.www_obj.activate_lead_sync(
                self.cursor, self.uid, result["lead_id"]
            )

        update.assert_called_once()
        lead = self.lead_obj.browse(
            self.cursor, self.uid, result["lead_id"]
        )
        self.assertTrue(lead.polissa_id)
        self.assertEqual(
            lead.polissa_id.cups.name[:20], self._basic_values["contract_info"]["cups"]
        )

    def test_contract_pdf_skips_cadastre_and_rolls_back_entities(self):
        result = self.www_obj.create_lead(
            self.cursor, self.uid, self._basic_values
        )
        self.assertFalse(result["error"])

        with mock.patch.object(CupsBase, "update_dir_from_ref") as update:
            with mock.patch("netsvc.LocalService") as local_service:
                local_service.return_value.create.return_value = (b"pdf", "pdf")
                document = self.lead_obj.contract_pdf(
                    self.cursor, self.uid, result["lead_id"]
                )

        update.assert_not_called()
        local_service.return_value.create.assert_called_once()
        self.assertEqual(document["format"], "pdf")
        self.assertEqual(document["content"], b"cGRm")
        lead = self.lead_obj.browse(
            self.cursor, self.uid, result["lead_id"]
        )
        self.assertFalse(lead.polissa_id)
        self.assertFalse(self.cups_obj.search(
            self.cursor, self.uid, self.cups_domain
        ))
