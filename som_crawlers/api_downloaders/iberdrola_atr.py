# -*- coding: utf-8 -*-
from __future__ import absolute_import

import io
import re
import zipfile

from lxml import etree
from six import string_types

from som_crawlers.api_downloaders.iberdrola import Iberdrola
from som_crawlers.models.exceptions import CrawlingProcessException, NoResultsException


class IberdrolaAtr(Iberdrola):
    max_pages = 100
    header_fields = (
        'CodigoREEEmpresaDestino', 'CodigoDelProceso', 'CodigoREEEmpresaEmisora',
        'CodigoDePaso', 'CodigoDeSolicitud', 'SecuencialDeSolicitud',
    )

    def __init__(self, config, process, destination):
        if not destination or not destination.strip():
            raise CrawlingProcessException("Cal configurar el codi REE de la companyia")
        self.destination = destination.strip()
        self.name = 'iberdrola_' + process
        self.process = process.upper()
        super(IberdrolaAtr, self).__init__(config)

    def download_files(self):
        messages = self._list_messages()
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
        headers = node.xpath('*[local-name()="Cabecera"]')
        if len(headers) != 1:
            raise CrawlingProcessException("Falta una capçalera ATR vàlida a la resposta d'i-DE")
        return tuple(self._field(headers[0], tag) for tag in self.header_fields)

    def _list_messages(self):
        start, end = self.get_intervals()
        payload = {
            'empresaDestino': self.destination,
            'grupoProceso': 'S',
            'proceso': self.process,
            'tipoInformacion': (
                'Pendientes Descargar' if self.config.pending_files_only else 'Todos'
            ),
            'mensajesFirmados': 'null',
        }
        for suffix, date in (('Desde', start), ('Hasta', end)):
            for field, pattern in (('fecha', '%Y-%m-%d'), ('hora', '%H'),
                                   ('minuto', '%M'), ('segundo', '%S')):
                payload[field + 'Recepcion' + suffix] = date.strftime(pattern)

        messages = []
        seen = set()
        for page in range(self.max_pages):
            payload['pagina'] = str(page)
            response = self._post_message('consultaMensajes', dict(payload))
            listing = self._parse_xml(response.content)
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
                if header[:2] != (self.destination, self.process):
                    raise CrawlingProcessException(
                        "i-DE ha retornat un ATR fora del filtre demanat"
                    )
                key = (self._field(row, 'ClaveInterna'), self._field(row, 'FechaRecepcion'))
                if not all(key) or key in seen:
                    raise CrawlingProcessException(
                        "Identificador ATR absent o repetit a consultaMensajes"
                    )
                seen.add(key)
                messages.append((key, header))
            if has_more == 'N':
                return messages
        raise CrawlingProcessException("S'ha superat el límit de pàgines ATR d'i-DE")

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

        # JSON already decoded the text; preserve the encoding declared by the ATR.
        declaration = re.match(
            u'^\ufeff?<\\?xml\\s+[^?]*\\bencoding\\s*=\\s*[\'\"]([^\'\"]+)', message,
        )
        try:
            content = message.encode(declaration.group(1) if declaration else 'utf-8')
        except (LookupError, UnicodeError):
            content = None
        if content is None or self._read_header(self._parse_xml(content)) != header:
            raise CrawlingProcessException("L'XML ATR no correspon al missatge demanat a i-DE")
        return content
