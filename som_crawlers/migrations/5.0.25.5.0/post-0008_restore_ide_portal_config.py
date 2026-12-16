# -*- coding: utf-8 -*-
from __future__ import absolute_import

import logging

import pooler


def up(cursor, installed_version):
    if not installed_version:
        return

    pool = pooler.get_pool(cursor.dbname)
    data_obj = pool.get('ir.model.data')
    task_obj = pool.get('som.crawlers.task')
    cursor.execute("SELECT res_id FROM ir_model_data WHERE module = 'base' AND name = 'user_root'")
    uid = cursor.fetchone()[0]

    def reference(xml_id):
        return data_obj.get_object_reference(cursor, uid, 'som_crawlers', xml_id)[1]

    shared_config_id = reference('iberdrola_api_conf')
    processes = (
        'a1', 'a3', 'b1', 'b2', 'c1', 'c2', 'd1', 'e1', 'e2',
        'f1', 'j1', 'm1', 'm2', 'p0', 'q1', 'r0', 'r1', 't1',
    )
    logger = logging.getLogger('openerp.migration')
    for portal in ('conquense', 'anselmo'):
        config_id = reference(portal + '_api_conf')
        task_ids = [
            reference('descargar_{}_api_{}'.format(portal, process))
            for process in processes
        ]
        # Undo only the shared configuration, including on inactive tasks.
        shared_tasks = task_obj.search(cursor, uid, [
            ('id', 'in', task_ids), ('configuracio_id', '=', shared_config_id),
        ], context={'active_test': False})
        if shared_tasks:
            task_obj.write(cursor, uid, shared_tasks, {'configuracio_id': config_id})
        logger.info('Restored %s API task configuration for %d tasks', portal, len(shared_tasks))


migrate = up
