# -*- coding: utf-8 -*-
from __future__ import absolute_import

import os
import shutil
import tempfile

import mock
from destral import testing
from destral.transaction import Transaction

from som_crawlers.api_downloaders import BaseApiDownloader
from som_crawlers.api_downloaders.iberdrola import Iberdrola


class SomCrawlersTaskStepTests(testing.OOTestCase):
    def setUp(self):
        self.pool = self.openerp.pool
        self.model_data = self.pool.get("ir.model.data")
        self.ir_attachment = self.pool.get("ir.attachment")
        self.task = self.pool.get("som.crawlers.task")
        self.task_step = self.pool.get("som.crawlers.task.step")
        self.result = self.pool.get("som.crawlers.result")
        self.pathFileActual = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..")

    def tearDown(self):
        pass

    def test_attach_file_ok(self):
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user
            result_id = self.model_data.get_object_reference(
                cursor, uid, "som_crawlers", "demo_result_1"
            )[1]
            os.system("mkdir " + self.pathFileActual + "/demo/screenshots")
            os.system(
                "cp "
                + self.pathFileActual
                + "/demo/anselmo_2022-07-26_15_11_GRCW_W4X151_20220726151137.zip "
                + self.pathFileActual
                + "/demo/screenshots/screenshots.zip"
            )

            attachment_id = self.task_step.attach_file(
                cursor, uid, self.pathFileActual + "/demo/screenshots", "screenshots.zip", result_id
            )

            self.assertTrue(attachment_id)
            self.assertTrue(
                self.ir_attachment.search(
                    cursor,
                    uid,
                    [
                        ("name", "=", "screenshots.zip"),
                        ("res_model", "=", "som.crawlers.result"),
                        ("res_id", "=", result_id),
                    ],
                )
            )
            self.assertFalse(
                os.path.exists(self.pathFileActual + "/demo/screenshots/screenshots.zip")
            )

    def test_attach_file_not_exist(self):
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user
            result_id = self.model_data.get_object_reference(
                cursor, uid, "som_crawlers", "demo_result_1"
            )[1]
            os.system("mkdir " + self.pathFileActual + "/demo/screenshots")

            with self.assertRaises(IOError) as context:
                self.task_step.attach_file(
                    cursor,
                    uid,
                    self.pathFileActual + "/demo/screenshots",
                    "screenshots.zip",
                    result_id,
                )

                self.assertTrue(
                    "IOError: [Errno 2] No such file or directory: " in context.exception
                )

    def test_download_api_files_passes_retailer_cdos_from_res_config(self):
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user
            self.pool.get("res.config").set(
                cursor, uid, "cide_retailer_cdos", "0762"
            )
            step_id = self.model_data.get_object_reference(
                cursor, uid, "som_crawlers", "pas_descarregar_cide_f1"
            )[1]
            result_id = self.model_data.get_object_reference(
                cursor, uid, "som_crawlers", "demo_result_1"
            )[1]

            with mock.patch(
                "som_crawlers.models.som_crawlers_task_step.get_instance_from_api_module"
            ) as get_instance, mock.patch.object(
                self.task_step, "attach_files_zip", return_value=""
            ):
                self.task_step.download_api_files(
                    cursor, uid, step_id, result_id
                )

            get_instance.assert_called_once_with(
                mock.ANY,
                "cide",
                "f1",
                retailer_cdos="0762",
            )
            get_instance.return_value.start.assert_called_once_with()

    def test_download_api_files_uses_own_portal_and_shared_iberdrola_config(self):
        output_path = tempfile.mkdtemp(prefix='test-ide-portals-')
        self.addCleanup(shutil.rmtree, output_path)
        downloaded = []

        def set_local_output(downloader, config):
            downloader.config = config
            directory = os.path.join(output_path, downloader.name)
            os.mkdir(directory)
            downloader.target_filename = os.path.join(directory, 'files.zip')

        def download_zip(downloader):
            downloaded.append((downloader.config.id, downloader.cod_portal))
            downloader.session.close()
            with open(downloader.target_filename, 'wb') as output:
                output.write(b'downloaded file')

        with Transaction().start(self.database) as txn:
            cursor, uid = txn.cursor, txn.user
            config_id = self.model_data.get_object_reference(
                cursor, uid, 'som_crawlers', 'iberdrola_api_conf'
            )[1]
            result_id = self.model_data.get_object_reference(
                cursor, uid, 'som_crawlers', 'demo_result_1'
            )[1]
            for portal, code in (('conquense', '0032'), ('anselmo', '0118')):
                step_id = self.model_data.get_object_reference(
                    cursor, uid, 'som_crawlers', 'pas_descarregar_{}_api_f1'.format(portal)
                )[1]
                with mock.patch.object(
                    BaseApiDownloader, '__init__', autospec=True, side_effect=set_local_output,
                ), mock.patch.object(
                    Iberdrola, 'start', autospec=True, side_effect=download_zip,
                ), mock.patch.object(
                    self.task_step, 'get_output_path', return_value=output_path,
                ), mock.patch.object(self.task_step, 'attach_file', return_value=False) as attach:
                    self.task_step.download_api_files(cursor, uid, step_id, result_id)

                self.assertEqual(downloaded[-1], (config_id, code))
                attach.assert_called_once_with(
                    cursor, uid, os.path.join(output_path, portal + '_f1'),
                    'files.zip', result_id, None,
                )

    def test_iberdrola_atr_download_uses_the_company_ree_code(self):
        with Transaction().start(self.database) as txn:
            cursor, uid = txn.cursor, txn.user
            partner = self.pool.get('res.users').browse(cursor, uid, uid).company_id.partner_id
            partner.write({'ref': '0123'})
            result_id = self.model_data.get_object_reference(
                cursor, uid, 'som_crawlers', 'demo_result_1',
            )[1]
            with mock.patch(
                'som_crawlers.api_downloaders.iberdrola.Iberdrola.start', autospec=True,
            ) as start, mock.patch.object(self.task_step, 'attach_files_zip', return_value=''):
                for process in ('c1', 'c2', 'f1', 'q1'):
                    step_id = self.model_data.get_object_reference(
                        cursor, uid, 'som_crawlers', 'pas_descarregar_iberdrola_api_' + process,
                    )[1]
                    self.task_step.download_api_files(cursor, uid, step_id, result_id)

            downloaders = [call[0][0] for call in start.call_args_list]
            self.assertEqual(
                [(downloader.process, downloader.destination) for downloader in downloaders],
                [('C1', '0123'), ('C2', '0123'), ('F1', None), ('Q1', None)],
            )
