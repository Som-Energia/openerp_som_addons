# -*- coding: utf-8 -*-
from __future__ import absolute_import

import imp
import os

from destral import testing
from lxml import etree


class TestLeadSwitchingView(testing.OOTestCaseWithCursor):
    def _view_id(self):
        return self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor,
            self.uid,
            "som_leads_polissa",
            "giscedata_crm_leads_switching_som_view",
        )[1]

    def _assert_switching_view_renders(self):
        root_view_id = self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor,
            self.uid,
            "giscedata_crm_leads",
            "giscedata_crm_leads_view_form",
        )[1]
        result = self.openerp.pool.get("giscedata.crm.lead").fields_view_get(
            self.cursor, self.uid, root_view_id, "form", version=1
        )
        arch = etree.fromstring(result["arch"])
        fields = arch.xpath("//field[@name='atr_proces_name']")
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0].get("colspan"), "16")
        self.assertFalse(arch.xpath(
            "//label[contains(@string, 'Si se selecciona un proceso')]"
        ))

    def test_switching_view_renders_with_current_parent_layout(self):
        self._assert_switching_view_renders()

    def test_migration_repairs_existing_view_and_is_repeatable(self):
        view_obj = self.openerp.pool.get("ir.ui.view")
        view_obj.write(self.cursor, self.uid, [self._view_id()], {
            "arch": (
                "<data>"
                "<xpath expr=\"//field[@name='atr_proces_name']\" position=\"attributes\">"
                "<attribute name=\"colspan\">16</attribute>"
                "</xpath>"
                "<xpath expr=\"//field[@name='atr_proces_name']/"
                "following-sibling::label[1]\" position=\"replace\"/>"
                "</data>"
            ),
        })
        migration_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "migrations",
            "5.0.26.12.0",
            "post-0002_fix_switching_lead_label.py",
        )
        migration = imp.load_source("fix_switching_lead_label", migration_path)

        migration.up(self.cursor, "5.0.26.12.0")
        self._assert_switching_view_renders()
        first_arch = view_obj.read(
            self.cursor, self.uid, self._view_id(), ["arch"]
        )["arch"]

        migration.up(self.cursor, "5.0.26.12.0")
        self._assert_switching_view_renders()
        self.assertEqual(
            view_obj.read(self.cursor, self.uid, self._view_id(), ["arch"])["arch"],
            first_arch,
        )
