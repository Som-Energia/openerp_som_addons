# -*- coding: utf-8 -*-
from __future__ import absolute_import

from threading import Event, Thread
from uuid import uuid4

try:
    from queue import Queue
except ImportError:
    from Queue import Queue

import mock
import pooler
import psycopg2
from destral import testing
from destral.transaction import Transaction
from osv import osv


class TestHolderChangeSignatureConcurrency(testing.OOTestCase):
    """Use real independent transactions: savepoint cursors cannot test locks."""

    def setUp(self):
        self.txn = Transaction().start(self.database)
        self.cursor = self.txn.cursor
        self.uid = self.txn.user
        self.db = pooler.get_db(self.cursor.dbname)
        self.request_obj = self.openerp.pool.get("som.holder.change.request")
        self.www_obj = self.openerp.pool.get("som.holder.change.www")
        self.process_obj = self.openerp.pool.get("giscedata.signatura.process")
        self.subject = "Holder change concurrency {}".format(uuid4().hex)
        polissa_id = self.openerp.pool.get("ir.model.data").get_object_reference(
            self.cursor, self.uid, "giscedata_polissa", "polissa_tarifa_018"
        )[1]
        self.cups = "ES0021126262693495FV"
        self.request_id = self.request_obj.create(self.cursor, self.uid, {
            "polissa_id": polissa_id, "cups": self.cups, "owner_change_type": "T",
            "state": "awaiting_signature", "contract_pdf": b"JVBERi0xLjQ=",
            "payload": {"payment_type": "remesa", "contract_owner": {"lang": "en_US"}},
        })
        self.process_values = {
            "subject": self.subject, "provider": "signaturit", "lang": "en_US",
            "delivery_type": "url", "data": "{}", "template_res_id": self.request_id,
        }
        self.cursor.commit()

    def tearDown(self):
        try:
            self.cursor.rollback()
            process_ids = self.process_obj.search(
                self.cursor, self.uid, [("subject", "=", self.subject)]
            )
            self.request_obj.unlink(self.cursor, self.uid, [self.request_id])
            if process_ids:
                conversation_ids = [
                    process["conversation_id"][0]
                    for process in self.process_obj.read(
                        self.cursor, self.uid, process_ids, ["conversation_id"]
                    )
                ]
                self.process_obj.unlink(self.cursor, self.uid, process_ids)
                conversation_obj = self.openerp.pool.get("poweremail.conversation")
                remaining = conversation_obj.search(
                    self.cursor, self.uid, [("id", "in", conversation_ids)]
                )
                if remaining:
                    conversation_obj.unlink(self.cursor, self.uid, remaining)
            self.cursor.commit()
        finally:
            self.txn.stop()

    def test_concurrent_signing_creates_and_starts_only_one_process(self):
        self._check_concurrent_signing(existing_process=False)

    def test_concurrent_signing_starts_existing_process_only_once(self):
        self._check_concurrent_signing(existing_process=True)

    def test_combined_action_lock_survives_commits_until_email_step_finishes(self):
        def commit_and_reject_second_action(cursor, uid, ids, context=None):
            cursor.commit()
            with self.db.cursor() as another_cursor:
                with self.assertRaises(osv.except_osv):
                    self.request_obj.regenerate_and_send_signature(
                        another_cursor, uid, ids, context=context
                    )
            return True

        with mock.patch.object(
            self.request_obj, "regenerate_documents",
            side_effect=commit_and_reject_second_action,
        ) as regenerate:
            with mock.patch.object(
                self.request_obj, "prepare_signature",
                side_effect=commit_and_reject_second_action,
            ) as prepare:
                with mock.patch.object(self.request_obj, "send_sign_email") as send:
                    self.assertTrue(self.request_obj.regenerate_and_send_signature(
                        self.cursor, self.uid, [self.request_id]
                    ))
        regenerate.assert_called_once()
        prepare.assert_called_once()
        send.assert_called_once()
        with self.db.cursor() as another_cursor:
            another_cursor.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext(%s), %s)",
                ("som.holder.change.regenerate_and_send", self.request_id),
            )
            self.assertTrue(another_cursor.fetchone()[0], "Action lock was not released")

    def _check_concurrent_signing(self, existing_process):
        if existing_process:
            process_id = self.process_obj.create(self.cursor, self.uid, self.process_values.copy())
            self.request_obj.write(
                self.cursor, self.uid, [self.request_id], {"signature_process_id": process_id}
            )
            self.cursor.commit()

        ready = Queue()
        provider_calls = Queue()
        results = Queue()
        errors = Queue()
        release_requests = Event()
        release_provider = Event()
        original_get_request = self.www_obj._get_request

        def synchronized_get_request(cursor, uid, request_id, cups, context=None):
            request = original_get_request(cursor, uid, request_id, cups, context=context)
            # Both callers must observe the same initial association before
            # either can register/start a process (including lazy browse data).
            bool(request.signature_process_id)
            ready.put(True)
            if not release_requests.wait(10):
                raise AssertionError("Concurrent signing callers did not synchronize")
            return request

        def start_provider(cursor, uid, ids, context=None):
            process_id = ids[0]
            if self.process_obj.read(cursor, uid, process_id, ["signature_id"])["signature_id"]:
                return True
            provider_calls.put(process_id)
            if not release_provider.wait(10):
                raise AssertionError("Signature startup was not released")
            self.process_obj.write(
                cursor, uid, [process_id], {"signature_id": "provider-{}".format(process_id)}
            )
            return True

        def sign():
            try:
                with self.db.cursor() as cursor:
                    results.put(self.www_obj.sign_request(
                        cursor, self.uid, self.request_id, self.cups
                    ))
            except Exception as error:
                errors.put(error)

        with mock.patch.object(self.www_obj, "_get_request", side_effect=synchronized_get_request):
            with mock.patch.object(
                self.www_obj, "_signature_process_values", return_value=self.process_values
            ):
                with mock.patch.object(
                    self.www_obj, "_wait_for_signature_documents", return_value=True
                ):
                    with mock.patch.object(self.process_obj, "start", side_effect=start_provider):
                        with mock.patch.object(
                            self.www_obj, "_wait_for_signature_url",
                            return_value="https://app.signaturit.com/document/concurrent",
                        ):
                            workers = [Thread(target=sign) for _index in range(2)]
                            for worker in workers:
                                worker.start()
                            try:
                                ready.get(timeout=10)
                                ready.get(timeout=10)
                                release_requests.set()
                                process_id = provider_calls.get(timeout=10)
                                self._assert_startup_holds_process_lock(process_id)
                            finally:
                                release_requests.set()
                                release_provider.set()
                                for worker in workers:
                                    worker.join(15)
                            self.assertFalse(any(worker.is_alive() for worker in workers))

        if not errors.empty():
            raise errors.get()
        self.assertEqual(results.qsize(), 2)
        self.assertEqual(results.get(), results.get())
        self.assertTrue(provider_calls.empty(), "The provider was started more than once")
        process_ids = self.process_obj.search(
            self.cursor, self.uid, [("subject", "=", self.subject)]
        )
        self.assertEqual(len(process_ids), 1)
        request = self.request_obj.read(
            self.cursor, self.uid, self.request_id, ["signature_process_id"]
        )
        self.assertEqual(request["signature_process_id"][0], process_ids[0])

    def _assert_startup_holds_process_lock(self, process_id):
        with self.db.cursor() as cursor:
            try:
                cursor.execute(
                    "SELECT id FROM giscedata_signatura_process WHERE id = %s FOR UPDATE NOWAIT",
                    (process_id,),
                )
            except psycopg2.Error as error:
                self.assertEqual(error.pgcode, "55P03")
                cursor.rollback()
            else:
                self.fail("Signature startup must hold the process row lock")
            try:
                cursor.execute(
                    "SELECT id FROM som_holder_change_request WHERE id = %s FOR UPDATE NOWAIT",
                    (self.request_id,),
                )
            except psycopg2.Error as error:
                self.assertEqual(error.pgcode, "55P03")
                cursor.rollback()
            else:
                self.fail("Signature startup must also prevent concurrent holder corrections")

    def test_interrupted_preparation_can_be_retried_after_transaction_rollback(self):
        class WorkerStopped(BaseException):
            pass

        self.cursor.execute(
            "UPDATE som_holder_change_request SET state = 'received' WHERE id = %s",
            (self.request_id,),
        )
        self.cursor.commit()
        with mock.patch.object(self.request_obj, "_reserve_references"):
            with mock.patch.object(
                self.request_obj, "_simulate_holder_change", side_effect=WorkerStopped
            ):
                with self.assertRaises(WorkerStopped):
                    self.request_obj.prepare(self.cursor, self.uid, self.request_id)
        # A terminated RPC loses everything after the durable preparing marker.
        self.cursor.rollback()
        with self.db.cursor() as another_cursor:
            request = self.request_obj.read(
                another_cursor, self.uid, self.request_id, ["state", "documents_pending"]
            )
            self.assertEqual(request["state"], "preparing")
            self.assertTrue(request["documents_pending"])
            with mock.patch.object(self.request_obj, "_reserve_references"):
                with mock.patch.object(
                    self.request_obj, "_simulate_holder_change",
                    return_value={"contract_pdf": b"JVBERi1yZXRyeQ=="},
                ) as simulate:
                    self.request_obj.prepare(another_cursor, self.uid, self.request_id)
            simulate.assert_called_once()
            request = self.request_obj.read(
                another_cursor, self.uid, self.request_id, ["state", "documents_pending"]
            )
            self.assertEqual(request["state"], "awaiting_signature")
            self.assertFalse(request["documents_pending"])

    def test_live_preparation_rejects_prepare_and_regenerate_after_internal_commit(self):
        self.cursor.execute(
            "UPDATE som_holder_change_request SET state = 'received' WHERE id = %s",
            (self.request_id,),
        )
        self.cursor.commit()

        def simulate(cursor, uid, request_id, context=None):
            with self.db.cursor() as another_cursor:
                # The busy marker is visible, but the live preparation owns
                # the independent lock even after its main cursor committed.
                self.assertEqual(self.request_obj.read(
                    another_cursor, uid, request_id, ["state"]
                )["state"], "preparing")
                for action, ids in (
                    (self.request_obj.prepare, request_id),
                    (self.request_obj.regenerate_documents, [request_id]),
                ):
                    with self.assertRaises(osv.except_osv) as error:
                        action(another_cursor, uid, ids, context=context)
                    self.assertEqual(error.exception.name, "Request busy")
                    another_cursor.rollback()
            return {"contract_pdf": b"JVBERi1saXZl"}

        with mock.patch.object(self.request_obj, "_reserve_references"):
            with mock.patch.object(
                self.request_obj, "_simulate_holder_change", side_effect=simulate
            ) as simulation:
                self.request_obj.prepare(self.cursor, self.uid, self.request_id)
        simulation.assert_called_once()

    def test_failed_preparation_recovery_releases_lock_for_another_retry(self):
        self.cursor.execute(
            "UPDATE som_holder_change_request SET state = 'preparing', "
            "documents_pending = TRUE WHERE id = %s", (self.request_id,),
        )
        self.cursor.commit()
        with mock.patch.object(self.request_obj, "_validate_holder_for_documents"):
            with mock.patch.object(self.request_obj, "_reserve_references"):
                with mock.patch.object(
                    self.request_obj, "_simulate_holder_change",
                    side_effect=ValueError("broken PDF"),
                ):
                    self.request_obj.regenerate_documents(
                        self.cursor, self.uid, [self.request_id]
                    )
        request = self.request_obj.read(
            self.cursor, self.uid, self.request_id,
            ["state", "documents_pending", "error_message"],
        )
        self.assertEqual(request["state"], "validation_error")
        self.assertTrue(request["documents_pending"])
        self.assertIn("broken PDF", request["error_message"])
        self.cursor.commit()
        with self.db.cursor() as another_cursor:
            with mock.patch.object(self.request_obj, "_reserve_references"):
                with mock.patch.object(
                    self.request_obj, "_simulate_holder_change",
                    return_value={"contract_pdf": b"JVBERi1yZXRyeQ=="},
                ):
                    self.request_obj.prepare(another_cursor, self.uid, self.request_id)
            self.assertEqual(self.request_obj.read(
                another_cursor, self.uid, self.request_id, ["state"]
            )["state"], "awaiting_signature")

    def test_preparation_recovery_rejects_a_linked_signature(self):
        process_id = self.process_obj.create(self.cursor, self.uid, self.process_values)
        self.request_obj.write(
            self.cursor, self.uid, [self.request_id], {"signature_process_id": process_id}
        )
        self.cursor.execute(
            "UPDATE som_holder_change_request SET state = 'preparing' WHERE id = %s",
            (self.request_id,),
        )
        self.cursor.commit()
        with mock.patch.object(self.request_obj, "_simulate_holder_change") as simulate:
            for action, ids in (
                (self.request_obj.prepare, self.request_id),
                (self.request_obj.regenerate_documents, [self.request_id]),
            ):
                with self.db.cursor() as another_cursor:
                    with self.assertRaises(osv.except_osv):
                        action(another_cursor, self.uid, ids)
        simulate.assert_not_called()
        request = self.request_obj.read(
            self.cursor, self.uid, self.request_id, ["state", "signature_process_id"]
        )
        self.assertEqual(request["state"], "preparing")
        self.assertEqual(request["signature_process_id"][0], process_id)
