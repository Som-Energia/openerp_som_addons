# -*- coding: utf-8 -*-
from __future__ import absolute_import
import io
import os
import re
import tempfile
import zipfile
import zlib

from lxml import etree
import requests
from requests.auth import HTTPBasicAuth
from six import string_types

from som_crawlers.api_downloaders import BaseApiDownloader
from som_crawlers.models.exceptions import (
    CrawlingProcessException, CrawlingLoginException, NoResultsException)


def instance(_config, **_kwargs):
    return Iberdrola(_config)


class Iberdrola(BaseApiDownloader):
    name = 'iberdrola'
    cod_portal = '0021'
    process = None
    request_timeout = 60
    download_timeout = 300
    default_url = 'https://www.i-de.es/pwelconq/services/arq/'
    max_pages = 100
    header_fields = (
        'CodigoREEEmpresaDestino', 'CodigoDelProceso', 'CodigoREEEmpresaEmisora',
        'CodigoDePaso', 'CodigoDeSolicitud', 'SecuencialDeSolicitud',
    )

    def __init__(self, config):
        super(Iberdrola, self).__init__(config)
        self.session = requests.Session()
        self.base_url = (config.url_portal or self.default_url).rstrip('/') + '/'
        self.destination = None

    def uses_destination_filter(self):
        return self.cod_portal == '0021' and self.process not in (None, 'F1', 'Q1')

    def _post(self, endpoint, payload, timeout=None, **kwargs):
        try:
            response = self.session.post(
                self.base_url + endpoint,
                json=payload,
                timeout=timeout or self.request_timeout,
                allow_redirects=False,
                **kwargs
            )
        except requests.RequestException:
            response = None

        # Raise outside the handler to avoid leaking the original exception
        # through Python 3's implicit exception chaining.
        if response is None:
            raise CrawlingProcessException(
                "Error de comunicació amb la API d'i-DE"
            )

        renewed_jwt = response.headers.get('jwt')
        if renewed_jwt:
            self.session.headers['jwt'] = renewed_jwt
        return response

    def start(self):
        try:
            self.login()
            self.download_files()
        finally:
            self.session.close()

    def login(self):
        if not self.config.api_key:
            raise CrawlingLoginException("Cal configurar l'API-Key d'i-DE")

        self.session.headers.update({
            "API-Key": self.config.api_key,
            "User-Agent": "portal_agentes",
            "Portal": self.cod_portal,
        })
        login_auth = HTTPBasicAuth(self.config.usuari, self.config.contrasenya)

        try:
            res = self._post(
                "LoginAPI",
                {"codPortal": self.cod_portal},
                auth=login_auth,
                headers={"Accept": "application/json"},
            )
        except CrawlingProcessException:
            raise CrawlingLoginException(
                "Error de comunicació durant el login a la API d'i-DE"
            )

        if res.status_code != 200:
            raise CrawlingLoginException(
                "Error d'autenticació a la API d'i-DE (HTTP {})".format(
                    res.status_code
                )
            )

        try:
            res_obj = res.json()
        except ValueError:
            raise CrawlingLoginException("La resposta del login no és JSON")

        required_keys = ('jwt', 'nombreCookie', 'tokenSeguridad')
        if (
            not isinstance(res_obj, dict)
            or res_obj.get('codigo') != 'OK'
            or res_obj.get('descripcion') != 'OK'
            or not all(res_obj.get(key) for key in required_keys)
        ):
            raise CrawlingLoginException(
                "Login rebutjat o resposta incompleta de la API d'i-DE"
            )

        self.session.headers.update({
            "jwt": res.headers.get('jwt') or res_obj['jwt'],
            "NOMBRETOKEN": res_obj['nombreCookie'],
            "IDEAUTH": res_obj['tokenSeguridad'],
        })

    def download_files(self):
        if self.uses_destination_filter():
            self._download_atr_files()
        else:
            self._download_bulk_files()

    def _download_bulk_files(self):
        self._save_zip(self._fetch_bulk_zip())

    def _fetch_bulk_zip(self):
        info_type = "Pendientes Descargar" if self.config.pending_files_only else "Todos"
        process = self.process or ""
        inici, final = self.get_intervals()

        download_body = {
            "marcados": False,
            "mensajesFirmados": False,
            "filtros": {
                "fechaDesde": inici.strftime("%d/%m/%Y %H:%M:%S"),
                "fechaHasta": final.strftime("%d/%m/%Y %H:%M:%S"),
                "tipoInformacion": info_type,
                "proceso": process,
                "cups": "",
            }
        }

        res = self._post(
            "DescargarMensajesMasivosAPI", download_body,
            timeout=self.download_timeout,
        )
        self._check_download_response(res)
        self._validate_zip(res.content)
        return res.content

    def _download_atr_files(self):
        destination = (self.destination or '').strip()
        if not destination:
            raise CrawlingProcessException("Cal configurar el codi REE de la companyia")
        messages = self._list_messages(destination)
        if not messages:
            raise NoResultsException("No hi ha missatges ATR entrants per descarregar")

        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            for index, (key, header) in enumerate(messages, 1):
                content = self._download_message(key, header)
                archive.writestr('{}_{:06d}.xml'.format(self.process, index), content)
        content = output.getvalue()
        self._validate_zip(content)
        self._save_zip(content)

    def _post_message(self, endpoint, payload):
        response = self._post('API/gmagente/' + endpoint, payload)
        try:
            self._check_download_response(response)
        except NoResultsException:
            # Only an explicit empty listing is a successful run with no results.
            raise CrawlingProcessException("Resposta inesperada d'i-DE a {}".format(endpoint))
        return response

    def _parse_xml(self, content):
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        try:
            root = etree.fromstring(content, parser=parser)
        except (etree.XMLSyntaxError, ValueError, LookupError):
            root = None
        if root is None or root.getroottree().docinfo.doctype:
            raise CrawlingProcessException("Resposta XML no vàlida d'i-DE")
        return root

    def _field(self, node, tag):
        return node.xpath('normalize-space(*[local-name()=$tag])', tag=tag)

    def _read_header(self, node):
        headers = node.xpath('*[local-name()="Cabecera" or local-name()="CabeceraReclamacion"]')
        if len(headers) != 1:
            raise CrawlingProcessException("Falta una capçalera ATR vàlida a la resposta d'i-DE")
        header = headers[0]
        fields = [self._field(header, tag) for tag in self.header_fields]
        # A1 uses an administration code instead of a REE code at one end.
        if fields[1] == 'A1':
            if fields[3] == '01':
                fields[2] = self._field(header, 'CodigoEmpresaEmisora') or fields[2]
            elif fields[3] == '02':
                fields[0] = self._field(header, 'CodigoEmpresaDestino') or fields[0]
        return tuple(fields)

    def _list_messages(self, destination):
        start, end = self.get_intervals()
        payload = {
            'empresaDestino': destination,
            'grupoProceso': 'S',
            'proceso': self.process,
            'tipoInformacion': (
                'Pendientes Descargar' if self.config.pending_files_only else 'Todos'
            ),
            'mensajesFirmados': 'false',
            # i-DE fails on the shorter payload even though these filters are optional.
            'empresaOrigen': '',
            'grupoEmpresaOrigen': '',
            'grupoEmpresaDestino': '',
            'paso': '',
            'motivoBaja': '',
            'codigoSolicitud': '',
            'secuencialSolicitud': '',
            'cups': '',
            'listadoCups': '',
        }
        for suffix, date in (('Desde', start), ('Hasta', end)):
            for field, pattern in (('fecha', '%Y-%m-%d'), ('hora', '%H'),
                                   ('minuto', '%M'), ('segundo', '%S')):
                payload[field + 'Recepcion' + suffix] = date.strftime(pattern)
                payload[field + 'Descarga' + suffix] = ''

        messages = []
        seen = set()
        for page in range(self.max_pages):
            payload['pagina'] = str(page)
            response = self._post_message('consultaMensajes', dict(payload))
            listing = self._parse_listing(response)
            has_more = listing.get('HayMas')
            has_messages = listing.get('HayMensajes')
            rows = listing.xpath('*[local-name()="Mensajes"]')
            if (etree.QName(listing).localname != 'ListaMensajes'
                    or has_more not in ('S', 'N')
                    or has_messages != ('S' if rows else 'N')
                    or (not rows and (page or has_more == 'S'))):
                raise CrawlingProcessException("Paginació inesperada a consultaMensajes d'i-DE")

            for row in rows:
                header = self._read_header(row)
                if header[:2] != (destination, self.process):
                    raise CrawlingProcessException(
                        "i-DE ha retornat un ATR fora del filtre demanat"
                    )
                received_at = self._field(row, 'FechaRecepcion')
                if received_at[10:11] == ' ':
                    received_at = received_at[:10] + 'T' + received_at[11:]
                key = (self._field(row, 'ClaveInterna'), received_at)
                if not all(key) or key in seen:
                    raise CrawlingProcessException(
                        "Identificador ATR absent o repetit a consultaMensajes"
                    )
                seen.add(key)
                messages.append((key, header))
            if has_more == 'N':
                return messages
        raise CrawlingProcessException("S'ha superat el límit de pàgines ATR d'i-DE")

    def _parse_listing(self, response):
        content = response.content
        # Production returns raw XML even with Content-Type: application/json.
        if content.lstrip().startswith(b'{'):
            try:
                data = response.json()
            except ValueError:
                data = None
            xml = data.get('xml') if isinstance(data, dict) else None
            if not isinstance(xml, string_types) or not xml.strip():
                raise CrawlingProcessException(
                    "i-DE no ha retornat el llistat XML a consultaMensajes"
                )
            content = self._encode_xml(xml)
        return self._parse_xml(content)

    def _download_message(self, key, header):
        response = self._post_message('mensajeXML', {
            'codMensaje': key[0],
            'fechaRecepcion': key[1],
        })
        try:
            data = response.json()
        except ValueError:
            data = None
        message = data.get('mensaje') if isinstance(data, dict) else None
        if not isinstance(message, string_types) or not message.strip():
            raise CrawlingProcessException("i-DE no ha retornat el contingut del missatge ATR")

        content = self._encode_xml(message)
        if self._read_header(self._parse_xml(content)) != header:
            raise CrawlingProcessException("L'XML ATR no correspon al missatge demanat a i-DE")
        return content

    def _encode_xml(self, text):
        # JSON already decoded the text; preserve the declared XML encoding.
        declaration = re.match(
            u'^\ufeff?<\\?xml\\s+[^?]*\\bencoding\\s*=\\s*[\'\"]([^\'\"]+)', text,
        )
        try:
            return text.encode(declaration.group(1) if declaration else 'utf-8')
        except (LookupError, UnicodeError):
            pass
        raise CrawlingProcessException("Codificació XML no vàlida a la resposta d'i-DE")

    def _check_download_response(self, response):
        if response.status_code in (401, 403):
            raise CrawlingLoginException(
                "Accés rebutjat durant la descàrrega d'i-DE (HTTP {})".format(
                    response.status_code
                )
            )

        if response.status_code == 400:
            # i-DE returns UTF-8 text without always declaring the encoding.
            message = response.content.decode('utf-8', 'replace').strip()
            if message.startswith('No se han encontrado mensajes para descargar.'):
                raise NoResultsException("No hi ha missatges per descarregar")
            if re.match(
                u'El número de mensajes [(][0-9]*[)] supera el límite '
                u'permitido [(]1000[)][.]', message
            ):
                raise CrawlingProcessException(
                    "La consulta supera el límit de 1000 missatges d'i-DE. "
                    "Cal reduir els filtres de descàrrega."
                )

        if response.status_code != 200:
            # Do not include arbitrary server response bodies in ERP logs.
            raise CrawlingProcessException(
                "Error en la descàrrega d'i-DE (HTTP {})".format(
                    response.status_code
                )
            )

    def _validate_zip(self, content):
        invalid_zip = False
        has_files = False
        try:
            with zipfile.ZipFile(io.BytesIO(content), 'r') as archive:
                has_files = any(
                    not item.filename.endswith('/') for item in archive.infolist()
                )
                invalid_zip = archive.testzip() is not None
        except (zipfile.BadZipfile, RuntimeError, NotImplementedError,
                EOFError, zlib.error):
            invalid_zip = True

        if invalid_zip:
            raise CrawlingProcessException(
                "La resposta d'i-DE no és un ZIP vàlid o està corrupte"
            )
        if not has_files:
            raise NoResultsException("El ZIP s'ha descarregat buit")

    def _save_zip(self, content):
        temporary_path = None
        write_failed = False
        try:
            descriptor, temporary_path = tempfile.mkstemp(
                prefix='.ide-', suffix='.part',
                # Keep partial files outside the directory scanned by the importer.
                dir=os.path.dirname(os.path.dirname(self.target_filename)),
            )
            with os.fdopen(descriptor, 'wb') as output:
                output.write(content)
            os.rename(temporary_path, self.target_filename)
            temporary_path = None
        except (IOError, OSError):
            write_failed = True
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    write_failed = True

        if write_failed:
            raise CrawlingProcessException("No s'ha pogut desar el ZIP d'i-DE")
