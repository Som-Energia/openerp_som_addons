# -*- coding: utf-8 -*-
from __future__ import absolute_import

from datetime import datetime
import io
import json
import zipfile

import mock
from destral import testing

from som_crawlers.api_downloaders import get_instance_from_api_module
from som_crawlers.models.exceptions import CrawlingProcessException, NoResultsException
from .test_iberdrola_api_downloaders import IberdrolaConfig


HEADER = '''<Cabecera>
    <CodigoREEEmpresaEmisora>0021</CodigoREEEmpresaEmisora>
    <CodigoREEEmpresaDestino>{destination}</CodigoREEEmpresaDestino>
    <CodigoDelProceso>C1</CodigoDelProceso>
    <CodigoDePaso>{step}</CodigoDePaso>
    <CodigoDeSolicitud>REQ1</CodigoDeSolicitud>
    <SecuencialDeSolicitud>01</SecuencialDeSolicitud>
</Cabecera>'''


class IberdrolaAtrApiDownloaderTests(testing.OOTestCase):
    def setUp(self):
        self.config = IberdrolaConfig()
        self.downloader = get_instance_from_api_module(self.config, 'iberdrola', 'c1')
        self.downloader.destination = '0123'
        self.addCleanup(self.downloader.session.close)
        self.downloader.get_intervals = mock.Mock(return_value=(
            datetime(2026, 12, 1, 7, 8, 9), datetime(2026, 12, 2, 10, 11, 12),
        ))
        self.post = self.downloader._post = mock.Mock()
        self.save_zip = self.downloader._save_zip = mock.Mock()

    def _listing(self, code=None, more='N', step='02', destination='0123'):
        row = ''
        if code:
            row = '''<Mensajes>{header}<ClaveInterna>{code}</ClaveInterna>
                     <FechaRecepcion>2026-12-01 10:11:12</FechaRecepcion></Mensajes>'''.format(
                header=HEADER.format(step=step, destination=destination), code=code,
            )
        xml = '<ListaMensajes xmlns="urn:test" HayMas="{}" HayMensajes="{}">{}</ListaMensajes>'
        content = xml.format(more, 'S' if row else 'N', row).encode()
        return mock.Mock(status_code=200, content=content)

    def _detail(self, step, destination='0123'):
        xml = u'<?xml version="1.0" encoding="ISO-8859-1"?><ATR>{}<Text>Instal·lació</Text></ATR>'
        body = xml.format(HEADER.format(step=step, destination=destination))
        response = mock.Mock(status_code=200)
        response.json.return_value = {'mensaje': body}
        return response, body.encode('iso-8859-1')

    def test_paginated_incoming_messages_are_published_as_zip(self):
        first, first_content = self._detail('01')
        second, second_content = self._detail('02')
        self.post.side_effect = [
            self._listing('101', more='S', step='01'), self._listing('102'), first, second,
        ]

        self.downloader.download_files()

        payload = {
            'empresaDestino': '0123', 'proceso': 'C1', 'grupoProceso': 'S',
            'tipoInformacion': 'Pendientes Descargar', 'mensajesFirmados': 'false',
            'empresaOrigen': '', 'grupoEmpresaOrigen': '', 'grupoEmpresaDestino': '',
            'paso': '', 'motivoBaja': '', 'codigoSolicitud': '', 'secuencialSolicitud': '',
            'cups': '', 'listadoCups': '',
            'fechaDescargaDesde': '', 'horaDescargaDesde': '',
            'minutoDescargaDesde': '', 'segundoDescargaDesde': '',
            'fechaDescargaHasta': '', 'horaDescargaHasta': '',
            'minutoDescargaHasta': '', 'segundoDescargaHasta': '',
            'fechaRecepcionDesde': '2026-12-01', 'horaRecepcionDesde': '07',
            'minutoRecepcionDesde': '08', 'segundoRecepcionDesde': '09',
            'fechaRecepcionHasta': '2026-12-02', 'horaRecepcionHasta': '10',
            'minutoRecepcionHasta': '11', 'segundoRecepcionHasta': '12',
        }
        self.assertEqual(self.post.call_args_list, [
            mock.call('API/gmagente/consultaMensajes', dict(payload, pagina='0')),
            mock.call('API/gmagente/consultaMensajes', dict(payload, pagina='1')),
            mock.call('API/gmagente/mensajeXML', {
                'codMensaje': '101', 'fechaRecepcion': '2026-12-01T10:11:12',
            }),
            mock.call('API/gmagente/mensajeXML', {
                'codMensaje': '102', 'fechaRecepcion': '2026-12-01T10:11:12',
            }),
        ])
        self.assertEqual(self.save_zip.call_count, 1)
        content = self.save_zip.call_args[0][0]
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(archive.namelist(), ['C1_000001.xml', 'C1_000002.xml'])
            self.assertEqual(archive.read('C1_000001.xml'), first_content)
            self.assertEqual(archive.read('C1_000002.xml'), second_content)

    def test_accepts_the_documented_json_wrapped_listing(self):
        listing = self._listing('101')
        xml = listing.content.decode('utf-8').replace('2026-12-01 10:11:12', '2026-12-01T10:11:12')
        listing.content = json.dumps({'xml': xml}).encode('utf-8')
        listing.json.return_value = {'xml': xml}
        detail, content = self._detail('02')
        self.post.side_effect = [listing, detail]

        self.downloader.download_files()

        self.assertEqual(self.post.call_args, mock.call('API/gmagente/mensajeXML', {
            'codMensaje': '101', 'fechaRecepcion': '2026-12-01T10:11:12',
        }))
        with zipfile.ZipFile(io.BytesIO(self.save_zip.call_args[0][0])) as archive:
            self.assertEqual(archive.read('C1_000001.xml'), content)

    def test_download_accepts_the_administration_sender_in_a1_01(self):
        self.downloader.process = 'A1'
        listing = self._listing('101', step='01')
        listing.content = listing.content.replace(b'C1', b'A1')
        detail, _ = self._detail('01')
        xml = detail.json.return_value['mensaje']
        detail.json.return_value['mensaje'] = xml.replace('C1', 'A1').replace(
            'CodigoREEEmpresaEmisora', 'CodigoEmpresaEmisora',
        )
        self.post.side_effect = [listing, detail]

        self.downloader.download_files()

        self.assertEqual(self.save_zip.call_count, 1)

    def test_download_accepts_the_r1_complaint_header(self):
        self.downloader.process = 'R1'
        listing = self._listing('101')
        listing.content = listing.content.replace(b'C1', b'R1').replace(b'REQ1', b'201607211259')
        message = u'''<?xml version="1.0" encoding="UTF-8"?>
<MensajeAceptacionReclamacion xmlns="http://localhost/elegibilidad">
  <CabeceraReclamacion>
    <CodigoREEEmpresaEmisora>0021</CodigoREEEmpresaEmisora>
    <CodigoREEEmpresaDestino>0123</CodigoREEEmpresaDestino>
    <CodigoDelProceso>R1</CodigoDelProceso>
    <CodigoDePaso>02</CodigoDePaso>
    <CodigoDeSolicitud>201607211259</CodigoDeSolicitud>
    <SecuencialDeSolicitud>01</SecuencialDeSolicitud>
    <FechaSolicitud>2016-07-21T12:59:47</FechaSolicitud>
  </CabeceraReclamacion>
  <AceptacionReclamacion>
    <DatosAceptacion>
      <FechaAceptacion>2016-07-21</FechaAceptacion>
      <CodigoReclamacionDistribuidora>1234</CodigoReclamacionDistribuidora>
    </DatosAceptacion>
  </AceptacionReclamacion>
</MensajeAceptacionReclamacion>'''
        detail = mock.Mock(status_code=200)
        detail.json.return_value = {'mensaje': message}
        self.post.side_effect = [listing, detail]

        self.downloader.download_files()

        self.save_zip.assert_called_once()
        with zipfile.ZipFile(io.BytesIO(self.save_zip.call_args[0][0])) as archive:
            self.assertEqual(archive.read('R1_000001.xml'), message.encode('utf-8'))

    def test_missing_ree_code_does_not_fall_back_to_bulk_download(self):
        self.downloader.destination = False

        with self.assertRaises(CrawlingProcessException):
            self.downloader.download_files()

        self.assertFalse(self.post.called)
        self.assertFalse(self.save_zip.called)

    def test_empty_listing_with_pending_filter_disabled(self):
        self.config.pending_files_only = False
        self.post.return_value = self._listing()

        with self.assertRaises(NoResultsException):
            self.downloader.download_files()

        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(self.post.call_args[0][1]['tipoInformacion'], 'Todos')
        self.assertFalse(self.save_zip.called)

    def test_rejects_outgoing_message_even_if_returned_by_listing(self):
        self.post.return_value = self._listing('101', destination='0021')

        with self.assertRaises(CrawlingProcessException):
            self.downloader.download_files()

        self.assertEqual(self.post.call_count, 1)
        self.assertFalse(self.save_zip.called)

    def test_does_not_publish_partial_zip_if_detail_differs_from_listing(self):
        first, _ = self._detail('01')
        wrong_message, _ = self._detail('05')
        self.post.side_effect = [
            self._listing('101', more='S', step='01'), self._listing('102'), first, wrong_message,
        ]

        with self.assertRaises(CrawlingProcessException):
            self.downloader.download_files()

        self.assertFalse(self.save_zip.called)

    def test_does_not_publish_when_api_repeats_a_page(self):
        self.post.return_value = self._listing('101', more='S')

        with self.assertRaises(CrawlingProcessException):
            self.downloader.download_files()

        self.assertEqual(self.post.call_count, 2)
        self.assertFalse(self.save_zip.called)
