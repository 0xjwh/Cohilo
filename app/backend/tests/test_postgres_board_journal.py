"""PostgreSQL integration checks. WORKSPACE_TEST_DSN must identify a disposable blank test database."""

import hashlib
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from research_workspace.features.dashboard.domain.store import Store as SQLiteBoard
from research_workspace.features.trading.domain.model import ConflictError, fingerprint
from research_workspace.features.trading.domain.store import Store as FileJournal


from research_workspace.paths import ROOT
DSN = os.environ.get("WORKSPACE_TEST_DSN")


@unittest.skipUnless(DSN, "requires a disposable PostgreSQL WORKSPACE_TEST_DSN")
class PostgresJournalBoardTests(unittest.TestCase):
    def setUp(self):
        # Refuse to touch pre-existing schemas. Only successful test-created schemas are cleaned up.
        import psycopg
        self.connect = lambda: psycopg.connect(DSN)
        with self.connect() as db:
            for file in ("010_dashboard.sql", "020_trading.sql"):
                db.execute((ROOT / "app/backend/migrations" / file).read_text())
        self.addCleanup(self.remove_test_schemas)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def remove_test_schemas(self):
        with self.connect() as db:
            db.execute("DROP SCHEMA dashboard CASCADE")
            db.execute("DROP SCHEMA trading CASCADE")

    def test_board_import_preserves_history_evidence_notices_and_sequence(self):
        from research_workspace.features.dashboard.repository import DashboardStore, import_legacy
        board = SQLiteBoard(self.root / "board.sqlite")
        monitor = board.create("earnings", "Issuer", {"company": "Issuer", "period": "Q1"}, [])
        key = monitor["id"]
        raw = b"publisher original"
        digest = hashlib.sha256(raw).hexdigest()
        token, _ = board.claim(key)
        board.finish(key, token, [], {"event_at": "2020-01-01"}, "ok", [], [], {digest: raw})
        board.check_calendar()
        board.read_notice(board.board()["notifications"][0]["id"])
        counts = import_legacy(DSN, board.path)
        saved = DashboardStore(DSN)
        self.assertEqual(saved.board(), board.board())
        self.assertEqual(saved.history(key), board.history(key))
        self.assertEqual(saved.snapshot(digest), raw)
        new = saved.create("metric", "Second", {}, [])
        self.assertEqual([r["id"] for r in saved.board()["monitors"]], [key, new["id"]])
        self.assertEqual(import_legacy(DSN, board.path), counts)
        board.move(key, 9, 12)
        with self.assertRaisesRegex(ValueError, "identical"):
            import_legacy(DSN, board.path)
        self.assertEqual(len(saved.board()["monitors"]), 2)

    def test_board_refresh_lease_revision_and_incomplete_write_rollback(self):
        from research_workspace.features.dashboard.repository import DashboardStore
        saved = DashboardStore(DSN)
        key = saved.create("metric", "Series", {}, [])["id"]
        with ThreadPoolExecutor(2) as pool:
            claims = list(pool.map(lambda _: DashboardStore(DSN).claim(key)[0], range(2)))
        owners = [t for t in claims if t]
        self.assertEqual(len(owners), 1)
        saved.move(key, 5, 7)
        with self.assertRaises(ValueError):
            saved.finish(key, "stale token", [], None, "error", [], [], {})
        self.assertEqual(saved.history(key), [])
        saved.finish(key, owners[0], [], None, "error", ["Missing observation"], [], {})
        self.assertEqual(saved.get(key)["position"], {"x": 5, "y": 7})
        self.assertEqual(saved.history(key)[0]["issues"], ["Missing observation"])

    def test_journal_revisions_stale_concurrent_edits_and_preview(self):
        from research_workspace.features.trading.repository import TradingStore
        journal = TradingStore(DSN)
        draft = {"status": "planned", "direction": "long", "symbol": "BTC/USD"}
        journal.preview(draft)
        self.assertEqual(journal.state()["trades"], [])
        trade = journal.save_trade(draft)
        def edit(comment):
            try:
                return journal.save_trade({**trade, "thesis": comment}, trade["revision"])["revision"]
            except ConflictError:
                return "conflict"
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(edit, ["First", "Second"]))
        self.assertCountEqual(outcomes, [2, "conflict"])
        current, _ = TradingStore(DSN).get(trade["id"])
        self.assertEqual(current["revision"], 2)
        self.assertEqual(current["thesis"], "First" if outcomes[0] == 2 else "Second")
        _, rules = journal.get(trade["id"])
        review = {"fingerprint": fingerprint(current, rules), "content": "Fixture", "evidence": {"private": "fixture"}}
        summary = journal.save_analysis(trade["id"], review=review)
        self.assertNotIn("evidence", summary["agent_reviews"][0])
        self.assertEqual(journal.get(trade["id"])[0]["agent_reviews"][0], review)
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM trading.journal_versions").fetchone()[0], 3)

    def test_journal_import_chart_evidence_history_and_daily_reuse(self):
        from research_workspace.features.trading.repository import TradingStore, import_legacy
        directory = self.root / "trading"
        local = FileJournal(directory)
        trade = local.save_trade({"status": "closed", "direction": "long", "symbol": "BTC/USD",
                                  "entry_price": 100, "exit_price": 103,
                                  "entry_time": "2026-01-01T09:00", "exit_time": "2026-01-01T17:00"})
        local.save_trade({**trade, "thesis": "Source notes"}, trade["revision"])
        (directory / "workbook-source.json").write_text('{"source":{"test_fixture":true}}')
        candles = b"[[1767225600, 98, 108, 100, 103, 2]]"
        with patch("research_workspace.features.trading.domain.market._fetch", return_value=candles) as fetch:
            result = local.get_chart(trade, 0, 0, refresh=True)
            fetch.assert_called_once()
        self.assertEqual(result["status"], "ready")
        counts = import_legacy(DSN, directory)
        journal = TradingStore(DSN)
        self.assertEqual(journal.state(), local.state())
        self.assertEqual(counts["revisions"], 2)
        with patch("research_workspace.features.trading.domain.market._fetch") as fetch:
            self.assertEqual(journal.get_chart(trade, 0, 0, refresh=True), result)
            fetch.assert_not_called()
        journal.save_rules({"starting_balance": 20000}, 1)
        self.assertEqual(import_legacy(DSN, directory), counts)
        self.assertEqual(journal.state()["rules"]["starting_balance"], 20000)
        with self.connect() as db:
            files = db.execute("SELECT path, content FROM trading.import_files").fetchall()
        for name, raw in files:
            self.assertEqual(raw, (directory / name).read_bytes())

    def test_invalid_import_rolls_back_and_failed_chart_request_is_reused(self):
        from research_workspace.features.trading.repository import TradingStore, import_legacy
        directory = self.root / "files"
        (directory / "market-cache").mkdir(parents=True)
        malformed = directory / "market-cache" / ("0" * 64 + ".raw.json")
        malformed.write_bytes(b"digest mismatch")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            import_legacy(DSN, directory)
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM trading.import_files").fetchone()[0], 0)
        journal = TradingStore(DSN)
        trade = {"symbol": "BTC/USD", "entry_time": "2026-01-01", "exit_time": "2026-01-01"}
        with patch("research_workspace.features.trading.domain.market._fetch", side_effect=OSError("fixture offline")) as fetch:
            self.assertIsNone(journal.get_chart(trade, 0, 0)["source"])
            with ThreadPoolExecutor(2) as pool:
                failures = list(pool.map(lambda _: journal.get_chart(trade, 0, 0, refresh=True), range(2)))
            fetch.assert_called_once()
        self.assertEqual(failures[0], failures[1])
        self.assertIn("fixture offline", failures[0]["issues"][0])


if __name__ == "__main__":
    unittest.main()
