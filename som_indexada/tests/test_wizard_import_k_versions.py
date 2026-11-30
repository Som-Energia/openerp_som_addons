# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals

import base64

import mock
from destral import testing
from destral.transaction import Transaction
from osv import osv
from oopgrade.oopgrade import load_data
from som_indexada.utils import get_fs_from_k_change


class TestImportKVersions(testing.OOTestCase):

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.addCleanup(self.txn.stop)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user
        self.wizard = self.openerp.pool.get('wizard.massive.k.change')
        self.changes = self.openerp.pool.get('som.polissa.k.change')
        self.partners = self.openerp.pool.get('res.partner')
        self.pol_obj = self.openerp.pool.get('giscedata.polissa')
        imd_obj = self.openerp.pool.get('ir.model.data')
        self.pol_id = imd_obj.get_object_reference(
            self.cursor, self.uid, 'giscedata_polissa', 'polissa_tarifa_018'
        )[1]
        self.pol = self.pol_obj.browse(self.cursor, self.uid, self.pol_id)
        self.old_id = self.changes.create(self.cursor, self.uid, {
            'polissa_id': self.pol_id, 'k_old': 2, 'k_new': 3,
        })

    def _create_wizard(self, text):
        return self.wizard.create(self.cursor, self.uid, {
            'csv_file': base64.b64encode(text.encode('utf-8')),
            'process_type': 'import_k_version',
        })

    def test_parse_mwh_decimals_integers_bom_and_leading_zeroes(self):
        for text in [
                'Contracte,F_actual,F_nova\n000123,"8,548","10,082"\n000456,0,20\n',
                '\ufeffContracte;F_actual;F_nova\n000123;8,548;10.082\n\n000456;0;20\n']:
            rows = self.wizard._get_k_versions_from_csv(text.encode('utf-8'))
            self.assertEqual(rows, [
                {'identifier': '000123', 'k_old': 8.548, 'k_new': 10.082},
                {'identifier': '000456', 'k_old': 0, 'k_new': 20},
            ])

    def test_import_original_mwh_csv_for_contracts_and_partners(self):
        partner_id = self.partners.create(self.cursor, self.uid, {
            'name': 'CSV K versions test', 'vat': 'ESB12345674',
        })
        text = 'Contracte,F_actual,F_nova\n{},"8,548","10,082"\nESB12345674,0,20\n'.format(
            self.pol.name
        )
        wiz_id = self._create_wizard(text)
        with mock.patch.object(self.changes, 'calculate_multipunt_values') as simulate:
            self.wizard.import_k_from_csv(self.cursor, self.uid, [wiz_id])
        result = get_fs_from_k_change(self.cursor, self.uid, self.pol)
        self.assertNotEqual(result['id'], self.old_id)
        self.assertEqual(result['k_old'], 8.548)
        self.assertEqual(result['k_new'], 10.082)
        partner_result = get_fs_from_k_change(
            self.cursor, self.uid, self.pol, context={'partner_id': partner_id}
        )
        self.assertEqual(partner_result['k_old'], 0)
        self.assertEqual(partner_result['k_new'], 20)
        simulate.assert_called_once_with(self.cursor, self.uid, context={})
        self.assertEqual(self.wizard.browse(self.cursor, self.uid, wiz_id).state, 'end')

    def test_invalid_csv_does_not_delete_existing_records(self):
        header = 'Contracte,F_actual,F_nova\n'
        texts = [
            '\n', header, 'Contracte,F_antiga,F_nova\n{},8,10\n'.format(self.pol.name),
            header + '{},no-es-un-numero,10\n'.format(self.pol.name),
            header + '{},NaN,10\n'.format(self.pol.name),
            header + '{},8,Infinity\n'.format(self.pol.name),
            header + '{},8,10,12\n'.format(self.pol.name),
            header + ',8,10\n',
            header + '{0},8,10\n{0},9,11\n'.format(self.pol.name),
            header + '{},8,10\nNO_EXISTEIX,9,11\n'.format(self.pol.name),
        ]
        for text in texts:
            wiz_id = self._create_wizard(text)
            with mock.patch.object(self.changes, 'unlink', wraps=self.changes.unlink) as delete:
                with self.assertRaises(osv.except_osv):
                    self.wizard.import_k_from_csv(self.cursor, self.uid, [wiz_id])
            self.assertFalse(delete.called)
            self.assertEqual(
                self.changes.read(self.cursor, self.uid, self.old_id, ['k_old'])['k_old'], 2
            )

    def test_ambiguous_identifier_does_not_delete_existing_records(self):
        wiz_id = self._create_wizard(
            'Contracte,F_actual,F_nova\n{},8,10\n'.format(self.pol.name)
        )
        with mock.patch.object(self.partners, 'search', return_value=[1]), \
                mock.patch.object(self.changes, 'unlink') as delete:
            with self.assertRaises(osv.except_osv):
                self.wizard.import_k_from_csv(self.cursor, self.uid, [wiz_id])
        self.assertFalse(delete.called)

    def test_simulation_failure_restores_previous_campaign(self):
        wiz_id = self._create_wizard(
            'Contracte,F_actual,F_nova\n{},8.548,10.082\n'.format(self.pol.name)
        )
        with mock.patch.object(self.changes, 'calculate_multipunt_values',
                               side_effect=RuntimeError('simulation failed')):
            with self.assertRaises(RuntimeError):
                self.wizard.import_k_from_csv(self.cursor, self.uid, [wiz_id])
        result = self.changes.read(self.cursor, self.uid, self.old_id, ['k_old', 'k_new'])
        self.assertEqual((result['k_old'], result['k_new']), (2, 3))
        self.assertEqual(self.wizard.browse(self.cursor, self.uid, wiz_id).state, 'init')

    def test_upgraded_view_documents_units_without_rescaling_records(self):
        load_data(
            self.cursor, 'som_indexada', 'wizard/wizard_massive_k_change.xml',
            idref=None, mode='update'
        )
        view_id = self.openerp.pool.get('ir.model.data').get_object_reference(
            self.cursor, self.uid, 'som_indexada', 'view_wizard_massive_k_change_form'
        )[1]
        arch = self.openerp.pool.get('ir.ui.view').read(
            self.cursor, self.uid, view_id, ['arch']
        )['arch']
        self.assertIn('€/MWh', arch)
        self.assertIn('substitueix tots els registres', arch)
        self.assertEqual(
            self.changes.read(self.cursor, self.uid, self.old_id, ['k_old'])['k_old'], 2
        )
