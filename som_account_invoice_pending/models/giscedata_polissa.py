# -*- coding: utf-8 -*-
from __future__ import absolute_import

import logging
from osv import osv, fields
from tools.translate import _
from datetime import datetime, timedelta
from addons.giscedata_facturacio.giscedata_polissa import _get_polissa_from_invoice


class GiscedataPolissa(osv.osv):
    _name = 'giscedata.polissa'
    _inherit = 'giscedata.polissa'

    def _ff_consulta_pobresa_pendent(self, cr, uid, ids, name, args, context=None):
        logger = logging.getLogger(__name__)
        res = dict.fromkeys(ids, False)
        imd_obj = self.pool.get('ir.model.data')
        aips_obj = self.pool.get('account.invoice.pending.state')
        scp_obj = self.pool.get('som.consulta.pobresa')
        cfg_obj = self.pool.get('res.config')
        ndays = int(cfg_obj.get(cr, uid, 'nombre_dies_consulta_pobresa_vigent', '335'))

        try:
            consulta_state_id = imd_obj.get_object_reference(
                cr, uid, 'som_account_invoice_pending', 'pendent_consulta_probresa_pending_state',
            )[1]
        except ValueError as e:
            logger.warn(
                "pendent_consulta_probresa_pending_state is not ready "
                "(first installation), returning False as default: %s", e
            )
            return res
        tall_state_id = imd_obj.get_object_reference(
            cr, uid, 'giscedata_facturacio_comer_bono_social', 'tall_pending_state',
        )[1]
        weight_consulta = aips_obj.browse(cr, uid, consulta_state_id).weight
        weight_tall = aips_obj.browse(cr, uid, tall_state_id).weight
        start_day_valid = (datetime.today() - timedelta(days=ndays)).strftime('%Y-%m-%d')

        for pol_id in res:
            res[pol_id] = True
            pol = self.browse(cr, uid, pol_id)
            if pol.cups_np not in ["Barcelona", "Girona", "Lleida", "Tarragona"]:
                res[pol_id] = False
                continue
            if not pol.pending_state:
                res[pol_id] = False
                continue
            if pol.process_id.name != 'Bo Social':
                res[pol_id] = False
                continue

            pol_state_id = aips_obj.search(cr, uid, [
                ('process_id', '=', pol.process_id.id),
                ('name', '=', pol.pending_state)])[0]
            weight_polissa_state = aips_obj.browse(cr, uid, pol_state_id).weight
            if weight_polissa_state < weight_consulta or weight_polissa_state > weight_tall:
                res[pol_id] = False
                continue

            scp_list = scp_obj.search(cr, uid, [('polissa_id', '=', pol_id)])
            if not scp_list:  # No s'ha fet mai consulta pobresa
                continue

            # Check consulta pobresa activa < 11 mesos data_tancament (closed) o obertura (pending)  # noqa: 501
            for scp_id in scp_list:
                scp = scp_obj.browse(cr, uid, scp_id)
                if (scp.state == 'done' and scp.date_closed > start_day_valid) or (
                        scp.state == 'pending' and scp.date > start_day_valid):
                    res[pol_id] = False
                    break

        return res

    def change_state(self, cursor, uid, ids, context):
        values = self.read(cursor, uid, ids, ['invoice_id'])
        return _get_polissa_from_invoice(
            self, cursor, uid, [value['invoice_id'][0] for value in values])

    def _get_polissa_from_crm_case(self, cursor, uid, ids, context):
        scp_obj = self.pool.get('som.consulta.pobresa')
        scp_ids = scp_obj.search(cursor, uid, [('crm_id', 'in', ids)])
        scp_data = scp_obj.read(cursor, uid, scp_ids, ['polissa_id'], context)
        pol_ids = [scp['polissa_id'][0] for scp in scp_data]
        return pol_ids

    def move_enterprise_bosocial_to_default(self, cursor, uid, ids, context=None):
        """Revalidate the whole batch under row locks before changing the process."""
        if not ids:
            return 0
        ids = sorted(set(ids))
        imd_obj = self.pool.get('ir.model.data')
        partner_obj = self.pool.get('res.partner')
        source_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_facturacio_comer_bono_social',
            'bono_social_pending_state_process',
        )[1]
        default_id = imd_obj.get_object_reference(
            cursor, uid, 'account_invoice_pending', 'default_pending_state_process',
        )[1]
        if not source_id or not default_id or source_id == default_id:
            raise osv.except_osv(_('Error'), _('Els processos de tall no són vàlids.'))

        error = _('La selecció ha canviat o no és accessible. Torneu a executar l’auditoria.')
        if set(self.search(cursor, uid, [('id', 'in', ids)], context=context)) != set(ids):
            raise osv.except_osv(_('Error'), error)

        cursor.execute('''
            SELECT id FROM giscedata_polissa WHERE id IN %s ORDER BY id FOR UPDATE NOWAIT
        ''', (tuple(ids),))
        if len(cursor.fetchall()) != len(ids):
            raise osv.except_osv(_('Error'), error)

        policies = self.read(cursor, uid, ids, ['process_id', 'titular'], context=context)
        partner_ids = set()
        for policy in policies:
            if not policy['titular'] or (policy['process_id'] or [False])[0] != source_id:
                raise osv.except_osv(_('Error'), error)
            partner_ids.add(policy['titular'][0])

        if len(policies) != len(ids) or set(partner_obj.search(
            cursor, uid, [('id', 'in', sorted(partner_ids))], context=context,
        )) != partner_ids:
            raise osv.except_osv(_('Error'), error)

        # Keep the VAT stable through the ORM write, not just the policy fields.
        cursor.execute('''
            SELECT id FROM res_partner WHERE id IN %s ORDER BY id FOR UPDATE NOWAIT
        ''', (tuple(sorted(partner_ids)),))
        if len(cursor.fetchall()) != len(partner_ids):
            raise osv.except_osv(_('Error'), error)

        partners = partner_obj.read(cursor, uid, sorted(partner_ids), ['vat'], context=context)
        if len(partners) != len(partner_ids) or not all(
            partner_obj.is_enterprise_vat(partner['vat']) for partner in partners
        ):
            raise osv.except_osv(_('Error'), error)

        if not self.write(cursor, uid, ids, {'process_id': default_id}, context=context):
            raise osv.except_osv(_('Error'), _('No s’ha pogut canviar el procés de tall.'))
        return len(ids)

    _CHANGE_PENDING_STATE = {
        'giscedata.polissa': (lambda self, cr, uid, ids, c={}: ids, ['pending_state'], 20),
        'account.invoice': (_get_polissa_from_invoice, ['state', 'residual', 'pending_state'], 30),
        'account.invoice.pending.history': (change_state, ['change_date'], 10),
        'crm.case': (_get_polissa_from_crm_case, ['state'], 10),
    }

    _columns = {
        'consulta_pobresa_pendent': fields.function(
            _ff_consulta_pobresa_pendent,
            method=True,
            type='boolean',
            string='Consulta pobresa pendent',
            store=_CHANGE_PENDING_STATE
        ),
    }


GiscedataPolissa()
