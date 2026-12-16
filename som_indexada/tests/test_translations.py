# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals

import base64
import imp
import os
import re

import mock
from babel.messages.pofile import read_po
from destral import testing
from destral.transaction import Transaction
from osv import osv
from tools import config


class TestIndexedTranslations(testing.OOTestCase):

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.addCleanup(self.txn.stop)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user
        self.module_path = os.path.dirname(os.path.dirname(__file__))
        path = os.path.join(self.module_path, 'migrations', '5.0.25.5.0',
                            'post-0004_load_module_translations.py')
        self.migration = imp.load_source('som_indexada_translation_migration', path)

    def _install_languages(self):
        langs = self.openerp.pool.get('res.lang')
        for code in ['ca_ES', 'es_ES', 'en_US']:
            if not langs.search(self.cursor, self.uid, [('code', '=', code)]):
                langs.create(self.cursor, self.uid, {
                    'name': code, 'code': code, 'translatable': True,
                })

    def test_catalogs_preserve_placeholders_csv_columns_and_html(self):
        with open(os.path.join(self.module_path, 'i18n', 'som_indexada.pot'), 'rb') as source:
            template = read_po(source)
        tokens = re.compile(
            r'\$\{[^}]+\}|\{[^{}]*\}|%[sd]|\bcoeficient_[kdh]\b|'
            r'\bF_(?:actual|nova)\b|<[^>]+>|€/MWh|€/kWh'
        )
        for lang in ['ca_ES', 'es_ES', 'en_US']:
            with open(os.path.join(self.module_path, 'i18n', lang + '.po'), 'rb') as source:
                catalog = read_po(source)
            for entry in template:
                if not entry.id:
                    continue
                translated = catalog.get(entry.id)
                self.assertIsNotNone(translated, (lang, entry.id))
                self.assertTrue(translated.string, (lang, entry.id))
                self.assertEqual(
                    sorted(tokens.findall(entry.id)), sorted(tokens.findall(translated.string)),
                    (lang, entry.id)
                )

    def test_migration_loads_installed_languages_idempotently(self):
        self._install_languages()
        self.migration.up(self.cursor, '0-dev')
        self.cursor.execute('SELECT COUNT(*) FROM ir_translation')
        count = self.cursor.fetchone()[0]
        self.migration.up(self.cursor, '0-dev')
        self.cursor.execute('SELECT COUNT(*) FROM ir_translation')
        self.assertEqual(count, self.cursor.fetchone()[0])
        for lang, expected in [
                ('ca_ES', "Data d'activació"),
                ('es_ES', "Fecha de activación"),
                ('en_US', "Activation date")]:
            self.cursor.execute(
                "SELECT value FROM ir_translation "
                "WHERE name = %s AND type = 'field' AND lang = %s AND src = %s",
                ('wizard.massive.k.change,activation_date', lang, "Data d'activació")
            )
            self.assertEqual(self.cursor.fetchone()[0], expected)

    def test_result_messages_follow_context_language(self):
        self._install_languages()
        self.migration.up(self.cursor, '0-dev')
        wizard = self.openerp.pool.get('wizard.massive.k.change')
        for lang, expected in [
                ('ca_ES', "Les pòlisses següents no existeixen: NO_EXISTEIX"),
                ('es_ES', "Los siguientes contratos no existen: NO_EXISTEIX"),
                ('en_US', "The following contracts do not exist: NO_EXISTEIX")]:
            wiz_id = wizard.create(self.cursor, self.uid, {
                'csv_file': base64.b64encode(
                    b'contracte;coeficient_k\nNO_EXISTEIX;8.548\n'
                ),
            })
            # Keep translation lookups on this transaction's cursor, as in migrations.
            with mock.patch.dict(config.options, {'update': {'som_indexada': True}}):
                wizard.change_k_from_csv(
                    self.cursor, self.uid, [wiz_id], context={'lang': lang}
                )
            self.assertEqual(wizard.browse(self.cursor, self.uid, wiz_id).info, expected)

    def test_csv_errors_follow_context_language(self):
        self._install_languages()
        self.migration.up(self.cursor, '0-dev')
        wizard = self.openerp.pool.get('wizard.massive.k.change')
        for lang, title, message in [
                ('ca_ES', "CSV incorrecte", "Cal una capçalera Contracte,F_actual,F_nova"),
                ('es_ES', "CSV incorrecto", "Se necesita una cabecera Contracte,F_actual,F_nova"),
                ('en_US', "Invalid CSV", "A Contracte,F_actual,F_nova header")]:
            wiz_id = wizard.create(self.cursor, self.uid, {
                'process_type': 'import_k_version',
                'csv_file': base64.b64encode(b'capcalera_incorrecta\n'),
            })
            with mock.patch.dict(config.options, {'update': {'som_indexada': True}}):
                with self.assertRaises(osv.except_osv) as error:
                    wizard.import_k_from_csv(
                        self.cursor, self.uid, [wiz_id], context={'lang': lang}
                    )
            self.assertEqual(error.exception.name, title)
            self.assertIn(message, error.exception.value)
