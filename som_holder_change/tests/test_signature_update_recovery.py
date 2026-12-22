# -*- coding: utf-8 -*-
from __future__ import absolute_import

import mock
import pooler
from destral import testing
from psycopg2 import DataError


class TestSignatureUpdateRecovery(testing.OOTestCaseWithCursor):
    def setUp(self):
        super(TestSignatureUpdateRecovery, self).setUp()
        self.process_obj = self.openerp.pool.get("giscedata.signatura.process")
        self.request_obj = self.openerp.pool.get("som.holder.change.request")

    def test_false_result_recovers_transaction_without_discarding_prior_work(self):
        self.cursor.execute("CREATE TEMP TABLE signature_update_marker (value integer)")
        self.cursor.execute("INSERT INTO signature_update_marker VALUES (1)")

        def aborted_update(cursor, uid, ids, context=None):
            cursor.execute("INSERT INTO signature_update_marker VALUES (2)")
            try:
                cursor.execute("SELECT 1 / 0")
            except DataError:
                return False

        with mock.patch.object(self.process_obj, "update_info", side_effect=aborted_update):
            with mock.patch.object(self.request_obj, "search") as search:
                result = self.process_obj.update(self.cursor, self.uid, [42])

        self.assertIs(result, False)
        search.assert_not_called()
        self.cursor.execute("SELECT value FROM signature_update_marker")
        self.assertEqual(self.cursor.fetchall(), [(1,)])

    def test_success_still_archives_signed_documents(self):
        context = {"lang": "en_US"}
        with mock.patch.object(self.process_obj, "update_info", return_value=True):
            with mock.patch.object(self.request_obj, "search", return_value=[7]) as search:
                with mock.patch.object(self.request_obj, "_archive_signed_documents") as archive:
                    result = self.process_obj.update(
                        self.cursor, self.uid, 42, context=context
                    )

        self.assertIs(result, True)
        search.assert_called_once_with(
            self.cursor, self.uid, [("signature_process_id", "in", [42])], context=context
        )
        archive.assert_called_once_with(self.cursor, self.uid, 7, context=context)

    def test_unexpected_sql_error_is_not_swallowed_and_cursor_recovers(self):
        def broken_update(cursor, uid, ids, context=None):
            cursor.execute("SELECT 1 / 0")

        with mock.patch.object(self.process_obj, "update_info", side_effect=broken_update):
            with self.assertRaises(DataError):
                self.process_obj.update(self.cursor, self.uid, [42])

        self.cursor.execute("SELECT 1")
        self.assertEqual(self.cursor.fetchone(), (1,))

    def test_real_document_lock_defers_update_and_can_be_retried(self):
        db = pooler.get_db(self.cursor.dbname)
        with db.cursor() as fixture:
            fixture.execute(
                "INSERT INTO giscedata_signatura_process (subject, status, provider) "
                "VALUES ('Signature update lock regression', 'doing', 'signaturit') RETURNING id"
            )
            process_id = fixture.fetchone()[0]
            fixture.execute(
                "INSERT INTO giscedata_signatura_documents (process_id, status) "
                "VALUES (%s, 'draft') RETURNING id", (process_id,)
            )
            document_id = fixture.fetchone()[0]
            fixture.commit()

        provider_path = (
            "giscedata_signatura_documents_signaturit.giscedata_signatura_documents."
            "Signatura.update_signature"
        )
        try:
            with db.cursor() as worker:
                with db.cursor() as blocker:
                    blocker.execute(
                        "SELECT id FROM giscedata_signatura_documents WHERE id = %s "
                        "FOR NO KEY UPDATE", (document_id,)
                    )
                    with mock.patch(provider_path) as provider:
                        with mock.patch.object(self.request_obj, "search") as search:
                            result = self.process_obj.update(worker, self.uid, [process_id])
                    self.assertIs(result, False)
                    provider.assert_not_called()
                    search.assert_not_called()
                    worker.execute("SELECT 1")
                    self.assertEqual(worker.fetchone(), (1,))
                    blocker.rollback()

                with mock.patch(provider_path, return_value={"documents": []}) as provider:
                    self.assertTrue(self.process_obj.update(worker, self.uid, [process_id]))
                provider.assert_called_once()
                worker.rollback()
        finally:
            with db.cursor() as fixture:
                fixture.execute(
                    "DELETE FROM giscedata_signatura_documents WHERE id = %s", (document_id,)
                )
                fixture.execute(
                    "DELETE FROM giscedata_signatura_process WHERE id = %s", (process_id,)
                )
                fixture.commit()
