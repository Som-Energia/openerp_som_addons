# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals

import base64
import imp
import json
import os
from ast import literal_eval
from datetime import date, timedelta

import mock
from lxml import etree
from destral import testing
from destral.transaction import Transaction
from osv import osv


class TestMassiveKChange(testing.OOTestCase):

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.addCleanup(self.txn.stop)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user
        self.wizard = self.openerp.pool.get('wizard.massive.k.change')
        self.pol_obj = self.openerp.pool.get('giscedata.polissa')
        self.modcons = self.openerp.pool.get('giscedata.polissa.modcontractual')
        self.contract_wizard = self.openerp.pool.get('giscedata.polissa.crear.contracte')
        self.imd = self.openerp.pool.get('ir.model.data')
        self.pol_id = self.imd.get_object_reference(
            self.cursor, self.uid, 'giscedata_polissa', 'polissa_tarifa_018'
        )[1]
        self.pol_obj.send_signal(
            self.cursor, self.uid, [self.pol_id], ['validar', 'contracte']
        )
        self.pol = self.pol_obj.browse(self.cursor, self.uid, self.pol_id)
        self.old_modcon_id = self.pol.modcontractual_activa.id
        self.pricelist_id = self.pol.llista_preu.id

    def _create_wizard(self, activation_date=None):
        values = {
            'csv_file': base64.b64encode(
                ('contracte;coeficient_k;coeficient_d;coeficient_h\n'
                 '{};8.548;1.25;2.5\n'.format(self.pol.name)).encode('utf-8')
            ),
        }
        if activation_date is not None:
            values['activation_date'] = activation_date
        return self.wizard.create(self.cursor, self.uid, values)

    def _run(self, activation_date=None):
        wiz_id = self._create_wizard(activation_date)
        self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
        wiz = self.wizard.browse(self.cursor, self.uid, wiz_id)
        self.assertEqual(wiz.info, 'Procés acabat correctament!')
        ids = self.modcons.search(self.cursor, self.uid, [
            ('polissa_id', '=', self.pol_id), ('id', '!=', self.old_modcon_id),
        ])
        self.assertEqual(len(ids), 1)
        return self.modcons.browse(self.cursor, self.uid, ids[0])

    def test_default_today_creates_new_active_modcon_and_preserves_pricelist(self):
        new = self._run()
        self.assertEqual(new.data_inici, date.today().isoformat())
        self.assertEqual(new.state, 'actiu')
        self.assertEqual(new.llista_preu.id, self.pricelist_id)
        self.assertAlmostEqual(new.coeficient_k, 8.548)
        self.assertAlmostEqual(new.coeficient_d, 1.25)
        self.assertAlmostEqual(new.coeficient_h, 2.5)

    def test_future_january_creates_pending_modcon(self):
        activation = date(date.today().year + 1, 1, 1).isoformat()
        new = self._run(activation)
        self.assertEqual(new.data_inici, activation)
        self.assertEqual(new.state, 'pendent')
        self.assertEqual(new.llista_preu.id, self.pricelist_id)
        current = self.pol_obj.browse(self.cursor, self.uid, self.pol_id)
        self.assertEqual(current.modcontractual_activa.id, self.old_modcon_id)
        self.assertEqual(new.data_final, self.modcons.get_data_final(
            self.cursor, self.uid, activation, context={'active_id': self.pol_id}
        ))

    def test_new_period_uses_standard_end_date_across_leap_year(self):
        year = date.today().year + 1
        while year % 4 or (year % 100 == 0 and year % 400 != 0):
            year += 1
        activation = date(year, 1, 1).isoformat()
        new = self._run(activation)
        self.assertEqual(new.data_final, self.modcons.get_data_final(
            self.cursor, self.uid, activation, context={'active_id': self.pol_id}
        ))

    def test_past_and_missing_dates_are_rejected_before_changes(self):
        for activation in [(date.today() - timedelta(days=1)).isoformat(), False]:
            wiz_id = self._create_wizard(activation)
            with mock.patch.object(self.pol_obj, 'write') as write:
                with self.assertRaises(osv.except_osv):
                    self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
            self.assertFalse(write.called)

    def test_same_start_date_never_overwrites_current_modcon(self):
        self.modcons.write(self.cursor, self.uid, [self.old_modcon_id], {
            'data_inici': date.today().isoformat(),
        }, context={'skip_validation': True})
        wiz_id = self._create_wizard()
        with mock.patch.object(self.contract_wizard, 'action_crear_contracte') as create:
            self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
        self.assertFalse(create.called)
        self.assertIn("posterior a l'inici", self.wizard.browse(
            self.cursor, self.uid, wiz_id
        ).info)

    def test_warning_rolls_back_policy_changes(self):
        before = self.pol_obj.read(self.cursor, self.uid, self.pol_id, [
            'state', 'coeficient_k', 'coeficient_d', 'coeficient_h', 'modcontractuals_ids',
        ])
        wiz_id = self._create_wizard()
        with mock.patch.object(self.contract_wizard, 'onchange_duracio', return_value={
                'warning': {'message': 'No es pot crear el contracte'}, 'value': {}}):
            self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
        after = self.pol_obj.read(self.cursor, self.uid, self.pol_id, list(before.keys()))
        self.assertEqual(after, before)
        self.assertIn('No es pot crear el contracte', self.wizard.browse(
            self.cursor, self.uid, wiz_id
        ).info)

    def test_database_error_rolls_back_and_keeps_transaction_usable(self):
        before = self.pol_obj.read(self.cursor, self.uid, self.pol_id, [
            'state', 'coeficient_k', 'coeficient_d', 'coeficient_h', 'modcontractuals_ids',
        ])
        wiz_id = self._create_wizard()

        def fail(*args, **kwargs):
            self.cursor.execute('SELECT 1 / 0')

        with mock.patch.object(self.contract_wizard, 'action_crear_contracte', side_effect=fail):
            self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
        self.assertEqual(before, self.pol_obj.read(
            self.cursor, self.uid, self.pol_id, list(before.keys())
        ))
        self.cursor.execute('SELECT 1')
        self.assertEqual(self.cursor.fetchone()[0], 1)
        self.assertIn(self.pol.name, self.wizard.browse(
            self.cursor, self.uid, wiz_id
        ).info)

    def test_mixed_batch_keeps_successes_before_and_after_database_error(self):
        other_ids = []
        for xml_id in ['polissa_tarifa_019', 'polissa_tarifa_020']:
            pol_id = self.imd.get_object_reference(
                self.cursor, self.uid, 'giscedata_polissa', xml_id
            )[1]
            self.pol_obj.send_signal(
                self.cursor, self.uid, [pol_id], ['validar', 'contracte']
            )
            other_ids.append(pol_id)
        pol_ids = [other_ids[0], self.pol_id, other_ids[1]]
        fields = [
            'name', 'state', 'coeficient_k', 'coeficient_d', 'coeficient_h',
            'llista_preu', 'modcontractuals_ids', 'modcontractual_activa',
        ]
        before = {}
        for pol in self.pol_obj.read(self.cursor, self.uid, pol_ids, fields):
            before[pol['id']] = pol
        modcon_fields = [
            'state', 'data_inici', 'data_final', 'active', 'coeficient_k', 'coeficient_d',
            'coeficient_h', 'llista_preu', 'modcontractual_ant', 'modcontractual_seg',
        ]
        failed_modcons_before = self.modcons.read(
            self.cursor, self.uid, before[self.pol_id]['modcontractuals_ids'], modcon_fields
        )
        coefficients = [(8.548, 1.25, 2.5), (9.5, 2.5, 3.5), (10.25, 3.75, 4.5)]
        lines = ['contracte;coeficient_k;coeficient_d;coeficient_h']
        for pol_id, values in zip(pol_ids, coefficients):
            lines.append('{};{};{};{}'.format(before[pol_id]['name'], *values))
        wiz_id = self.wizard.create(self.cursor, self.uid, {
            'csv_file': base64.b64encode(('\n'.join(lines) + '\n').encode('utf-8')),
        })
        create_contract = self.contract_wizard.action_crear_contracte
        processed = []
        failed_values = []

        def create_or_fail(cursor, uid, ids, context=None):
            pol = self.contract_wizard.browse(
                cursor, uid, ids[0], context=context
            ).polissa_id
            processed.append(pol.id)
            if pol.id == self.pol_id:
                # Fail only after the middle contract has actually been modified.
                failed_values.append((
                    pol.state, pol.coeficient_k, pol.coeficient_d, pol.coeficient_h,
                ))
                cursor.execute('SELECT 1 / 0')
            return create_contract(cursor, uid, ids, context=context)

        # A plain function preserves browse_record's automatic cursor/uid/ids wrapping.
        with mock.patch.object(
                self.contract_wizard, 'action_crear_contracte', new=create_or_fail):
            self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])

        wiz = self.wizard.browse(self.cursor, self.uid, wiz_id)
        self.assertEqual(processed, pol_ids, wiz.info)
        self.assertEqual(failed_values, [('modcontractual',) + coefficients[1]])
        self.assertEqual(before[self.pol_id], self.pol_obj.read(
            self.cursor, self.uid, self.pol_id, fields
        ))
        self.assertEqual(failed_modcons_before, self.modcons.read(
            self.cursor, self.uid, before[self.pol_id]['modcontractuals_ids'], modcon_fields
        ))
        for pol_id, values in [(pol_ids[0], coefficients[0]), (pol_ids[2], coefficients[2])]:
            pol = self.pol_obj.browse(self.cursor, self.uid, pol_id)
            new = pol.modcontractual_activa
            self.assertEqual(pol.state, 'activa')
            self.assertEqual(new.state, 'actiu')
            self.assertEqual(new.data_inici, date.today().isoformat())
            self.assertNotIn(new.id, before[pol_id]['modcontractuals_ids'])
            self.assertEqual(
                set(modcon.id for modcon in pol.modcontractuals_ids),
                set(before[pol_id]['modcontractuals_ids'] + [new.id])
            )
            self.assertEqual(new.llista_preu.id, before[pol_id]['llista_preu'][0])
            for field, value in zip(['coeficient_k', 'coeficient_d', 'coeficient_h'], values):
                self.assertAlmostEqual(getattr(pol, field), value)
                self.assertAlmostEqual(getattr(new, field), value)
        self.assertEqual(wiz.state, 'end')
        summary = wiz.info.splitlines()
        self.assertEqual(summary[:2], ['', 'Les pòlisses següents han fallat:'])
        errors = [line for line in summary[2:] if line]
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith(before[self.pol_id]['name'] + ': '))
        for pol_id in [pol_ids[0], pol_ids[2]]:
            self.assertNotIn(before[pol_id]['name'], wiz.info)

    def test_inactive_contract_is_not_modified(self):
        self.pol_obj.write(self.cursor, self.uid, [self.pol_id], {'state': 'esborrany'})
        wiz_id = self._create_wizard()
        with mock.patch.object(self.contract_wizard, 'action_crear_contracte') as create:
            self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
        self.assertFalse(create.called)
        self.assertIn(self.pol.name, self.wizard.browse(
            self.cursor, self.uid, wiz_id
        ).info)

    def test_pending_modcon_is_not_modified(self):
        self._run(date(date.today().year + 1, 1, 1).isoformat())
        before = self.pol_obj.read(self.cursor, self.uid, self.pol_id, [
            'state', 'coeficient_k', 'modcontractuals_ids',
        ])
        wiz_id = self._create_wizard()
        self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
        self.assertIn(self.pol.name, self.wizard.browse(
            self.cursor, self.uid, wiz_id
        ).info)
        self.assertEqual(before, self.pol_obj.read(
            self.cursor, self.uid, self.pol_id, list(before.keys())
        ))

    def test_atr_in_progress_is_not_modified(self):
        wiz_id = self._create_wizard()
        switching = self.openerp.pool.get('giscedata.switching')
        with mock.patch.object(switching, 'search', return_value=[1]), \
                mock.patch.object(self.contract_wizard, 'action_crear_contracte') as create:
            self.wizard.change_k_from_csv(self.cursor, self.uid, [wiz_id])
        self.assertFalse(create.called)
        self.assertIn(self.pol.name, self.wizard.browse(
            self.cursor, self.uid, wiz_id
        ).info)

    def test_migration_updates_view_idempotently(self):
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'migrations',
                            '5.0.25.5.0', 'post-0003_simplify_k_change_wizard.py')
        migration = imp.load_source('som_indexada_k_change_migration', path)
        view_id = self.imd.get_object_reference(
            self.cursor, self.uid, 'som_indexada', 'view_wizard_massive_k_change_form'
        )[1]
        views = self.openerp.pool.get('ir.ui.view')
        views.write(self.cursor, self.uid, [view_id], {
            'arch': '<form><field name="csv_file"/></form>',
        })
        migration.up(self.cursor, '0-dev')
        first = views.read(self.cursor, self.uid, view_id, ['arch'])['arch']
        migration.up(self.cursor, '0-dev')
        self.assertEqual(first, views.read(
            self.cursor, self.uid, view_id, ['arch']
        )['arch'])
        self.assertIn('activation_date', first)
        self.assertIn('coeficient_k', first)
        self.assertIn('€/MWh', first)
        for removed in ['modcon_actual', 'update_pricelist', 'pending_modcon']:
            self.assertNotIn(removed, first)
        form = etree.fromstring(first.encode('utf-8'))
        elements = list(form.iter())
        csv_fields = form.xpath(".//field[@name='csv_file']")
        self.assertEqual(len(csv_fields), 1)
        csv_position = elements.index(csv_fields[0])
        for action, mode in [
                ('change_k_from_csv', 'massive_k_change'),
                ('import_k_from_csv', 'import_k_version')]:
            buttons = form.xpath(".//button[@name='{}']".format(action))
            self.assertEqual(len(buttons), 1)
            self.assertGreater(elements.index(buttons[0]), csv_position)
            self.assertEqual(literal_eval(buttons[0].get('attrs')), {
                'invisible': [('process_type', '!=', mode)],
            })
            self.assertEqual(literal_eval(buttons[0].getparent().get('attrs')), {
                'invisible': [('state', '!=', 'init')],
            })

    def test_webclient_loads_both_modes_after_visibility_migration(self):
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'migrations',
                            '5.0.25.5.0', 'post-0005_fix_csv_action_visibility.py')
        migration = imp.load_source('som_indexada_csv_visibility_migration', path)
        view_id = self.imd.get_object_reference(
            self.cursor, self.uid, 'som_indexada', 'view_wizard_massive_k_change_form'
        )[1]
        views = self.openerp.pool.get('ir.ui.view')
        form = etree.fromstring(views.read(
            self.cursor, self.uid, view_id, ['arch']
        )['arch'].encode('utf-8'))
        actions = [
            ('change_k_from_csv', 'massive_k_change'),
            ('import_k_from_csv', 'import_k_version'),
        ]
        # Simulate the already-installed view that broke the webclient converter.
        for action, mode in actions:
            button = form.xpath(".//button[@name='{}']".format(action))[0]
            button.set('attrs', repr({
                'invisible': ['|', ('state', '!=', 'init'), ('process_type', '!=', mode)],
            }))
        views.write(self.cursor, self.uid, [view_id], {
            'arch': etree.tostring(form, encoding='unicode'),
        })
        migration.up(self.cursor, '0-dev')
        upgraded = views.read(self.cursor, self.uid, view_id, ['arch'])['arch']
        migration.up(self.cursor, '0-dev')
        self.assertEqual(upgraded, views.read(
            self.cursor, self.uid, view_id, ['arch']
        )['arch'])
        for current_mode in ['massive_k_change', 'import_k_version']:
            result = self.wizard.fields_view_get_json_attrs(
                self.cursor, self.uid, view_id=view_id,
                context={'process_type': current_mode}
            )
            web_form = etree.fromstring(result['arch'].encode('utf-8'))
            for action, mode in actions:
                button = web_form.xpath(".//button[@name='{}']".format(action))[0]
                button_rules = json.loads(button.get('json_attrs'))['invisible']
                group_rules = json.loads(button.getparent().get('json_attrs'))['invisible']
                self.assertEqual(button_rules, {
                    'condition': 'AND', 'rules': [
                        {'field': 'process_type', 'operator': '!=', 'value': mode},
                    ],
                })
                self.assertEqual(group_rules, {
                    'condition': 'AND', 'rules': [
                        {'field': 'state', 'operator': '!=', 'value': 'init'},
                    ],
                })
                for state in ['init', 'end']:
                    values = {'process_type': current_mode, 'state': state}
                    hidden = any(
                        all(values[rule['field']] != rule['value'] for rule in rules['rules'])
                        for rules in [button_rules, group_rules]
                    )
                    self.assertEqual(not hidden, state == 'init' and current_mode == mode)
