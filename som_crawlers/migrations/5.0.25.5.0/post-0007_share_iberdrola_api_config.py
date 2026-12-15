# -*- coding: utf-8 -*-
from __future__ import absolute_import

import json
import logging

import pooler


def up(cursor, installed_version):
    if not installed_version:
        return

    logger = logging.getLogger('openerp.migration')
    pool = pooler.get_pool(cursor.dbname)
    data_obj = pool.get('ir.model.data')
    task_obj = pool.get('som.crawlers.task')
    step_obj = pool.get('som.crawlers.task.step')
    cursor.execute("SELECT res_id FROM ir_model_data WHERE module = 'base' AND name = 'user_root'")
    uid = cursor.fetchone()[0]

    def reference(xml_id):
        return data_obj.get_object_reference(cursor, uid, 'som_crawlers', xml_id)[1]

    config_id = reference('iberdrola_api_conf')
    processes = (
        'a1', 'a3', 'b1', 'b2', 'c1', 'c2', 'd1', 'e1', 'e2',
        'f1', 'j1', 'm1', 'm2', 'p0', 'q1', 'r0', 'r1', 't1',
    )
    # The source records are noupdate. Change only the two affected fields.
    for portal in ('conquense', 'anselmo'):
        for process in processes:
            suffix = '{}_api_{}'.format(portal, process)
            task_id = reference('descargar_' + suffix)
            step_id = reference('pas_descarregar_' + suffix)
            task = task_obj.read(cursor, uid, task_id, ['configuracio_id'])
            if not task['configuracio_id'] or task['configuracio_id'][0] != config_id:
                task_obj.write(cursor, uid, [task_id], {'configuracio_id': config_id})

            step = step_obj.read(cursor, uid, step_id, ['params'])
            params = json.loads(step['params'])
            if params.get('api_portal') != portal:
                params['api_portal'] = portal
                step_obj.write(cursor, uid, [step_id], {'params': json.dumps(params)})

    logger.info('Shared the Iberdrola API configuration with Conquense and Anselmo tasks')


migrate = up
