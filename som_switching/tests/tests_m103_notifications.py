# -*- coding: utf-8 -*-
from __future__ import absolute_import

import mock

from destral.testing import OOTestCaseWithCursor
from giscedata_switching.tests.common_tests import TestSwitchingImport


class TestM103Notifications(OOTestCaseWithCursor, TestSwitchingImport):

    def setUp(self):
        super(TestM103Notifications, self).setUp()
        self.switch(self.txn, "comer")
        self.switching = self.openerp.pool.get("giscedata.switching")
        self.steps = self.openerp.pool.get("giscedata.switching.m1.03")
        self.notifications = self.openerp.pool.get(
            "giscedata.switching.notificacio.config"
        )
        self.config = self.openerp.pool.get("res.config")
        self.activations = self.openerp.pool.get(
            "giscedata.switching.activation.config"
        )
        request_id = self.create_case_and_step(
            self.cursor, self.uid, self.get_contract_id(self.txn), "M1", "01"
        )
        self.sw_id = self.openerp.pool.get("giscedata.switching.m1.01").read(
            self.cursor, self.uid, request_id, ["sw_id"]
        )["sw_id"][0]
        # M1-03 is received from the distributor, not created as an outgoing step.
        self.step_id = self.steps.dummy_create(
            self.cursor, self.uid, self.sw_id
        )
        self.switching.create_step(
            self.cursor, self.uid, self.sw_id, "03", self.step_id
        )
        step = self.get_step()
        self.config.set(
            self.cursor, self.uid, "sw_mail_user_notification_on_activation", "[]"
        )
        self.notifications.write(
            self.cursor, self.uid,
            self.notifications.search(self.cursor, self.uid, [
                ("proces_id", "=", step.sw_id.proces_id.id),
                ("step_id", "=", step.sw_id.step_id.id),
            ]),
            {"active": False},
        )
        self.notifications.create(self.cursor, self.uid, {
            "proces_id": step.sw_id.proces_id.id,
            "step_id": step.sw_id.step_id.id,
            "description": "Test M1-03 notification",
            "conditions": "Aplica sempre",
            "active": True,
        })

    def get_step(self):
        return self.steps.browse(self.cursor, self.uid, self.step_id)

    def set_reasons(self, reasons):
        self.steps.write(self.cursor, self.uid, [self.step_id], {
            "incidencia_ids": [(6, 0, [])] + [
                (0, 0, {
                    "seq_incidencia": index + 1,
                    "motiu_incidencia": reason,
                    "desc_incidencia": "Distributor comment",
                })
                for index, reason in enumerate(reasons)
            ],
        })

    def is_notifiable(self):
        return self.notifications.check_is_notificable(
            self.cursor, self.uid, self.get_step()
        )

    def update_pending(self):
        self.openerp.pool.get(
            "giscedata.switching.step.info"
        ).update_notify_info(
            self.cursor, self.uid, self.sw_id,
            "giscedata.switching.m1.03", self.step_id,
        )

    def test_each_supported_reason_is_notifiable(self):
        for reason in ["01", "08", "09", "10", "11"]:
            self.set_reasons([reason])
            self.assertTrue(self.is_notifiable(), reason)

    def test_multiple_supported_reasons_are_notifiable(self):
        self.set_reasons(["01", "08", "09", "10", "11"])
        self.assertTrue(self.is_notifiable())

    def test_empty_or_unsupported_reasons_require_manual_review(self):
        for reasons in [[], ["12"], ["12", "08"], ["08", "12"]]:
            self.set_reasons(reasons)
            self.assertFalse(self.is_notifiable(), reasons)

    def test_global_notification_setting_cannot_bypass_reason_filter(self):
        self.config.set(
            self.cursor, self.uid, "sw_mail_user_notification_on_activation", "all"
        )
        self.set_reasons(["08", "12"])
        self.assertFalse(self.is_notifiable())

    def test_notification_configuration_can_still_disable_supported_reasons(self):
        self.set_reasons(["08"])
        step = self.get_step()
        self.notifications.write(
            self.cursor, self.uid,
            self.notifications.search(self.cursor, self.uid, [
                ("proces_id", "=", step.sw_id.proces_id.id),
                ("step_id", "=", step.sw_id.step_id.id),
            ]),
            {"active": False},
        )
        self.assertFalse(self.is_notifiable())

    def test_creation_pipeline_marks_only_supported_steps_pending(self):
        for reasons, expected in [(["08", "11"], True), (["08", "12"], False)]:
            self.set_reasons(reasons)
            self.update_pending()
            self.assertEqual(self.get_step().notificacio_pendent, expected)

    def som_template_id(self):
        """Provide the new template when testing an installation before upgrade."""
        data = self.openerp.pool.get("ir.model.data")
        existing_ids = data.search(self.cursor, self.uid, [
            ("module", "=", "som_switching"),
            ("name", "=", "email_m103_incidencies"),
        ])
        if existing_ids:
            return data.read(
                self.cursor, self.uid, existing_ids[0], ["res_id"]
            )["res_id"]
        generic_id = data.get_object_reference(
            self.cursor, self.uid, "giscedata_switching", "notification_atr_M1_03"
        )[1]
        template_id = self.openerp.pool.get("poweremail.templates").copy(
            self.cursor, self.uid, generic_id,
            default={"name": "Test Som M1-03"},
        )
        data.create(self.cursor, self.uid, {
            "module": "som_switching",
            "name": "email_m103_incidencies",
            "model": "poweremail.templates",
            "res_id": template_id,
            "noupdate": True,
        })
        return template_id

    def test_supported_m103_uses_own_template(self):
        self.set_reasons(["08"])
        template_id = self.som_template_id()
        self.assertEqual(
            self.openerp.pool.get(
                "giscedata.switching.step.header"
            ).get_notification_mail(
                self.cursor, self.uid, [self.get_step().header_id.id]
            ),
            [template_id],
        )

    def test_unsupported_m103_keeps_generic_template_selection(self):
        data = self.openerp.pool.get("ir.model.data")
        generic_id = data.get_object_reference(
            self.cursor, self.uid, "giscedata_switching", "notification_atr_M1_03"
        )[1]
        for reasons in [[], ["12"], ["08", "12"]]:
            self.set_reasons(reasons)
            self.assertEqual(
                self.openerp.pool.get(
                    "giscedata.switching.step.header"
                ).get_notification_mail(
                    self.cursor, self.uid, [self.get_step().header_id.id]
                ),
                [generic_id],
            )

    def test_template_selection_preserves_order_and_other_steps(self):
        self.set_reasons(["09", "11"])
        som_id = self.som_template_id()
        self.config.set(
            self.cursor, self.uid, "notificar_antic_titular_m1_01", "0"
        )
        data = self.openerp.pool.get("ir.model.data")
        request_template_id = data.get_object_reference(
            self.cursor, self.uid, "giscedata_switching", "notification_atr_M1_01"
        )[1]
        request = self.openerp.pool.get("giscedata.switching.m1.01")
        request_id = request.search(
            self.cursor, self.uid, [("sw_id", "=", self.sw_id)]
        )[0]
        request_header_id = request.read(
            self.cursor, self.uid, request_id, ["header_id"]
        )["header_id"][0]
        incident_header_id = self.get_step().header_id.id
        self.assertEqual(
            self.openerp.pool.get(
                "giscedata.switching.step.header"
            ).get_notification_mail(
                self.cursor, self.uid,
                [incident_header_id, request_header_id, incident_header_id],
            ),
            [som_id, request_template_id, som_id],
        )

    def test_previously_pending_unsupported_step_is_not_sent(self):
        self.set_reasons(["08", "12"])
        self.steps.write(
            self.cursor, self.uid, [self.step_id],
            {"notificacio_pendent": True},
        )
        with mock.patch.object(self.switching, "get_email_ctx") as email_context:
            sent, message = self.switching.notifica_pas_a_client(
                self.cursor, self.uid, self.sw_id, self.step_id,
                "giscedata.switching.m1.03",
            )
        self.assertFalse(sent)
        self.assertIn(u"revisió manual", message)
        self.assertFalse(email_context.called)
        self.assertTrue(self.get_step().notificacio_pendent)

    def test_empty_own_template_leaves_step_pending_without_queueing(self):
        self.set_reasons(["08"])
        template_id = self.som_template_id()
        self.openerp.pool.get("poweremail.templates").write(
            self.cursor, self.uid, [template_id], {"def_body_text": False}
        )
        self.steps.write(
            self.cursor, self.uid, [self.step_id],
            {"notificacio_pendent": True},
        )
        with mock.patch.object(self.switching, "get_email_ctx") as email_context:
            sent, message = self.switching.notifica_pas_a_client(
                self.cursor, self.uid, self.sw_id, self.step_id,
                "giscedata.switching.m1.03",
            )
        self.assertFalse(sent)
        self.assertIn(u"Cal carregar el contingut", message)
        self.assertFalse(email_context.called)
        self.assertTrue(self.get_step().notificacio_pendent)

    def test_other_steps_keep_standard_notification_rules(self):
        self.config.set(
            self.cursor, self.uid, "sw_mail_user_notification_on_activation", "all"
        )
        request = self.openerp.pool.get("giscedata.switching.m1.01")
        request_id = request.search(
            self.cursor, self.uid, [("sw_id", "=", self.sw_id)]
        )[0]
        self.assertTrue(self.notifications.check_is_notificable(
            self.cursor, self.uid, request.browse(
                self.cursor, self.uid, request_id
            ),
        ))

    def test_upgrade_preserves_disabled_rule_and_existing_pending_flags(self):
        import imp
        from addons import get_module_resource

        data = self.openerp.pool.get("ir.model.data")
        templates = self.openerp.pool.get("poweremail.templates")
        generic_id = data.get_object_reference(
            self.cursor, self.uid, "giscedata_switching", "notification_atr_M1_03"
        )[1]
        generic_fields = [
            "name", "def_body_text", "def_subject", "def_to", "def_cc",
            "def_bcc", "lang",
        ]
        generic_before = templates.read(
            self.cursor, self.uid, generic_id, generic_fields
        )
        template_domain = [
            ("module", "=", "som_switching"),
            ("name", "=", "email_m103_incidencies"),
        ]
        old_template_refs = data.search(self.cursor, self.uid, template_domain)
        if old_template_refs:
            old_template_id = data.read(
                self.cursor, self.uid, old_template_refs[0], ["res_id"]
            )["res_id"]
            data.unlink(self.cursor, self.uid, old_template_refs)
            templates.unlink(self.cursor, self.uid, [old_template_id])
        domain = [
            ("module", "=", "som_switching"),
            ("name", "=", "sw_not_m103_incidencies"),
        ]
        existing_ids = data.search(self.cursor, self.uid, domain)
        if existing_ids:
            rule_id = data.read(
                self.cursor, self.uid, existing_ids[0], ["res_id"]
            )["res_id"]
            data.unlink(self.cursor, self.uid, existing_ids)
            self.notifications.unlink(self.cursor, self.uid, [rule_id])
        self.steps.write(
            self.cursor, self.uid, [self.step_id],
            {"notificacio_pendent": False},
        )
        migration = imp.load_source(
            "som_switching_m103_notification_upgrade",
            get_module_resource(
                "som_switching", "migrations", "5.0.25.5.0",
                "post-0001_add_m103_notification.py",
            ),
        )
        migration.up(self.cursor, "5.0.25.5.0")
        record_ids = data.search(self.cursor, self.uid, domain)
        self.assertEqual(len(record_ids), 1)
        rule_id = data.read(
            self.cursor, self.uid, record_ids[0], ["res_id"]
        )["res_id"]
        rule = self.notifications.browse(self.cursor, self.uid, rule_id)
        self.assertTrue(rule.active)
        self.assertEqual((rule.proces_id.name, rule.step_id.name), ("M1", "03"))
        self.assertFalse(self.get_step().notificacio_pendent)
        template_refs = data.search(self.cursor, self.uid, template_domain)
        self.assertEqual(len(template_refs), 1)
        template_id = data.read(
            self.cursor, self.uid, template_refs[0], ["res_id"]
        )["res_id"]
        self.assertNotEqual(template_id, generic_id)
        template = templates.browse(self.cursor, self.uid, template_id)
        self.assertEqual(template.model_int_name, "giscedata.switching")
        self.assertEqual(template.template_language, "mako")
        self.assertFalse(template.def_body_text)
        self.assertFalse(template.send_on_create)
        self.assertFalse(template.send_on_write)

        self.notifications.write(
            self.cursor, self.uid, [rule_id], {"active": False}
        )
        templates.write(
            self.cursor, self.uid, [template_id], {"def_body_text": "Custom body"}
        )
        rules_before = self.notifications.search(
            self.cursor, self.uid, [], context={"active_test": False}
        )
        migration.up(self.cursor, "5.0.25.5.0")
        self.assertEqual(
            self.notifications.search(
                self.cursor, self.uid, [], context={"active_test": False}
            ),
            rules_before,
        )
        self.assertFalse(
            self.notifications.read(
                self.cursor, self.uid, rule_id, ["active"]
            )["active"]
        )
        self.assertFalse(self.get_step().notificacio_pendent)
        self.assertEqual(
            templates.read(
                self.cursor, self.uid, template_id, ["def_body_text"]
            )["def_body_text"],
            "Custom body",
        )
        self.assertEqual(
            data.search(self.cursor, self.uid, template_domain), template_refs
        )
        self.assertEqual(
            templates.read(self.cursor, self.uid, generic_id, generic_fields),
            generic_before,
        )

    def activate(self):
        return self.switching.activa_cas_atr(
            self.cursor, self.uid,
            self.switching.browse(self.cursor, self.uid, self.sw_id),
            context={"from_import": True, "activate_only_automatic": True},
        )

    def test_import_notifies_without_activation_methods_and_does_not_repeat(self):
        self.set_reasons(["08"])
        self.update_pending()
        self.config.set(self.cursor, self.uid, "sw_notificate_on_activate", "1")
        self.config.set(self.cursor, self.uid, "sw_notificate_on_import", "1")

        def queue_notification(*args, **kwargs):
            self.steps.write(
                self.cursor, self.uid, [self.step_id],
                {"notificacio_pendent": False},
            )
            return True, "Notification queued"

        with mock.patch.object(
            self.activations, "get_activation_method", return_value=[]
        ), mock.patch.object(
            self.switching, "notifica_pas_a_client", side_effect=queue_notification
        ) as send:
            self.activate()
            self.activate()
        self.assertEqual(send.call_count, 1)
        self.assertFalse(self.get_step().notificacio_pendent)

    def test_import_respects_notification_switches_and_suppressed_steps(self):
        self.set_reasons(["08"])
        for on_activate, on_import, pending in [
            ("0", "1", True), ("1", "0", True), ("1", "1", False),
        ]:
            self.config.set(
                self.cursor, self.uid, "sw_notificate_on_activate", on_activate
            )
            self.config.set(
                self.cursor, self.uid, "sw_notificate_on_import", on_import
            )
            self.steps.write(
                self.cursor, self.uid, [self.step_id],
                {"notificacio_pendent": pending},
            )
            with mock.patch.object(
                self.activations, "get_activation_method", return_value=[]
            ), mock.patch.object(self.switching, "notifica_pas_a_client") as send:
                self.activate()
            self.assertFalse(send.called)
