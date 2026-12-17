"""
tests/test_stock_sector_mapper.py
====================================
Tests for the stock/sector auto-assignment feature.

Run with:
    cd backend
    python -m unittest tests/test_stock_sector_mapper.py

Design:
  - All DB interactions are mocked so no live DB is required.
  - The mapper is never allowed to raise — every case must return (None, None)
    or a valid (int, int) tuple.
  - Master data is NEVER inserted or modified by the mapper — tests assert this.
"""

import unittest
from unittest.mock import MagicMock, patch

from app.services.stock_sector_mapper import StockSectorMapper, stock_sector_mapper


# ---------------------------------------------------------------------------
# Helpers — build a fake DB session that returns controlled query results
# ---------------------------------------------------------------------------

def _make_session(stock_row=None, stocks_rows=None, sector_row=None, update_rowcount=1):
    """
    Return a MagicMock that behaves like a SQLAlchemy session.

    stock_row   : fetchone() result for the stocks SELECT (or None)
    stocks_rows : fetchall() result for SELECT * FROM stocks (or None)
    sector_row  : fetchone() result for the sectors SELECT (or None)
    """
    session = MagicMock()
    session.__enter__ = MagicMock(return_value=session)
    session.__exit__ = MagicMock(return_value=False)

    def _execute_side_effect(query_text, params=None):
        result = MagicMock()
        q = str(query_text).lower()
        if "from stocks" in q:
            result.fetchone.return_value = stock_row
            result.fetchall.return_value = stocks_rows or ([stock_row] if stock_row else [])
        elif "from sectors" in q:
            result.fetchone.return_value = sector_row
            result.fetchall.return_value = [sector_row] if sector_row else []
        elif "update news" in q:
            result.rowcount = update_rowcount
        else:
            result.fetchone.return_value = None
            result.fetchall.return_value = []
        return result

    session.execute.side_effect = _execute_side_effect
    return session


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------

class TestStockSectorMapper(unittest.TestCase):

    def _get_mapper(self):
        return StockSectorMapper()

    # ── Case 1: Single stock match by symbol ────────────────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_single_stock_by_symbol(self, mock_get_session):
        """TCS symbol → stock_id resolved, IT sector label → sector_id resolved."""
        stock_row = (101, "IT", "TCS", "Tata Consultancy Services Limited")  # (id, Sector, Symbol, name)
        sector_row = (5,)  # (id,)
        session = _make_session(stock_row=stock_row, sector_row=sector_row)
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="TCS",
            company_name="Tata Consultancy Services Limited",
            news_slug="tcs-q4-results-2025",
        )

        self.assertEqual(stock_id, 101)
        self.assertEqual(sector_id, 5)

        # Verify UPDATE was called (master tables never INSERT/modified)
        update_calls = [
            c for c in session.execute.call_args_list
            if "update news" in str(c.args[0]).lower()
        ]
        self.assertEqual(len(update_calls), 1, "Exactly one UPDATE news should be issued")

    # ── Case 2: Exact company name fallback ─────────────────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_company_name_exact_fallback(self, mock_get_session):
        """
        Symbol lookup misses (no row); exact company name fallback hits.
        Ensures the secondary lookup path works correctly.
        """
        stock_by_symbol = None
        stock_by_name = (202, "Banking", "HDFCBANK", "HDFC Bank Limited")
        sector_row = (3,)

        session = MagicMock()
        session.__enter__ = MagicMock(return_value=session)
        session.__exit__ = MagicMock(return_value=False)

        call_count = {"n": 0}

        def _execute(query_text, params=None):
            result = MagicMock()
            q = str(query_text).lower()
            if "from stocks" in q:
                call_count["n"] += 1
                result.fetchone.return_value = (
                    stock_by_symbol if call_count["n"] == 1 else stock_by_name
                )
                result.fetchall.return_value = [stock_by_name]
            elif "from sectors" in q:
                result.fetchone.return_value = sector_row
            else:
                result.fetchone.return_value = None
            return result

        session.execute.side_effect = _execute
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="HDFCBNK",  # wrong symbol — forces fallback
            company_name="HDFC Bank Limited",
            news_slug="hdfc-bank-profit-2025",
        )

        self.assertEqual(stock_id, 202)
        self.assertEqual(sector_id, 3)

    # ── Case 3: Fuzzy / Cleaned company name matching ───────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_fuzzy_company_name_matching(self, mock_get_session):
        """
        Input: "Aarti Industries Ltd." vs DB: "Aarti Industries Limited".
        Fuzzy normalization matches without exact string match.
        """
        db_stocks = [
            (301, "Chemicals", "AARTIIND", "Aarti Industries Limited"),
            (302, "IT", "INFY", "Infosys Limited"),
        ]

        session = MagicMock()
        session.__enter__ = MagicMock(return_value=session)
        session.__exit__ = MagicMock(return_value=False)

        def _execute(query_text, params=None):
            result = MagicMock()
            q = str(query_text).lower()
            if "from stocks" in q:
                result.fetchone.return_value = None
                result.fetchall.return_value = db_stocks
            elif "from sectors" in q:
                result.fetchone.return_value = (7,)
            else:
                result.fetchone.return_value = None
            return result

        session.execute.side_effect = _execute
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="",
            company_name="Aarti Industries Ltd.",
            news_slug="aarti-expansion-news",
        )

        self.assertEqual(stock_id, 301)
        self.assertEqual(sector_id, 7)

    # ── Case 4: Missing metadata fallback via text scanning ─────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_missing_metadata_text_scan_fallback(self, mock_get_session):
        """
        Symbol and company_name are empty (e.g. HTML fallback scrape).
        Stock is identified from extracted text.
        """
        db_stocks = [
            (401, "Automobiles", "TATAMOTORS", "Tata Motors Limited"),
            (402, "IT", "WIPRO", "Wipro Limited"),
        ]

        session = MagicMock()
        session.__enter__ = MagicMock(return_value=session)
        session.__exit__ = MagicMock(return_value=False)

        def _execute(query_text, params=None):
            result = MagicMock()
            q = str(query_text).lower()
            if "from stocks" in q:
                result.fetchone.return_value = None
                result.fetchall.return_value = db_stocks
            elif "from sectors" in q:
                result.fetchone.return_value = (9,)
            else:
                result.fetchone.return_value = None
            return result

        session.execute.side_effect = _execute
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="",
            company_name="",
            news_slug="auto-sales-update-2025",
            text_content="TATAMOTORS reported strong commercial vehicle sales for the month.",
        )

        self.assertEqual(stock_id, 401)
        self.assertEqual(sector_id, 9)

    # ── Case 5: Sector synonym & abbreviation matching ──────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_sector_synonym_it_to_information_technology(self, mock_get_session):
        """
        Stock has Sector='IT', sectors table has name='Information Technology'.
        Synonym resolution maps them accurately.
        """
        stock_row = (501, "IT", "TECHM", "Tech Mahindra Limited")

        session = MagicMock()
        session.__enter__ = MagicMock(return_value=session)
        session.__exit__ = MagicMock(return_value=False)

        def _execute(query_text, params=None):
            result = MagicMock()
            q = str(query_text).lower()
            if "from stocks" in q:
                result.fetchone.return_value = stock_row
                result.fetchall.return_value = [stock_row]
            elif "from sectors" in q:
                if params and params.get("syn") == "information technology":
                    result.fetchone.return_value = (12,)
                elif params and params.get("sname") == "it":
                    result.fetchone.return_value = None  # Exact "it" misses
                else:
                    result.fetchone.return_value = (12,)
            else:
                result.fetchone.return_value = None
            return result

        session.execute.side_effect = _execute
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="TECHM",
            company_name="Tech Mahindra Limited",
            news_slug="techm-deal-win",
        )

        self.assertEqual(stock_id, 501)
        self.assertEqual(sector_id, 12)

    # ── Case 6: Sector-only — stock found but sector label not in master ─

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_sector_label_not_in_master(self, mock_get_session):
        """
        Stock match succeeds; stocks.Sector label has no match in sectors table.
        sector_id must be None — we never force an incorrect assignment.
        """
        stock_row = (55, "SpecialFinance", "XBANK", "X Bank Limited")
        sector_row = None

        session = _make_session(stock_row=stock_row, sector_row=sector_row)
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="XBANK",
            company_name="X Bank Limited",
            news_slug="xbank-results",
        )

        self.assertEqual(stock_id, 55)
        self.assertIsNone(sector_id)

    # ── Case 7: Unknown company — nothing in master data ────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_unknown_company_no_assignment(self, mock_get_session):
        """
        No stock match for an unknown company. Returns (None, None).
        No UPDATE should be issued (nothing to assign).
        """
        session = _make_session(stock_row=None, sector_row=None)
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="XYZUNKNOWN",
            company_name="XYZ Technologies Pvt Ltd",
            news_slug="xyz-tech-expansion",
        )

        self.assertIsNone(stock_id)
        self.assertIsNone(sector_id)

        update_calls = [
            c for c in session.execute.call_args_list
            if "update news" in str(c.args[0]).lower()
        ]
        self.assertEqual(len(update_calls), 0, "No UPDATE should run when no match found")

    # ── Case 8: Generic market news — empty inputs ───────────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_empty_inputs_returns_none(self, mock_get_session):
        """Empty symbol, company_name, and text → returns (None, None) without DB call."""
        session = _make_session()
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        stock_id, sector_id = mapper.assign(
            symbol="",
            company_name="",
            news_slug="market-roundup-2025",
            text_content="",
        )

        self.assertIsNone(stock_id)
        self.assertIsNone(sector_id)
        mock_get_session.assert_not_called()

    # ── Case 9: Existing article — mapper is idempotent ─────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_idempotent_on_duplicate_call(self, mock_get_session):
        """Calling assign() twice with the same slug must not create duplicates."""
        stock_row = (10, "Banking", "SBIN", "State Bank of India")
        sector_row = (2,)
        session = _make_session(stock_row=stock_row, sector_row=sector_row)
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        r1 = mapper.assign("SBIN", "State Bank of India", "sbi-news-2025")
        r2 = mapper.assign("SBIN", "State Bank of India", "sbi-news-2025")

        self.assertEqual(r1, r2)
        self.assertEqual(r1, (10, 2))

        update_calls = [
            c for c in session.execute.call_args_list
            if "update news" in str(c.args[0]).lower()
        ]
        self.assertEqual(len(update_calls), 2, "Each call issues exactly one UPDATE")

    # ── Case 10: DB failure — news must survive ──────────────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_db_failure_returns_none_never_raises(self, mock_get_session):
        """
        Any DB exception must be caught; mapper must return (None, None)
        without re-raising, so existing news workflow is unaffected.
        """
        mock_get_session.side_effect = Exception("Simulated DB connection failure")

        mapper = self._get_mapper()
        try:
            result = mapper.assign("TCS", "Tata Consultancy Services", "tcs-slug")
        except Exception as exc:
            self.fail(f"mapper.assign() raised unexpectedly: {exc}")

        self.assertEqual(result, (None, None))

    # ── Case 11: Feature flag disabled ──────────────────────────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    def test_feature_flag_disabled(self, mock_get_session):
        """When stock_sector_auto_assign=false, no DB calls are made."""
        mock_ss = MagicMock()
        mock_ss.get_bool.return_value = False

        with patch("app.services.stock_sector_mapper.settings_service", mock_ss):
            mapper = self._get_mapper()
            stock_id, sector_id = mapper.assign("TCS", "Tata Consultancy Services", "tcs-slug")

        self.assertIsNone(stock_id)
        self.assertIsNone(sector_id)
        mock_get_session.assert_not_called()

    # ── Case 12: Master data is never inserted or modified ──────────────

    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_master_data_never_modified(self, mock_get_session):
        """
        The mapper must NEVER call INSERT, DELETE, or UPDATE on stocks/sectors.
        Only SELECT (read) and UPDATE news are permitted.
        """
        stock_row = (300, "Pharma", "SUNPHARMA", "Sun Pharmaceutical Industries")
        sector_row = (8,)
        session = _make_session(stock_row=stock_row, sector_row=sector_row)
        mock_get_session.return_value = session

        mapper = self._get_mapper()
        mapper.assign("SUNPHARMA", "Sun Pharmaceutical Industries", "sunpharma-update")

        for c in session.execute.call_args_list:
            sql_str = str(c.args[0]).lower()
            self.assertNotIn("insert into stocks", sql_str)
            self.assertNotIn("insert into sectors", sql_str)
            self.assertNotIn("update stocks", sql_str)
            self.assertNotIn("update sectors", sql_str)
            self.assertNotIn("delete from stocks", sql_str)
            self.assertNotIn("delete from sectors", sql_str)


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    unittest.main(verbosity=2)
