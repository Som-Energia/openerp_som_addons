# -*- coding: utf-8 -*-
from __future__ import absolute_import

import ast
import json
import os

from destral import testing
from lxml import etree
from osv.orm import orm_memory
import tools


MODULE = "giscedata_facturacio_som"
MODEL = "wizard.modificar.data.venc.bulk"
RESOURCE = "wizard/wizard_modificar_data_venc_bulk_view.xml"
TITLE = u"Actualitzar data de venciment en bloc"
MODULE_PATH = os.path.dirname(os.path.dirname(__file__))


class TestWizardBulkDueDatesView(testing.OOTestCaseWithCursor):
    def setUp(self):
        super(TestWizardBulkDueDatesView, self).setUp()
        self.wizard = self.openerp.pool.get(MODEL)
        self.memory_before = [
            (self.wizard, set(self.wizard.datas))
        ]
        self.factura_ids = [
            self.reference("giscedata_facturacio", "factura_0001"),
            self.reference("giscedata_facturacio", "factura_0002"),
        ]
        self.context = {
            "active_model": "giscedata.facturacio.factura",
            "active_ids": self.factura_ids,
        }

    def tearDown(self):
        try:
            for obj, previous in reversed(self.memory_before):
                orm_memory.unlink(obj, self.cursor, self.uid, list(set(obj.datas) - previous))
        finally:
            try:
                self.clear_resource_caches()
            finally:
                super(TestWizardBulkDueDatesView, self).tearDown()

    def reference(self, module, name):
        return self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor, self.uid, module, name
        )[1]

    def load_resources(self):
        # Exercise the actual loader, in this test's rollback-only transaction.
        for obj, unused in self.memory_before:
            obj._auto_init(self.cursor, context={"module": MODULE})
        with open(os.path.join(MODULE_PATH, "__terp__.py")) as manifest_file:
            resources = ast.literal_eval(manifest_file.read())["update_xml"]
        self.assertIn(RESOURCE, resources)
        self.assertIn("security/ir.model.access.csv", resources)
        for resource in ["security/ir.model.access.csv", RESOURCE]:
            with open(os.path.join(MODULE_PATH, resource), "rb") as source:
                if resource.endswith(".csv"):
                    tools.convert_csv_import(
                        self.cursor, MODULE, resource, source.read(), mode="update"
                    )
                else:
                    tools.convert_xml_import(self.cursor, MODULE, source, mode="update")
        self.openerp.pool.get("ir.model.access").check.clear_cache(self.cursor.dbname)

    def form(self):
        self.load_resources()
        view_id = self.reference(MODULE, "view_wizard_modificar_data_venc_bulk")
        result = self.wizard.fields_view_get(
            self.cursor, self.uid, view_id, "form", context=self.context
        )
        return etree.fromstring(result["arch"]), result

    def test_initial_count_matches_selection_before_confirmation(self):
        for ids in [self.factura_ids[:1], self.factura_ids]:
            context = dict(self.context, active_ids=ids)
            defaults = self.wizard.default_get(
                self.cursor, self.uid, ["selected_count", "polissa_id", "grid_order"],
                context=context
            )
            self.assertEqual(defaults["selected_count"], len(ids))
            wizard_id = self.wizard.create(
                self.cursor, self.uid, {"selected_count": 999}, context=context
            )
            wizard = self.wizard.browse(self.cursor, self.uid, wizard_id)
            self.assertEqual(wizard.selected_count, len(ids))
            self.assertEqual(wizard.state, "init")
            self.assertEqual(len(json.loads(wizard.grid_order)), len(ids))
            self.assertFalse(wizard.slot_01_nova_data)
            self.assertFalse(wizard.slot_02_nova_data)

    def test_separate_registered_modal_preserves_original_resources(self):
        pool = self.openerp.pool
        original = []
        for model, name in [
                ("ir.ui.view", "view_wizard_modificar_data_venc"),
                ("ir.actions.act_window", "action_wizard_modificar_data_venc_form"),
                ("ir.values", "value_wizard_modificar_data_venc_form")]:
            obj = pool.get(model)
            record_id = self.reference("giscedata_facturacio", name)
            original.append((obj, record_id, obj.read(self.cursor, self.uid, record_id)))
        form, unused = self.form()
        self.assertEqual(form.tag, "form")
        self.assertEqual(form.get("string"), TITLE)
        action_id = self.reference(MODULE, "action_wizard_modificar_data_venc_bulk_form")
        action = pool.get("ir.actions.act_window").read(self.cursor, self.uid, action_id)
        self.assertEqual(action["name"], TITLE)
        self.assertEqual(action["res_model"], MODEL)
        self.assertEqual(action["target"], "new")
        self.assertEqual(action["view_mode"], "form")
        self.assertEqual(action["view_id"][0],
                         self.reference(MODULE, "view_wizard_modificar_data_venc_bulk"))
        binding = pool.get("ir.values").read(self.cursor, self.uid, self.reference(
            MODULE, "value_wizard_modificar_data_venc_bulk_form"
        ))
        self.assertEqual(binding["name"], TITLE)
        self.assertEqual(binding["key"], "action")
        self.assertEqual(binding["key2"], "client_action_multi")
        self.assertEqual(binding["model"], "giscedata.facturacio.factura")
        self.assertEqual(binding["value"], "ir.actions.act_window,{}".format(action_id))
        for obj, record_id, before in original:
            self.assertEqual(obj.read(self.cursor, self.uid, record_id), before)

    def test_view_declares_ordinary_seven_column_grid_without_embedded_relation(self):
        form, result = self.form()
        self.assertFalse(form.xpath(".//field[@name='line_ids']|.//tree|.//*[@widget='embedded']"))
        headers = form.xpath(".//group[@name='invoice_headers']")[0]
        self.assertEqual(headers.get("col"), "7")
        self.assertEqual([label.get("string") for label in headers], [
            u"Factura", u"Inici", u"Final", u"Import", u"Diari original",
            u"Venciment actual", u"Nou venciment",
        ])
        rows = form.xpath(".//group[starts-with(@name, 'invoice_slot_')]")
        self.assertEqual(len(rows), 12)
        suffixes = ["number", "data_inici", "data_final", "amount_total",
                    "original_journal", "date_due", "nova_data"]
        for index, row in enumerate(rows, 1):
            self.assertEqual(row.get("col"), "7")
            self.assertIn(("selected_count", "<", index),
                          ast.literal_eval(row.get("attrs"))["invisible"])
            columns = row.xpath("./field")
            self.assertEqual([column.get("name") for column in columns],
                             ["slot_%02d_%s" % (index, name) for name in suffixes])
            self.assertEqual(len(columns), 7)
            for column in columns:
                self.assertEqual(column.get("nolabel"), "1")
                self.assertEqual(column.get("colspan"), "1")
                self.assertNotEqual(result["fields"][column.get("name")]["type"], "text")
            for column in columns[:-1]:
                self.assertEqual(column.get("readonly"), "1")
                self.assertTrue(result["fields"][column.get("name")]["readonly"])
            new_date = columns[-1]
            metadata = result["fields"][new_date.get("name")]
            self.assertEqual(metadata["type"], "date")
            self.assertFalse(metadata.get("required"))
            self.assertFalse(metadata.get("readonly"))
            self.assertNotEqual(new_date.get("readonly"), "1")
            self.assertNotEqual(new_date.get("required"), "1")
        for name in ["polissa_id", "selected_count"]:
            self.assertEqual(form.xpath(".//field[@name='%s']" % name)[0].get("readonly"), "1")

    def test_journal_and_summary_conditions_and_button_order(self):
        form, unused = self.form()
        journal = form.xpath(".//field[@name='journal_id']")[0]
        self.assertNotEqual(journal.get("required"), "1")
        self.assertIn(("use_original_journal", "=", True),
                      ast.literal_eval(journal.get("attrs"))["invisible"])
        self.assertEqual(form.xpath(".//field[@name='use_original_journal']")[0].get(
            "widget"), "switch")
        buttons = form.xpath(".//button")
        self.assertEqual([button.get("string") for button in buttons],
                         [u"Cancel·lar", u"Modificar", u"Tancar"])
        self.assertEqual(buttons[0].get("special"), "cancel")
        self.assertEqual(buttons[1].get("name"), "modificar")
        self.assertEqual(buttons[1].get("type"), "object")
        self.assertEqual(buttons[1].get("primary"), "1")
        self.assertEqual(buttons[2].get("special"), "cancel")
        for button in buttons[:2]:
            self.assertIn(("state", "!=", "init"),
                          ast.literal_eval(button.getparent().get("attrs"))["invisible"])
        self.assertIn(("state", "!=", "end"),
                      ast.literal_eval(buttons[2].getparent().get("attrs"))["invisible"])
        info = form.xpath(".//field[@name='info']")[0]
        self.assertEqual(info.get("readonly"), "1")
        self.assertEqual(info.get("nolabel"), "1")
        self.assertIn(("state", "!=", "end"),
                      ast.literal_eval(info.getparent().get("attrs"))["invisible"])
        for name in ["updated_count", "unchanged_count"]:
            self.assertEqual(form.xpath(".//field[@name='%s']" % name)[0].get("readonly"), "1")
        self.assertTrue(form.xpath(".//label[contains(@string, 'sense canvis')]"))

    def test_all_blank_confirmation_keeps_same_record_and_publishes_summary(self):
        wizard_id = self.wizard.create(
            self.cursor, self.uid, {"journal_id": False}, context=self.context
        )
        self.assertIs(self.wizard.modificar(
            self.cursor, self.uid, [wizard_id], context=self.context
        ), True)
        wizard = self.wizard.browse(self.cursor, self.uid, wizard_id)
        self.assertEqual(wizard.state, "end")
        self.assertEqual((wizard.selected_count, wizard.updated_count, wizard.unchanged_count),
                         (2, 0, 2))
        self.assertIn("No hi ha canvis per aplicar.", wizard.info)
        self.assertEqual(len(json.loads(wizard.grid_order)), 2)

    def test_billing_permissions_enable_widget_without_granting_invoice_rights(self):
        self.load_resources()
        pool = self.openerp.pool
        user_obj = pool.get("res.users")
        billing_uid = user_obj.copy(self.cursor, self.uid, self.uid, {
            "login": "bulk_due_date_billing_test",
            "groups_id": [(6, 0, [
                self.reference("giscedata_facturacio", "group_giscedata_facturacio_w"),
                self.reference("base", "group_user"),
                self.reference("account", "group_account_invoice"),
            ])],
        })
        reader_uid = user_obj.copy(self.cursor, self.uid, billing_uid, {
            "login": "bulk_due_date_reader_test",
            "groups_id": [(6, 0, [self.reference(
                "giscedata_facturacio", "group_giscedata_facturacio_r"
            )])],
        })
        for obj in [self.wizard]:
            for mode in ["read", "write", "create"]:
                self.assertTrue(obj.check_perm(self.cursor, billing_uid, mode))
            self.assertFalse(obj.check_perm(
                self.cursor, reader_uid, "write", raise_exception=False
            ))
        factura = pool.get("giscedata.facturacio.factura")
        self.assertTrue(factura.check_perm(self.cursor, billing_uid, "write"))
        self.assertFalse(factura.check_perm(
            self.cursor, reader_uid, "write", raise_exception=False
        ))
        wizard_id = self.wizard.create(
            self.cursor, billing_uid, {}, context=self.context
        )
        self.wizard.write(
            self.cursor, billing_uid, [wizard_id], {"slot_01_nova_data": "2030-01-15"}
        )
        self.assertEqual(self.wizard.read(
            self.cursor, billing_uid, [wizard_id], ["slot_01_nova_data"]
        )[0]["slot_01_nova_data"], "2030-01-15")
        self.assertRaises(Exception, self.wizard.create,
                          self.cursor, reader_uid, {}, context=self.context)

    def clear_resource_caches(self):
        pool = self.openerp.pool
        pool.get("ir.model.access").check.clear_cache(self.cursor.dbname)
        pool.get("ir.model.data")._get_id.clear_cache(self.cursor.dbname)
        pool.get("ir.model.data").get_object_reference.clear_cache(self.cursor.dbname)
