# -*- coding: utf-8 -*-
from __future__ import absolute_import

import io
import os
import tempfile
import zipfile

import requests
from six import PY2, text_type

from som_crawlers.api_downloaders.cide import Cide, REQUEST_TIMEOUT, DOWNLOAD_REQUEST_TIMEOUT
from som_crawlers.models.exceptions import CrawlingProcessException, NoResultsException


MAX_ENTRY_SIZE = 50 * 1024 * 1024
MAX_TOTAL_SIZE = 1024 * 1024 * 1024
COPY_BLOCK_SIZE = 64 * 1024


def instance(_config, **kwargs):
    return CideF1(_config, **kwargs)


class CideF1(Cide):
    name = 'cide_f1'

    def start(self):
        self.login()
        self.download_files()

    def get_files_list(self):
        list_url = self.config.url_portal + "/invoices"
        inici, final = self.get_intervals()

        params = {
            "limit": -1,
            "document_type": "F1",
            "generation_date_from": inici.strftime("%Y-%m-%d"),
            "generation_date_to": final.strftime("%Y-%m-%d"),
        }

        if self.config.pending_files_only:
            params["downloaded"] = False
        params = self.with_retailer_cdos(params)

        try:
            res = requests.get(
                list_url, headers=self._auth_headers, params=params, timeout=REQUEST_TIMEOUT
            )
            if res.status_code != 200:
                raise CrawlingProcessException(
                    "Error en obtenir el llistat d'invoices. Codi d'estat: {}".format(
                        res.status_code
                    )
                )
            data = res.json()
            return data.get('results', [])
        except CrawlingProcessException as e:
            raise e
        except Exception as e:
            raise CrawlingProcessException("Error inesperat en obtenir el llistat: " + str(e))

    def download_files(self):
        files = self.get_files_list()

        if not files:
            raise NoResultsException("No s'han trobat factures per descarregar")

        download_url = self.config.url_portal + "/invoices/files"
        file_ids = [f['id'] for f in files if 'id' in f]

        if not file_ids:
            raise NoResultsException("No s'han trobat factures amb identificador")

        # CIDE requires fewer than 100 IDs per request. Publish only after
        # every batch has been downloaded and merged successfully.
        temporary_path = None
        try:
            descriptor, temporary_path = tempfile.mkstemp(
                prefix='.cide-f1-', suffix='.part',
                dir=os.path.dirname(os.path.dirname(self.target_filename))
            )
            with os.fdopen(descriptor, 'wb') as output:
                with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as merged:
                    names = set()
                    total_size = 0
                    for start in range(0, len(file_ids), 99):
                        params = self.with_retailer_cdos({
                            "file_id": file_ids[start:start + 99]
                        })
                        res = requests.get(
                            download_url, headers=self._auth_headers, params=params,
                            timeout=REQUEST_TIMEOUT
                        )
                        if res.status_code != 200:
                            message = "Error en la descàrrega d'invoices. Codi d'estat: {}".format(
                                res.status_code
                            )
                            try:
                                description = res.json().get('error_description')
                            except (ValueError, AttributeError):
                                description = None
                            detail = description or res.text
                            if detail:
                                if PY2 and isinstance(detail, text_type):
                                    detail = detail.encode('utf-8')
                                message += ': {}'.format(detail)
                            raise CrawlingProcessException(message)
                        signed_url = res.json().get('signedUrl')
                        if not signed_url:
                            raise CrawlingProcessException("La resposta no conté signedUrl")
                        response = requests.get(signed_url, timeout=DOWNLOAD_REQUEST_TIMEOUT)
                        if response.status_code != 200:
                            raise CrawlingProcessException(
                                "Error en descarregar des de l'URL signat. Codi: {}".format(
                                    response.status_code
                                )
                            )
                        with zipfile.ZipFile(io.BytesIO(response.content), 'r') as source:
                            for item in source.infolist():
                                if item.filename.endswith('/'):
                                    continue
                                if item.filename in names:
                                    raise CrawlingProcessException(
                                        "Nom de fitxer duplicat als ZIP de CIDE"
                                    )
                                if item.file_size > MAX_ENTRY_SIZE or (
                                    total_size + item.file_size > MAX_TOTAL_SIZE
                                ):
                                    raise CrawlingProcessException(
                                        "El ZIP de CIDE supera el límit de mida descomprimida"
                                    )
                                # Python 2 cannot stream writes via ZipFile.open. Copy to a
                                # temporary file, then let ZipFile.write stream from disk.
                                entry_path = None
                                try:
                                    entry_fd, entry_path = tempfile.mkstemp(
                                        prefix='.cide-f1-entry-',
                                        dir=os.path.dirname(os.path.dirname(self.target_filename))
                                    )
                                    entry_size = 0
                                    with os.fdopen(entry_fd, 'wb') as entry_output:
                                        with source.open(item, 'r') as entry_input:
                                            while True:
                                                block = entry_input.read(COPY_BLOCK_SIZE)
                                                if not block:
                                                    break
                                                entry_size += len(block)
                                                if entry_size > MAX_ENTRY_SIZE or (
                                                    total_size + entry_size > MAX_TOTAL_SIZE
                                                ):
                                                    raise CrawlingProcessException(
                                                        "El ZIP de CIDE supera el límit de mida "
                                                        "descomprimida"
                                                    )
                                                entry_output.write(block)
                                    merged.write(entry_path, item.filename)
                                finally:
                                    if entry_path is not None:
                                        os.unlink(entry_path)
                                names.add(item.filename)
                                total_size += entry_size
                    if not names:
                        raise NoResultsException("Els ZIP descarregats són buits")
            os.rename(temporary_path, self.target_filename)
            temporary_path = None
        except (CrawlingProcessException, NoResultsException):
            raise
        except Exception as e:
            raise CrawlingProcessException("Error inesperat durant la descàrrega: " + str(e))
        finally:
            if temporary_path is not None:
                os.unlink(temporary_path)
