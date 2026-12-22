# -*- coding: utf-8 -*-
from __future__ import absolute_import

from destral import testing
from destral.transaction import Transaction
from osv import osv


class TestGiscedataPolissa(testing.OOTestCase):

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user

    def tearDown(self):
        self.txn.stop()

    def _prepare_enterprise_bosocial_policy(self):
        pol_obj = self.openerp.pool.get('giscedata.polissa')
        imd_obj = self.openerp.pool.get('ir.model.data')
        pol_id = imd_obj.get_object_reference(
            self.cursor, self.uid, 'giscedata_polissa', 'polissa_0002',
        )[1]
        bono_id = imd_obj.get_object_reference(
            self.cursor, self.uid, 'giscedata_facturacio_comer_bono_social',
            'bono_social_pending_state_process',
        )[1]
        default_id = imd_obj.get_object_reference(
            self.cursor, self.uid, 'account_invoice_pending', 'default_pending_state_process',
        )[1]
        partner_id = pol_obj.read(self.cursor, self.uid, pol_id, ['titular'])['titular'][0]
        # Seed the stale combination without triggering process recomputation.
        self.cursor.execute(
            'UPDATE res_partner SET vat = %s WHERE id = %s', ('ESB12345674', partner_id),
        )
        self.cursor.execute(
            'UPDATE giscedata_polissa SET process_id = %s WHERE id = %s', (bono_id, pol_id),
        )
        return pol_obj, pol_id, partner_id, bono_id, default_id

    def test_move_enterprise_bosocial_to_default(self):
        pol_obj, pol_id, _, _, default_id = self._prepare_enterprise_bosocial_policy()
        count = pol_obj.move_enterprise_bosocial_to_default(self.cursor, self.uid, [pol_id])
        self.assertEqual(count, 1)
        self.assertEqual(
            pol_obj.read(self.cursor, self.uid, pol_id, ['process_id'])['process_id'][0],
            default_id,
        )

    def test_move_enterprise_bosocial_rejects_changed_vat(self):
        pol_obj, pol_id, partner_id, bono_id, _ = self._prepare_enterprise_bosocial_policy()
        self.cursor.execute(
            'UPDATE res_partner SET vat = %s WHERE id = %s', ('ESB12345675', partner_id),
        )
        with self.assertRaises(osv.except_osv):
            pol_obj.move_enterprise_bosocial_to_default(self.cursor, self.uid, [pol_id])
        self.assertEqual(
            pol_obj.read(self.cursor, self.uid, pol_id, ['process_id'])['process_id'][0], bono_id,
        )

    def test_move_enterprise_bosocial_rejects_changed_process(self):
        pol_obj, pol_id, _, _, default_id = self._prepare_enterprise_bosocial_policy()
        self.cursor.execute(
            'UPDATE giscedata_polissa SET process_id = %s WHERE id = %s', (default_id, pol_id),
        )
        with self.assertRaises(osv.except_osv):
            pol_obj.move_enterprise_bosocial_to_default(self.cursor, self.uid, [pol_id])

    def test_ff_consulta_pobresa_pendent_vigent(self):
        cursor = self.cursor
        uid = self.uid
        self.openerp.pool.get('som.consulta.pobresa')
        pol_obj = self.openerp.pool.get('giscedata.polissa')
        imd_obj = self.openerp.pool.get('ir.model.data')
        pol_id = imd_obj.get_object_reference(
            cursor, uid,
            'giscedata_polissa', 'polissa_0002'
        )[1]
        pol = pol_obj.browse(cursor, uid, pol_id)

        self.assertFalse(pol.consulta_pobresa_pendent)

    def test_ff_consulta_pobresa_pendent_novigent(self):
        cursor = self.cursor
        uid = self.uid
        cons_obj = self.openerp.pool.get('som.consulta.pobresa')
        pol_obj = self.openerp.pool.get('giscedata.polissa')
        gff_obj = self.openerp.pool.get('giscedata.facturacio.factura')
        imd_obj = self.openerp.pool.get('ir.model.data')
        cups_obj = self.openerp.pool.get('giscedata.cups.ps')
        pol_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_polissa', 'polissa_0002'
        )[1]
        process_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_facturacio_comer_bono_social',
            'bono_social_pending_state_process'
        )[1]
        # Prepare data
        pol_obj.write(cursor, uid, pol_id, {'state': 'activa', 'process_id': process_id})
        pol = pol_obj.browse(cursor, uid, pol_id)
        consulta_state_id = imd_obj.get_object_reference(
            cursor, uid, 'som_account_invoice_pending', 'pendent_consulta_probresa_pending_state',
        )[1]
        fact_id = imd_obj.get_object_reference(
            cursor, uid, 'som_account_invoice_pending', 'factura_conceptes_0001',
        )[1]
        consulta_id = imd_obj.get_object_reference(
            cursor, uid, 'som_account_invoice_pending', 'som_consulta_pobresa_demo_record',
        )[1]
        cons_obj.write(cursor, uid, consulta_id, {'state': 'done'})
        cons_obj.write(cursor, uid, consulta_id, {'date_closed': '2020-01-01 00:00:00'})
        girona_id = imd_obj.get_object_reference(
            cursor, uid, 'l10n_ES_toponyms', 'ES17',
        )[1]
        fact = gff_obj.browse(cursor, uid, fact_id)
        fact.write({
            'state': 'open',
            'type': 'out_invoice',
            'pending_state': consulta_state_id,
        })
        cups_obj.write(cursor, uid, pol.cups.id, {'id_provincia': girona_id})
        # Test
        fact.set_pending(consulta_state_id)
        # Assert
        pol = pol_obj.browse(cursor, uid, pol_id)
        self.assertTrue(pol.consulta_pobresa_pendent)

    def test_ff_consulta_pobresa_pendent_sense_consulta(self):
        cursor = self.cursor
        uid = self.uid
        pol_obj = self.openerp.pool.get('giscedata.polissa')
        imd_obj = self.openerp.pool.get('ir.model.data')
        gff_obj = self.openerp.pool.get('giscedata.facturacio.factura')
        cups_obj = self.openerp.pool.get('giscedata.cups.ps')
        pol_id = imd_obj.get_object_reference(
            cursor, uid,
            'giscedata_polissa', 'polissa_0001'
        )[1]
        process_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_facturacio_comer_bono_social',
            'bono_social_pending_state_process'
        )[1]
        pol_obj.write(cursor, uid, pol_id, {'state': 'activa', 'process_id': process_id})
        pol = pol_obj.browse(cursor, uid, pol_id)
        consulta_state_id = imd_obj.get_object_reference(
            cursor, uid, 'som_account_invoice_pending', 'pendent_consulta_probresa_pending_state',
        )[1]
        fact_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_facturacio', 'factura_0002',
        )[1]
        girona_id = imd_obj.get_object_reference(
            cursor, uid, 'l10n_ES_toponyms', 'ES17',
        )[1]
        fact = gff_obj.browse(cursor, uid, fact_id)
        fact.write({
            'state': 'open',
            'type': 'out_invoice'
        })
        cups_obj.write(cursor, uid, pol.cups.id, {'id_provincia': girona_id})
        fact.set_pending(consulta_state_id)

        pol = pol_obj.browse(cursor, uid, pol_id)
        self.assertTrue(pol.consulta_pobresa_pendent)

    def test_ff_consulta_pobresa_pendent_polissa_correcte(self):
        cursor = self.cursor
        uid = self.uid
        self.openerp.pool.get('som.consulta.pobresa')
        pol_obj = self.openerp.pool.get('giscedata.polissa')
        imd_obj = self.openerp.pool.get('ir.model.data')
        pol_id = imd_obj.get_object_reference(
            cursor, uid,
            'giscedata_polissa', 'polissa_0003'
        )[1]
        pol = pol_obj.browse(cursor, uid, pol_id)

        self.assertFalse(pol.consulta_pobresa_pendent)
