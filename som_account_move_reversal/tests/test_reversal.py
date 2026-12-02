# -*- coding: utf-8 -*-
from __future__ import absolute_import

from destral import testing
import mock
from osv import osv


class TestReversal(testing.OOTestCaseWithCursor):
    def setUp(self):
        super(TestReversal, self).setUp()
        cr, uid = self.cursor, self.uid
        pool = self.openerp.pool
        self.moves = pool.get("account.move")
        self.periods = pool.get("account.period")
        data = pool.get("ir.model.data")
        account_id = pool.get("account.account").search(cr, uid, [
            ("type", "not in", ["view", "closed"]), ("currency_id", "=", False)
        ], limit=1)[0]
        partner_id = data.get_object_reference(cr, uid, "base", "res_partner_agrolait")[1]
        analytic_journal = pool.get("account.analytic.journal").create(cr, uid, {
            "name": "Reversal", "code": "REV", "type": "general",
        })
        journal_id = pool.get("account.journal").create(cr, uid, {
            "name": "Reversal", "code": "REV", "type": "general",
            "view_id": data.get_object_reference(cr, uid, "account", "account_journal_view")[1],
            "sequence_id": data.get_object_reference(cr, uid, "account", "sequence_journal")[1],
            "analytic_journal_id": analytic_journal,
        })
        year_id = pool.get("account.fiscalyear").create(cr, uid, {
            "name": "Reversal", "code": "REV",
            "date_start": "2026-01-01", "date_stop": "2026-12-31",
        })
        self.period_id = self.periods.create(cr, uid, {
            "name": "Reversal", "code": "REV", "fiscalyear_id": year_id,
            "date_start": "2026-01-01", "date_stop": "2026-01-31",
        })
        self.date = "2026-01-15"
        analytic_id = pool.get("account.analytic.account").create(cr, uid, {
            "name": "Reversal analytic",
        })
        self.move_id = self.moves.create(cr, uid, {
            "journal_id": journal_id, "period_id": self.period_id, "date": self.date,
            "line_id": [(0, 0, {
                "name": "Reversal test", "account_id": account_id,
                "partner_id": partner_id, "date": self.date,
                "debit": debit, "credit": credit,
                "analytic_account_id": analytic_id if debit else False,
            }) for debit, credit in [(100, 0), (0, 100)]],
        })
        self.moves.post(cr, uid, [self.move_id])

    def test_reverse_preserves_original_and_inverts_analytics(self):
        cr, uid = self.cursor, self.uid
        source = self.moves.browse(cr, uid, self.move_id)
        before = self.moves._analytic_totals(source)
        self.assertTrue(before)
        reverse_id = self.moves.reverse_manual_entry(
            cr, uid, self.move_id, self.period_id, self.date
        )
        original = self.moves.browse(cr, uid, self.move_id)
        reverse = self.moves.browse(cr, uid, reverse_id)
        self.assertEqual(original.state, "posted")
        self.assertEqual(reverse.state, "posted")
        self.assertEqual(reverse.reversal_source_id.id, self.move_id)
        self.assertEqual(reverse.date, self.date)
        self.assertEqual(reverse.period_id.id, self.period_id)
        self.assertEqual(self.moves._analytic_totals(original), before)
        self.assertEqual(self.moves._analytic_totals(reverse),
                         dict((key, -value) for key, value in before.items()))
        self.assertEqual(sorted((line.debit, line.credit) for line in reverse.line_id),
                         sorted((line.credit, line.debit) for line in original.line_id))

    def test_different_date_is_rejected(self):
        with self.assertRaises(osv.except_osv):
            self.moves.reverse_manual_entry(
                self.cursor, self.uid, self.move_id, self.period_id, "2026-01-16"
            )

    def test_closed_period_is_rejected(self):
        self.periods.write(self.cursor, self.uid, [self.period_id], {"state": "done"})
        with self.assertRaises(osv.except_osv):
            self.moves.reverse_manual_entry(
                self.cursor, self.uid, self.move_id, self.period_id, self.date
            )

    def test_reverse_analytic_distribution(self):
        cr, uid = self.cursor, self.uid
        pool = self.openerp.pool
        source = self.moves.browse(cr, uid, self.move_id)
        analytic = pool.get("account.analytic.account")
        first = analytic.create(cr, uid, {"name": "First distribution account"})
        second = analytic.create(cr, uid, {"name": "Second distribution account"})
        distribution = pool.get("account.analytic.distribution").create(cr, uid, {
            "name": "Reversal distribution", "code": "REV",
            "journal_id": source.journal_id.analytic_journal_id.id,
            "account_ids": [
                (0, 0, {"analytic_account_id": first, "rate": 60}),
                (0, 0, {"analytic_account_id": second, "rate": 40}),
            ],
        })
        move_id = self.moves.create(cr, uid, {
            "journal_id": source.journal_id.id, "period_id": self.period_id,
            "date": self.date,
            "line_id": [(0, 0, {
                "name": line.name, "account_id": line.account_id.id,
                "partner_id": line.partner_id.id, "date": self.date,
                "debit": line.debit, "credit": line.credit,
                "analytic_account_id": line.analytic_account_id.id or False,
                "analytics_id": distribution if line.debit else False,
            }) for line in source.line_id],
        })
        self.moves.post(cr, uid, [move_id])
        original = self.moves.browse(cr, uid, move_id)
        totals = self.moves._analytic_totals(original)
        self.assertTrue(any(key[0] == first for key in totals))
        self.assertTrue(any(key[0] == second for key in totals))
        reverse_id = self.moves.reverse_manual_entry(cr, uid, move_id, self.period_id, self.date)
        reversal = self.moves.browse(cr, uid, reverse_id)
        self.assertEqual(self.moves._analytic_totals(reversal),
                         dict((key, -value) for key, value in totals.items()))

    def test_analytic_mismatch_rolls_back_reversal_transaction(self):
        cr, uid = self.cursor, self.uid
        original = self.moves.browse(cr, uid, self.move_id)
        original_totals = self.moves._analytic_totals(original)
        line_obj = self.openerp.pool.get("account.move.line")
        original_method = line_obj.create_analytic_lines_data

        def altered(cursor, user, line):
            values = original_method(cursor, user, line)
            for value in values:
                value["amount"] *= 2
            return values

        cr.savepoint("test_reversal_failure")
        try:
            with mock.patch.object(line_obj, "create_analytic_lines_data", side_effect=altered):
                with self.assertRaises(osv.except_osv):
                    self.moves.reverse_manual_entry(
                        cr, uid, self.move_id, self.period_id, self.date)
        finally:
            cr.rollback(savepoint="test_reversal_failure")
        self.assertFalse(self.moves.search(cr, uid, [("reversal_source_id", "=", self.move_id)]))
        original = self.moves.browse(cr, uid, self.move_id)
        self.assertEqual(original.state, "posted")
        self.assertEqual(self.moves._analytic_totals(original), original_totals)
