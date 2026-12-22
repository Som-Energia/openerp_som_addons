# -*- encoding: utf-8 -*-
from __future__ import absolute_import


from destral import testing
from destral.transaction import Transaction
from osv import osv
import mock


class TestSignLead(testing.OOTestCase):

    _signaturit_start_fnc = (
        'giscedata_signatura_documents_signaturit.giscedata_signatura_documents.'
        'GiscedataSignaturaProcess.start'
    )
    _cups = 'ES0177000000000000LR'

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user
        self.www_lead_o = self.get_model('som.lead.www')
        self.lead_o = self.get_model('giscedata.crm.lead')
        self.process_o = self.get_model('giscedata.signatura.process')
        self.document_o = self.get_model('giscedata.signatura.documents')
        self.ir_model_o = self.get_model('ir.model.data')
        self.config_o = self.get_model('res.config')
        self.payment_mode_o = self.get_model('payment.mode')
        self.config_o.set(self.cursor, self.uid, 'validar_lead_firmar_digitalment', 0)

    def tearDown(self):
        self.txn.stop()

    def get_model(self, model_name):
        return self.openerp.pool.get(model_name)

    def _create_lead(self, cups=None):
        cups = cups or self._cups
        stage_id = self.ir_model_o.get_object_reference(
            self.cursor, self.uid, 'som_leads_polissa', 'webform_stage_recieved'
        )[1]
        payment_mode_id = self.payment_mode_o.search(
            self.cursor, self.uid, [('name', '=', 'ENGINYERS')]
        )[0]
        lead_id = self.lead_o.create(
            self.cursor, self.uid,
            {
                'name': 'Test lead / {}'.format(cups),
                'cups': cups,
                'stage_id': stage_id,
                'state': 'open',
                'lang': 'en_US',
                'titular_email': 'test@example.org',
                'titular_nom': 'Test titular',
                'payment_mode_id': payment_mode_id,
            },
            context={}
        )
        self.cursor.commit()
        return lead_id

    def _signaturit_start_side_effect(self, signature_url='http://sign.url', status='wait'):
        def start(cr, uid, ids, context=None):
            self.process_o.write(
                cr, uid, ids,
                {'signature_url': signature_url, 'status': status},
                context=context
            )
            return True

        return start

    def test_signaturit_document_names_are_localized_without_extension(self):
        cases = [
            ('ca', 'contract', u'Contracte'),
            ('ca', 'mandate', u'Autorització bancària'),
            ('ca', 'summary', u'Resum de contractació'),
            ('es', 'contract', u'Contrato'),
            ('es', 'mandate', u'Autorización Bancaria'),
            ('es', 'summary', u'Resumen de Contratación'),
        ]
        for lang, document_type, expected in cases:
            result = self.document_o._get_signaturit_document_name(
                'giscedata.crm.lead.{}'.format(document_type),
                lang,
                'current-name.pdf'
            )
            self.assertEqual(result, expected)

        result = self.document_o._get_signaturit_document_name(
            'unknown.report', 'ca', 'current-name.pdf',
            'Contract Summary and Conditions'
        )
        self.assertEqual(result, u'Resum de contractació')

    @mock.patch(
        'giscedata_signatura_documents_signaturit.giscedata_signatura_documents.'
        'GiscedataSignaturaDocuments.generate_report'
    )
    def test_generate_report_localizes_and_stores_filename(self, generate_report_mock):
        document = mock.Mock(
            id=1,
            report_id=mock.Mock(report_name='giscedata.crm.lead.mandate')
        )
        generate_report_mock.return_value = None

        with mock.patch.object(self.document_o, 'browse', return_value=[document]):
            with mock.patch.object(
                self.document_o,
                'read',
                return_value={'filename': 'generated-name.pdf', 'doc_file': 'encoded'}
            ):
                with mock.patch.object(self.document_o, 'write') as write_mock:
                    result = self.document_o.generate_report(
                        self.cursor, self.uid, [1],
                        context={'lang': 'ca_ES', 'signaturit_document_names': True}
                    )

        expected_filename = u'Autorització bancària'
        self.assertEqual(result[1]['filename'], expected_filename)
        write_mock.assert_called_once_with(
            self.cursor, self.uid, 1,
            {'filename': expected_filename},
            context={'lang': 'ca_ES', 'signaturit_document_names': True}
        )

    def test_signaturit_document_names_fallback_to_original_name(self):
        filename = 'current-name.docx'
        result = self.document_o._get_signaturit_document_name(
            'unknown.report', 'en', filename
        )
        self.assertEqual(result, filename)

    def test_sign_lead_rejects_wrong_cups(self):
        lead_id = self._create_lead()

        with self.assertRaises(osv.except_osv):
            self.www_lead_o.sign_lead(self.cursor, self.uid, lead_id, 'ES999OF', context={})

    @mock.patch(_signaturit_start_fnc)
    def test_sign_lead_returns_signature_url(self, signaturit_start_mock):
        signaturit_start_mock.side_effect = self._signaturit_start_side_effect()
        lead_id = self._create_lead()

        with mock.patch.object(
            self.lead_o, 'check_start_signature_process', return_value=('end', '')
        ):
            result = self.www_lead_o.sign_lead(
                self.cursor, self.uid, lead_id, self._cups,
                context={'skip_validations': True}
            )

        self.assertEqual(result, {'url': 'http://sign.url'})

    @mock.patch(_signaturit_start_fnc)
    def test_sign_lead_starts_signature_with_signaturit_url_context(self, signaturit_start_mock):
        signaturit_start_mock.side_effect = self._signaturit_start_side_effect()
        lead_id = self._create_lead()

        with mock.patch.object(
            self.lead_o, 'check_start_signature_process', return_value=('end', '')
        ):
            self.www_lead_o.sign_lead(
                self.cursor, self.uid, lead_id, self._cups,
                context={'skip_validations': True}
            )

        context = signaturit_start_mock.call_args[1]['context']
        self.assertEqual(context['delivery_type'], 'url')
        self.assertEqual(context['provider'], 'signaturit')
        self.assertTrue(context['signaturit_document_names'])
        self.assertEqual(context['lang'], 'en_US')

    @mock.patch(_signaturit_start_fnc)
    def test_sign_lead_raises_when_signature_url_does_not_arrive(self, signaturit_start_mock):
        signaturit_start_mock.side_effect = self._signaturit_start_side_effect(
            signature_url=False, status='wait'
        )
        lead_id = self._create_lead()

        with mock.patch.object(
            self.lead_o, 'check_start_signature_process', return_value=('end', '')
        ):
            with mock.patch('som_leads_polissa.www.som_lead_www.time') as time_mock:
                time_mock.time.side_effect = [0, 201]
                with self.assertRaises(osv.except_osv):
                    self.www_lead_o.sign_lead(
                        self.cursor, self.uid, lead_id, self._cups,
                        context={'skip_validations': True}
                    )

    def test_send_sign_email_raises_when_signature_process_not_found(self):
        lead_id = self._create_lead()
        with self.assertRaises(osv.except_osv):
            self.lead_o.send_sign_email(self.cursor, self.uid, lead_id, context={})

    def _create_signature_process(self, lead_id, status):
        template_id = self.ir_model_o.get_object_reference(
            self.cursor, self.uid,
            'giscedata_crm_leads_signatura', 'alta_lead_signatura'
        )[1]
        process_id = self.process_o.create(
            self.cursor, self.uid,
            {
                'subject': 'Test process',
                'status': status,
                'signature_url': 'http://sign.url',
                'template_id': template_id,
                'template_res_id': lead_id,
                'lang': 'en_US',
                'recipients': [(0, 0, {
                    'name': 'Test titular',
                    'email': 'test@example.org',
                })],
            },
            context={}
        )
        lead = self.lead_o.browse(self.cursor, self.uid, lead_id)
        lead.write({'signature_process': process_id}, context={})
        return process_id

    def test_send_sign_email(self):
        mailbox_o = self.get_model('poweremail.mailbox')
        lead_id = self._create_lead()
        process_id = self._create_signature_process(lead_id, 'wait')

        with mock.patch.object(self.process_o, 'send_poweremail') as send_poweremail:
            with mock.patch.object(mailbox_o, 'search', return_value=[1]):
                with mock.patch.object(
                    mailbox_o, 'send_this_mail'
                ) as send_this_mail:
                    self.lead_o.send_sign_email(
                        self.cursor, self.uid, lead_id, context={}
                    )

        send_poweremail.assert_called_once_with(
            self.cursor, self.uid, [process_id], context={}
        )
        send_this_mail.assert_called_once_with(
            self.cursor, self.uid, [1], context={}
        )

    def test_send_sign_email_sends_both_emails_when_signature_is_doing(self):
        mailbox_o = self.get_model('poweremail.mailbox')
        lead_id = self._create_lead()
        process_id = self._create_signature_process(lead_id, 'doing')

        with mock.patch.object(self.process_o, 'send_poweremail') as send_poweremail:
            with mock.patch.object(mailbox_o, 'search', return_value=[1]):
                with mock.patch.object(
                    mailbox_o, 'send_this_mail'
                ) as send_this_mail:
                    with mock.patch(
                        'som_leads_polissa.models.giscedata_crm_lead.sleep'
                    ):
                        self.lead_o.send_sign_email(
                            self.cursor, self.uid, lead_id, context={}
                        )

        send_poweremail.assert_called_once_with(
            self.cursor, self.uid, [process_id], context={}
        )
        send_this_mail.assert_called_once_with(
            self.cursor, self.uid, [1], context={}
        )

    def test_send_sign_email_rejects_terminal_signature_states(self):
        mailbox_o = self.get_model('poweremail.mailbox')
        with mock.patch.object(self.process_o, 'send_poweremail') as send_poweremail:
            with mock.patch.object(mailbox_o, 'search') as search:
                with mock.patch.object(mailbox_o, 'send_this_mail') as send_this_mail:
                    for status in ('completed', 'canceled'):
                        lead_id = self._create_lead()
                        self._create_signature_process(lead_id, status)

                        with self.assertRaises(osv.except_osv):
                            self.lead_o.send_sign_email(
                                self.cursor, self.uid, lead_id, context={}
                            )

        send_poweremail.assert_not_called()
        search.assert_not_called()
        send_this_mail.assert_not_called()

    def test_retry_lead_activation_uses_recent_eligible_signatures(self):
        db = mock.MagicMock()
        tmp_cursor = db.cursor.return_value
        tmp_cursor.fetchall.return_value = [(10,)]

        with mock.patch(
                'som_leads_polissa.www.som_lead_www.pooler.get_db', return_value=db
        ):
            with mock.patch.object(self.www_lead_o, 'activate_lead_async') as activate:
                self.www_lead_o.retry_lead_activation_cron(
                    self.cursor, self.uid, [], context={}
                )

        query = tmp_cursor.execute.call_args[0][0]
        self.assertIn("c.state in ('draft', 'open', 'pending')", query)
        self.assertIn("'unsend', 'canceled', 'expired', 'declined', 'error'", query)
        self.assertIn('FOR UPDATE OF l skip locked', query)
        activate.assert_called_once_with(
            self.cursor, self.uid, 10, context={'attempts': 1}
        )

    def test_signature_in_progress_does_not_allow_activation(self):
        db = mock.MagicMock()
        tmp_cursor = db.cursor.return_value

        with mock.patch(
                'som_leads_polissa.www.som_lead_www.pooler.get_db', return_value=db
        ):
            with mock.patch.object(
                    self.lead_o, 'read', side_effect=[
                        {'signature_process': [10, 'PROC'], 'status_firma': 'doing'},
                        {'status_firma': 'doing'},
                    ]
            ):
                with mock.patch.object(self.process_o, 'update') as update:
                    result = self.www_lead_o._signature_allows_activation(
                        self.cursor, self.uid, 10, context={'attempts': 1}
                    )

        self.assertIsNone(result)
        update.assert_called_once_with(tmp_cursor, self.uid, [10], context={'attempts': 1})
        tmp_cursor.close.assert_called_once()

    def test_signature_update_false_defers_without_commit_or_status_reread(self):
        db = mock.MagicMock()
        tmp_cursor = db.cursor.return_value
        with mock.patch(
            'som_leads_polissa.www.som_lead_www.pooler.get_db', return_value=db
        ):
            with mock.patch.object(self.lead_o, 'read', return_value={
                'signature_process': [10, 'PROC'], 'status_firma': 'doing',
            }) as read:
                with mock.patch.object(self.process_o, 'update', return_value=False):
                    result = self.www_lead_o._signature_allows_activation(
                        self.cursor, self.uid, 10, context={'attempts': 1}
                    )

        self.assertIsNone(result)
        read.assert_called_once()
        tmp_cursor.commit.assert_not_called()
        tmp_cursor.close.assert_called_once()

    def test_deferred_signature_keeps_lead_eligible_for_cron(self):
        lead_id = self._create_lead()
        self._create_signature_process(lead_id, 'doing')
        self.cursor.commit()
        fields = ['state', 'stage_id', 'history_line', 'polissa_id']
        before = self.lead_o.read(self.cursor, self.uid, lead_id, fields)

        with mock.patch.object(self.process_o, 'update', return_value=False):
            with mock.patch.object(self.lead_o, 'create_entities') as create_entities:
                result = self.www_lead_o.activate_lead_sync(
                    self.cursor, self.uid, lead_id, context={'attempts': 1}
                )

        self.assertIs(result, False)
        create_entities.assert_not_called()
        self.assertEqual(
            self.lead_o.read(self.cursor, self.uid, lead_id, fields), before
        )
        self.assertIn(before['state'], ('draft', 'open', 'pending'))

    def test_activation_skips_in_progress_signature(self):
        with mock.patch.object(
                self.www_lead_o, '_signature_allows_activation', return_value=None
        ):
            with mock.patch.object(self.lead_o, 'write') as write:
                result = self.www_lead_o.activate_lead_sync(
                    self.cursor, self.uid, 10, context={}
                )

        self.assertFalse(result)
        write.assert_not_called()


class TestActivationMailAfterSignature(testing.OOTestCase):

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user
        self.www_lead_o = self.get_model('som.lead.www')

    def tearDown(self):
        self.txn.stop()

    def get_model(self, model_name):
        return self.openerp.pool.get(model_name)

    def _mock_lead(self, signature_status):
        lead_o = mock.MagicMock()
        lead_o.read.return_value = {
            'signature_process': [10, 'PROC'],
            'status_firma': signature_status,
        }
        return lead_o
