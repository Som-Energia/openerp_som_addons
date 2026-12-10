# -*- coding: utf-8 -*-
from __future__ import absolute_import

from datetime import datetime
import io
import os
import shutil
import tempfile
import zipfile

import mock
from destral import testing

from som_crawlers.api_downloaders.cide import (
    Cide,
    DOWNLOAD_REQUEST_TIMEOUT,
    REQUEST_TIMEOUT,
)
from som_crawlers.api_downloaders.cide_f1 import CideF1
from som_crawlers.api_downloaders.cide_switching import CideSwitching
from som_crawlers.models.exceptions import CrawlingProcessException


class CideConfig(object):
    url_portal = "https://cide.example/api"
    usuari = "user"
    contrasenya = "password"
    pending_files_only = False


class CideApiDownloadersTests(testing.OOTestCase):
    def build_downloader(self, downloader_class):
        downloader = downloader_class(CideConfig(), retailer_cdos="0762")
        downloader._auth_headers = {"Authorization": "Bearer token"}
        return downloader

    def response(self, data=None, content="zip content"):
        response = mock.Mock(status_code=200, content=content)
        response.json.return_value = data or {}
        return response

    def test_requires_retailer_cdos(self):
        with self.assertRaises(CrawlingProcessException):
            Cide(CideConfig())

    @mock.patch("som_crawlers.api_downloaders.cide.requests.get")
    def test_login_does_not_send_retailer_cdos(self, request_get):
        request_get.return_value = self.response({"token": "token"})
        downloader = self.build_downloader(Cide)

        downloader.login()

        request_get.assert_called_once_with(
            "https://cide.example/api/token",
            auth=mock.ANY,
            timeout=REQUEST_TIMEOUT,
        )

    @mock.patch("som_crawlers.api_downloaders.cide_f1.requests.get")
    def test_f1_list_sends_retailer_cdos(self, request_get):
        request_get.return_value = self.response({"results": []})
        downloader = self.build_downloader(CideF1)
        downloader.get_intervals = mock.Mock(
            return_value=(datetime(2026, 9, 1), datetime(2026, 9, 3))
        )

        downloader.get_files_list()

        request_get.assert_called_once_with(
            "https://cide.example/api/invoices",
            headers=downloader._auth_headers,
            params={
                "limit": -1,
                "document_type": "F1",
                "generation_date_from": "2026-09-01",
                "generation_date_to": "2026-09-03",
                "retailer_cdos": "0762",
            },
            timeout=REQUEST_TIMEOUT,
        )

    @mock.patch("som_crawlers.api_downloaders.cide_f1.requests.get")
    def test_f1_download_batches_and_merges(self, request_get):
        downloader = self.build_downloader(CideF1)
        downloader.get_files_list = mock.Mock(return_value=[{"id": i} for i in range(116)])
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        output_dir = os.path.join(root, 'output')
        os.mkdir(output_dir)
        downloader.target_filename = os.path.join(output_dir, 'result.zip')

        def make_zip(filename):
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w') as archive:
                archive.writestr(filename, 'data')
            return output.getvalue()

        request_get.side_effect = [
            self.response({"signedUrl": "https://files.example/1"}),
            self.response(content=make_zip('one.xml')),
            self.response({"signedUrl": "https://files.example/2"}),
            self.response(content=make_zip('two.xml')),
        ]
        downloader.download_files()

        calls = request_get.call_args_list
        self.assertEqual(calls[0][1]['params'], {
            'file_id': list(range(99)), 'retailer_cdos': '0762'
        })
        self.assertEqual(calls[2][1]['params'], {
            'file_id': list(range(99, 116)), 'retailer_cdos': '0762'
        })
        with zipfile.ZipFile(downloader.target_filename) as archive:
            self.assertEqual(sorted(archive.namelist()), ['one.xml', 'two.xml'])

    @mock.patch("som_crawlers.api_downloaders.cide_f1.requests.get")
    def test_f1_failed_later_batch_does_not_publish_partial_zip(self, request_get):
        downloader = self.build_downloader(CideF1)
        downloader.get_files_list = mock.Mock(return_value=[{"id": i} for i in range(100)])
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        output_dir = os.path.join(root, 'output')
        os.mkdir(output_dir)
        downloader.target_filename = os.path.join(output_dir, 'result.zip')
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            archive.writestr('one.xml', 'data')
        failure = self.response({'error_description': 'file_id must be less than 100'})
        failure.status_code = 400
        request_get.side_effect = [
            self.response({"signedUrl": "https://files.example/1"}),
            self.response(content=output.getvalue()),
            failure,
        ]
        with self.assertRaises(CrawlingProcessException) as error:
            downloader.download_files()
        self.assertIn('file_id must be less than 100', str(error.exception))
        self.assertFalse(os.path.exists(downloader.target_filename))
        self.assertEqual(os.listdir(root), ['output'])

    @mock.patch("som_crawlers.api_downloaders.cide_f1.requests.get")
    def test_f1_error_reports_description_and_non_json_response(self, request_get):
        downloader = self.build_downloader(CideF1)
        downloader.get_files_list = mock.Mock(return_value=[{'id': 1}])
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        output_dir = os.path.join(root, 'output')
        os.mkdir(output_dir)
        downloader.target_filename = os.path.join(output_dir, 'result.zip')
        failure = self.response({'error_description': u'Error de connexió'})
        failure.status_code = 400
        failure.text = 'plain text error'
        request_get.return_value = failure
        with self.assertRaises(CrawlingProcessException) as error:
            downloader.download_files()
        self.assertIn('400', str(error.exception))
        self.assertIn(u'Error de connexió'.encode('utf-8'), str(error.exception).encode('utf-8')
                      if not isinstance(str(error.exception), bytes) else str(error.exception))
        failure.json.side_effect = ValueError('invalid JSON')
        with self.assertRaises(CrawlingProcessException) as error:
            downloader.download_files()
        self.assertIn('400', str(error.exception))
        self.assertIn('plain text error', str(error.exception))

    @mock.patch("som_crawlers.api_downloaders.cide_f1.requests.get")
    def test_f1_duplicate_names_rejected_without_partial_zip(self, request_get):
        downloader = self.build_downloader(CideF1)
        downloader.get_files_list = mock.Mock(return_value=[{'id': i} for i in range(100)])
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        os.mkdir(os.path.join(root, 'output'))
        downloader.target_filename = os.path.join(root, 'output', 'result.zip')
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            archive.writestr('duplicate.xml', 'data')
        request_get.side_effect = [
            self.response({'signedUrl': 'https://files.example/1'}),
            self.response(content=output.getvalue()),
            self.response({'signedUrl': 'https://files.example/2'}),
            self.response(content=output.getvalue()),
        ]
        with self.assertRaises(CrawlingProcessException) as error:
            downloader.download_files()
        self.assertIn('duplicat', str(error.exception))
        self.assertFalse(os.path.exists(downloader.target_filename))
        self.assertEqual(os.listdir(root), ['output'])

    @mock.patch('som_crawlers.api_downloaders.cide_f1.MAX_TOTAL_SIZE', 6)
    @mock.patch('som_crawlers.api_downloaders.cide_f1.MAX_ENTRY_SIZE', 5)
    @mock.patch('som_crawlers.api_downloaders.cide_f1.requests.get')
    def test_f1_uncompressed_size_limits(self, request_get):
        downloader = self.build_downloader(CideF1)
        downloader.get_files_list = mock.Mock(return_value=[{'id': 1}])
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        os.mkdir(os.path.join(root, 'output'))
        downloader.target_filename = os.path.join(root, 'output', 'result.zip')
        for entries in [[('large.xml', '123456')], [('a.xml', '1234'), ('b.xml', '123')]]:
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w') as archive:
                for name, content in entries:
                    archive.writestr(name, content)
            request_get.side_effect = [
                self.response({'signedUrl': 'https://files.example/1'}),
                self.response(content=output.getvalue()),
            ]
            with self.assertRaises(CrawlingProcessException) as error:
                downloader.download_files()
            self.assertIn('límit', str(error.exception))
            self.assertFalse(os.path.exists(downloader.target_filename))
            self.assertEqual(os.listdir(root), ['output'])

    @mock.patch("som_crawlers.api_downloaders.cide_switching.requests.get")
    def test_switching_list_sends_retailer_cdos(self, request_get):
        request_get.return_value = self.response({"results": []})
        downloader = self.build_downloader(CideSwitching)
        downloader.get_intervals = mock.Mock(
            return_value=(datetime(2026, 9, 1), datetime(2026, 9, 3))
        )

        downloader.get_files_list()

        request_get.assert_called_once_with(
            "https://cide.example/api/switching",
            headers=downloader._auth_headers,
            params={
                "limit": -1,
                "generation_date_from": "2026-09-01",
                "generation_date_to": "2026-09-03",
                "type": ["OUT"],
                "retailer_cdos": "0762",
            },
            timeout=REQUEST_TIMEOUT,
        )

    @mock.patch("som_crawlers.api_downloaders.cide_switching.requests.get")
    def test_switching_download_sends_retailer_cdos(self, request_get):
        request_get.return_value = self.response(
            {"signedUrl": "https://files.example/switching.zip"}
        )
        downloader = self.build_downloader(CideSwitching)
        downloader.get_files_list = mock.Mock(return_value=[{"id": 3}])
        downloader.download_file = mock.Mock()

        downloader.download_files()

        request_get.assert_called_once_with(
            "https://cide.example/api/switching/files",
            headers=downloader._auth_headers,
            params={"file_id": [3], "retailer_cdos": "0762"},
            timeout=REQUEST_TIMEOUT,
        )

    @mock.patch("som_crawlers.api_downloaders.cide.requests.get")
    def test_signed_url_does_not_send_retailer_cdos(self, request_get):
        request_get.return_value = self.response()
        request_get.return_value.status_code = 500
        downloader = self.build_downloader(Cide)

        with self.assertRaises(CrawlingProcessException):
            downloader.download_file("https://files.example/file.zip")

        request_get.assert_called_once_with(
            "https://files.example/file.zip", timeout=DOWNLOAD_REQUEST_TIMEOUT
        )
