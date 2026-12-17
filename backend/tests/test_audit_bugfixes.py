"""
backend/tests/test_audit_bugfixes.py
======================================
Regression tests for all 28 audit findings and bug fixes.
"""

import json
import os
import re
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.ai.article_generator import ArticleGenerator, ArticleResult
from app.database import ScrapedPDF, RetryQueue, ScraperSettings, engine as db_engine
from app.downloader.pdf_downloader import PDFDownloader
from app.extractor.pdf_extractor import PDFExtractor, clean_extracted_text
from app.scheduler import task_scheduler
from app.services.duplicate_engine import DuplicateEngine
from app.services.news_service import NewsService
from app.services.retry_engine import RetryEngine
from app.services.settings_service import SettingsService
from app.services.stock_sector_mapper import StockSectorMapper


class TestAuditBugFixes(unittest.TestCase):

    # -----------------------------------------------------------------------
    # 1. PDF extractor logger initialized before import exception handler
    # -----------------------------------------------------------------------
    def test_01_pdf_extractor_logger_init(self):
        """Verify logger is initialized before import block in pdf_extractor.py source."""
        extractor_path = Path(__file__).parent.parent / "app" / "extractor" / "pdf_extractor.py"
        source = extractor_path.read_text()
        logger_pos = source.find("logger = get_logger(__name__)")
        settings_import_pos = source.find("from app.services.settings_service import settings_service")
        self.assertGreater(logger_pos, -1)
        self.assertGreater(settings_import_pos, -1)
        self.assertLess(logger_pos, settings_import_pos, "logger must be initialized before settings_service import")

    # -----------------------------------------------------------------------
    # 2. Scheduler logger initialized before import exception handler
    # -----------------------------------------------------------------------
    def test_02_scheduler_logger_init(self):
        """Verify logger is initialized before import block in task_scheduler.py source."""
        scheduler_path = Path(__file__).parent.parent / "app" / "scheduler" / "task_scheduler.py"
        source = scheduler_path.read_text()
        logger_pos = source.find("logger = get_logger(__name__)")
        settings_import_pos = source.find("from app.services.settings_service import settings_service")
        self.assertGreater(logger_pos, -1)
        self.assertGreater(settings_import_pos, -1)
        self.assertLess(logger_pos, settings_import_pos, "logger must be initialized before settings_service import")

    # -----------------------------------------------------------------------
    # 3. Download retry dispatch in scheduler
    # -----------------------------------------------------------------------
    @patch("app.scheduler.task_scheduler._retry_engine.get_due_retries")
    @patch("app.scheduler.task_scheduler._get_pdf")
    @patch("app.scheduler.task_scheduler._save_pdf")
    @patch("app.scheduler.task_scheduler.worker_service")
    @patch("app.scheduler.task_scheduler._downloader")
    @patch("app.scheduler.task_scheduler._extractor")
    @patch("app.scheduler.task_scheduler._news_service")
    @patch("app.scheduler.task_scheduler._scraper")
    def test_03_download_retry_dispatch(self, mock_scraper, mock_news, mock_ext, mock_dl, mock_ws, mock_save, mock_get_pdf, mock_get_due):
        """Verify due download retries are reset to 'pending'."""
        from app.scheduler.task_scheduler import run_pipeline
        mock_ws.get_state.return_value = {"status": "idle"}
        mock_scraper.run.return_value = 0
        mock_dl.process_pending.return_value = 0
        mock_ext.process_downloaded.return_value = 0
        mock_news.process_extracted.return_value = 0

        fake_rq = MagicMock(pdf_id=42, attempt_number=2)
        fake_pdf = ScrapedPDF(id=42, status="failed", download_attempts=1)
        mock_get_due.side_effect = lambda stage, limit: [fake_rq] if stage == "download" else []
        mock_get_pdf.return_value = fake_pdf

        run_pipeline(force=True)

        self.assertEqual(fake_pdf.status, "pending")
        mock_save.assert_any_call(fake_pdf)

    # -----------------------------------------------------------------------
    # 4. Extract retry dispatch in scheduler
    # -----------------------------------------------------------------------
    @patch("app.scheduler.task_scheduler._retry_engine.get_due_retries")
    @patch("app.scheduler.task_scheduler._get_pdf")
    @patch("app.scheduler.task_scheduler._save_pdf")
    @patch("app.scheduler.task_scheduler.worker_service")
    @patch("app.scheduler.task_scheduler._downloader")
    @patch("app.scheduler.task_scheduler._extractor")
    @patch("app.scheduler.task_scheduler._news_service")
    @patch("app.scheduler.task_scheduler._scraper")
    def test_04_extract_retry_dispatch(self, mock_scraper, mock_news, mock_ext, mock_dl, mock_ws, mock_save, mock_get_pdf, mock_get_due):
        """Verify due extract retries are reset to 'downloaded'."""
        from app.scheduler.task_scheduler import run_pipeline
        mock_ws.get_state.return_value = {"status": "idle"}
        mock_scraper.run.return_value = 0
        mock_dl.process_pending.return_value = 0
        mock_ext.process_downloaded.return_value = 0
        mock_news.process_extracted.return_value = 0

        fake_rq = MagicMock(pdf_id=43, attempt_number=2)
        fake_pdf = ScrapedPDF(id=43, status="failed", extract_attempts=1)
        mock_get_due.side_effect = lambda stage, limit: [fake_rq] if stage == "extract" else []
        mock_get_pdf.return_value = fake_pdf

        run_pipeline(force=True)

        self.assertEqual(fake_pdf.status, "downloaded")
        mock_save.assert_any_call(fake_pdf)

    # -----------------------------------------------------------------------
    # 5. AI generation retry dispatch in scheduler
    # -----------------------------------------------------------------------
    @patch("app.scheduler.task_scheduler._retry_engine.get_due_retries")
    @patch("app.scheduler.task_scheduler._get_pdf")
    @patch("app.scheduler.task_scheduler._save_pdf")
    @patch("app.scheduler.task_scheduler.worker_service")
    @patch("app.scheduler.task_scheduler._downloader")
    @patch("app.scheduler.task_scheduler._extractor")
    @patch("app.scheduler.task_scheduler._news_service")
    @patch("app.scheduler.task_scheduler._scraper")
    def test_05_ai_generation_retry_dispatch(self, mock_scraper, mock_news, mock_ext, mock_dl, mock_ws, mock_save, mock_get_pdf, mock_get_due):
        """Verify due ai_generate retries are reset to 'extracted'."""
        from app.scheduler.task_scheduler import run_pipeline
        mock_ws.get_state.return_value = {"status": "idle"}
        mock_scraper.run.return_value = 0
        mock_dl.process_pending.return_value = 0
        mock_ext.process_downloaded.return_value = 0
        mock_news.process_extracted.return_value = 0

        fake_rq = MagicMock(pdf_id=44, attempt_number=2)
        fake_pdf = ScrapedPDF(id=44, status="failed", ai_attempts=1)
        mock_get_due.side_effect = lambda stage, limit: [fake_rq] if stage == "ai_generate" else []
        mock_get_pdf.return_value = fake_pdf

        run_pipeline(force=True)

        self.assertEqual(fake_pdf.status, "extracted")
        mock_save.assert_any_call(fake_pdf)

    # -----------------------------------------------------------------------
    # 6. Retry exhaustion
    # -----------------------------------------------------------------------
    @patch("app.services.retry_engine.get_db_session")
    def test_06_retry_exhaustion(self, mock_session_ctx):
        """Verify schedule_retry returns False and marks exhausted when current_attempt >= max."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        fake_pdf = ScrapedPDF(id=99, status="pending")
        session.get.return_value = fake_pdf
        session.query.return_value.filter_by.return_value.first.return_value = None

        engine = RetryEngine()
        # Stage 'download' max is 5
        res = engine.schedule_retry(pdf_id=99, stage="download", error_message="timeout", current_attempt=5)
        self.assertFalse(res, "Must return False when retry attempts are exhausted")
        self.assertEqual(fake_pdf.status, "failed")

    # -----------------------------------------------------------------------
    # 7. Duplicate generated PDF detection
    # -----------------------------------------------------------------------
    @patch("app.services.duplicate_engine.get_db_session")
    def test_07_duplicate_generated_pdf_detection(self, mock_session_ctx):
        """Verify is_content_duplicate detects PDFs in 'downloaded', 'extracted', and 'generated' states."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        fake_existing = ScrapedPDF(id=101, content_hash="hash123", status="generated")
        session.query.return_value.filter.return_value.first.return_value = fake_existing

        dup_engine = DuplicateEngine()
        dup_id = dup_engine.is_content_duplicate("hash123")
        self.assertEqual(dup_id, 101)

    # -----------------------------------------------------------------------
    # 8. Article title >100 characters rejected
    # -----------------------------------------------------------------------
    def test_08_article_title_too_long(self):
        """Verify title > 100 chars fails validation."""
        gen = ArticleGenerator()
        long_title = "A" * 105
        res = ArticleResult(
            article_title=long_title,
            article_summary=" ".join(["word"] * 55),
            article_body=" ".join(["word"] * 260),
            success=True,
        )
        err = gen._validate_article(res, company_name="", symbol="")
        self.assertIsNotNone(err)
        self.assertIn("exceeds 100 characters", err)

    # -----------------------------------------------------------------------
    # 9. Summary <50 words rejected
    # -----------------------------------------------------------------------
    def test_09_article_summary_too_short(self):
        """Verify summary < 50 words fails validation."""
        gen = ArticleGenerator()
        res = ArticleResult(
            article_title="Valid Short Title",
            article_summary=" ".join(["word"] * 45),
            article_body=" ".join(["word"] * 260),
            success=True,
        )
        err = gen._validate_article(res, company_name="", symbol="")
        self.assertIsNotNone(err)
        self.assertIn("too short", err)

    # -----------------------------------------------------------------------
    # 10. Summary >60 words rejected
    # -----------------------------------------------------------------------
    def test_10_article_summary_too_long(self):
        """Verify summary > 60 words fails validation."""
        gen = ArticleGenerator()
        res = ArticleResult(
            article_title="Valid Short Title",
            article_summary=" ".join(["word"] * 65),
            article_body=" ".join(["word"] * 260),
            success=True,
        )
        err = gen._validate_article(res, company_name="", symbol="")
        self.assertIsNotNone(err)
        self.assertIn("too long", err)

    # -----------------------------------------------------------------------
    # 11. Body <250 words rejected
    # -----------------------------------------------------------------------
    def test_11_article_body_too_short(self):
        """Verify body < 250 words fails validation."""
        gen = ArticleGenerator()
        res = ArticleResult(
            article_title="Valid Short Title",
            article_summary=" ".join(["word"] * 55),
            article_body=" ".join(["word"] * 200),
            success=True,
        )
        err = gen._validate_article(res, company_name="", symbol="")
        self.assertIsNotNone(err)
        self.assertIn("body too short", err.lower())

    # -----------------------------------------------------------------------
    # 12. Missing company/source consistency rejected
    # -----------------------------------------------------------------------
    def test_12_source_consistency_missing(self):
        """Verify article missing company name and symbol fails validation."""
        gen = ArticleGenerator()
        res = ArticleResult(
            article_title="Quarterly Profits Surge for Tech Giant",
            article_summary=" ".join(["word"] * 55),
            article_body=" ".join(["word"] * 260),
            success=True,
        )
        err = gen._validate_article(res, company_name="Tata Motors Limited", symbol="TATAMOTORS")
        self.assertIsNotNone(err)
        self.assertIn("Source consistency failed", err)

    # -----------------------------------------------------------------------
    # 13. Valid article passes validation
    # -----------------------------------------------------------------------
    def test_13_valid_article_passes(self):
        """Verify conforming article passes validation without error."""
        gen = ArticleGenerator()
        res = ArticleResult(
            article_title="Tata Motors Q4 Net Profit Rises 45% YoY",
            article_summary="Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["word"] * 40),
            article_body="Tata Motors announced its financial results today. " + " ".join(["word"] * 255),
            success=True,
        )
        err = gen._validate_article(res, company_name="Tata Motors Limited", symbol="TATAMOTORS")
        self.assertIsNone(err, f"Valid article should not have validation error: {err}")

    # -----------------------------------------------------------------------
    # 14. AI attempt counter correctness
    # -----------------------------------------------------------------------
    @patch("app.services.news_service.get_db_session")
    def test_14_ai_attempt_counter(self, mock_session_ctx):
        """Verify _increment_ai_attempts updates record.ai_attempts properly."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        fake_pdf = ScrapedPDF(id=50, ai_attempts=1)
        session.get.return_value = fake_pdf

        news_svc = NewsService()
        news_svc._increment_ai_attempts(50)
        self.assertEqual(fake_pdf.ai_attempts, 2)

    # -----------------------------------------------------------------------
    # 15. Extraction attempt counter correctness
    # -----------------------------------------------------------------------
    @patch("app.extractor.pdf_extractor.get_db_session")
    def test_15_extraction_attempt_counter(self, mock_session_ctx):
        """Verify successful extraction does not increment extract_attempts, while failure does."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        fake_pdf = ScrapedPDF(id=60, extract_attempts=0, status="downloaded")
        session.get.return_value = fake_pdf

        # Success update: status="extracted"
        PDFExtractor._update(60, status="extracted", extracted_text="Some valid content")
        self.assertEqual(fake_pdf.extract_attempts, 0, "Successful extraction must not increment extract_attempts")

        # Failure update: status="failed"
        PDFExtractor._update(60, status="failed", error="OCR failure")
        self.assertEqual(fake_pdf.extract_attempts, 1, "Failed extraction must increment extract_attempts")

    # -----------------------------------------------------------------------
    # 16. Single stock text match
    # -----------------------------------------------------------------------
    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_16_single_stock_text_match(self, mock_session_ctx):
        """Verify single stock in text is uniquely matched."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        # stocks table has TCS and INFY
        stocks_rows = [
            (1, "IT", "TCS", "Tata Consultancy Services"),
            (2, "IT", "INFY", "Infosys Limited"),
        ]
        def _exec_side_effect(q, params=None):
            m = MagicMock()
            q_str = str(q).lower()
            if "from stocks" in q_str:
                m.fetchall.return_value = stocks_rows
                m.fetchone.return_value = None
            elif "from sectors" in q_str:
                m.fetchone.return_value = (10,)
            else:
                m.fetchone.return_value = None
            return m
        session.execute.side_effect = _exec_side_effect

        mapper = StockSectorMapper()
        stock_id, sector_id = mapper.assign(
            symbol="",
            company_name="",
            news_slug="test-slug-16",
            text_content="Quarterly announcements from TCS indicate revenue growth.",
        )
        self.assertEqual(stock_id, 1)

    # -----------------------------------------------------------------------
    # 17. Multiple stock text matches (Ambiguous -> NULL)
    # -----------------------------------------------------------------------
    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_17_multiple_stock_text_matches(self, mock_session_ctx):
        """Verify multiple stocks mentioned in text returns NULL stock_id to avoid false assignment."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        stocks_rows = [
            (1, "IT", "TCS", "Tata Consultancy Services"),
            (2, "IT", "INFY", "Infosys Limited"),
            (3, "IT", "WIPRO", "Wipro Limited"),
        ]
        def _exec_side_effect(q, params=None):
            m = MagicMock()
            q_str = str(q).lower()
            if "from stocks" in q_str:
                m.fetchall.return_value = stocks_rows
                m.fetchone.return_value = None
            else:
                m.fetchone.return_value = None
            return m
        session.execute.side_effect = _exec_side_effect

        mapper = StockSectorMapper()
        stock_id, sector_id = mapper.assign(
            symbol="",
            company_name="",
            news_slug="test-slug-17",
            text_content="TCS, INFY and WIPRO announced combined industry partnerships.",
        )
        self.assertIsNone(stock_id, "Ambiguous multiple stock mentions must return None for stock_id")

    # -----------------------------------------------------------------------
    # 18. No stock match
    # -----------------------------------------------------------------------
    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_18_no_stock_match(self, mock_session_ctx):
        """Verify no stock match returns (None, None)."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        def _exec_side_effect(q, params=None):
            m = MagicMock()
            m.fetchall.return_value = []
            m.fetchone.return_value = None
            return m
        session.execute.side_effect = _exec_side_effect

        mapper = StockSectorMapper()
        stock_id, sector_id = mapper.assign(
            symbol="",
            company_name="",
            news_slug="test-slug-18",
            text_content="General market commentary without any listed company names.",
        )
        self.assertIsNone(stock_id)
        self.assertIsNone(sector_id)

    # -----------------------------------------------------------------------
    # 19. Sector synonym match
    # -----------------------------------------------------------------------
    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_19_sector_synonym_match(self, mock_session_ctx):
        """Verify sector synonym like 'Oil & Gas' or 'Financial Services' maps correctly."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        stock_row = (55, "Oil & Gas", "RELIANCE", "Reliance Industries")
        sector_row = (20,)

        def _exec_side_effect(q, params=None):
            m = MagicMock()
            q_str = str(q).lower()
            if "from stocks" in q_str:
                m.fetchone.return_value = stock_row
            elif "from sectors" in q_str:
                m.fetchone.return_value = sector_row
            return m
        session.execute.side_effect = _exec_side_effect

        mapper = StockSectorMapper()
        stock_id, sector_id = mapper.assign(
            symbol="RELIANCE",
            company_name="Reliance Industries",
            news_slug="reliance-expansion-2026",
        )
        self.assertEqual(stock_id, 55)
        self.assertEqual(sector_id, 20)

    # -----------------------------------------------------------------------
    # 20. Unknown sector remains NULL
    # -----------------------------------------------------------------------
    @patch("app.services.stock_sector_mapper.get_db_session")
    @patch("app.services.stock_sector_mapper.settings_service", None)
    def test_20_unknown_sector_remains_null(self, mock_session_ctx):
        """Verify completely unrecognized sector returns sector_id = None."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        stock_row = (77, "Quantum Computing & Space Excursions", "SPACEX", "Space Ventures")

        def _exec_side_effect(q, params=None):
            m = MagicMock()
            q_str = str(q).lower()
            if "from stocks" in q_str:
                m.fetchone.return_value = stock_row
            elif "from sectors" in q_str:
                m.fetchone.return_value = None
            return m
        session.execute.side_effect = _exec_side_effect

        mapper = StockSectorMapper()
        stock_id, sector_id = mapper.assign(
            symbol="SPACEX",
            company_name="Space Ventures",
            news_slug="space-launch-2026",
        )
        self.assertEqual(stock_id, 77)
        self.assertIsNone(sector_id, "Unknown sector must remain None")

    # -----------------------------------------------------------------------
    # 21. Migration failure logging without credential leakage
    # -----------------------------------------------------------------------
    def test_21_migration_failure_logging(self):
        """Verify migration exceptions are logged without leaking passwords/credentials."""
        from app.database import run_migrations
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = Exception("DB table lock timeout")

        with patch.object(db_engine, "connect") as mock_connect:
            mock_connect.return_value.__enter__.return_value = mock_conn
            with patch("app.database.logger") as mock_logger:
                run_migrations()
                self.assertTrue(mock_logger.warning.called, "Warnings should be logged on migration failure")
                for call_args in mock_logger.warning.call_args_list:
                    msg = str(call_args)
                    self.assertNotIn("Rahulecs@123", msg)
                    self.assertNotIn("password", msg.lower())

    # -----------------------------------------------------------------------
    # 22. Settings cache TTL
    # -----------------------------------------------------------------------
    @patch("app.services.settings_service.get_db_session")
    def test_22_settings_cache_ttl(self, mock_session_ctx):
        """Verify settings cache reloads from DB after TTL expiry."""
        session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = session

        row1 = ScraperSettings(key="test_key", value="val1")
        session.query.return_value.all.return_value = [row1]

        svc = SettingsService()
        svc.invalidate_cache()
        val = svc.get("test_key")
        self.assertEqual(val, "val1")

        # Update DB row mock to simulate external change
        row2 = ScraperSettings(key="test_key", value="val2")
        session.query.return_value.all.return_value = [row2]

        # Artificially age the cache past TTL
        from app.services import settings_service as ss_mod
        ss_mod._CACHE_LOADED_AT = time.time() - 35.0

        val2 = svc.get("test_key")
        self.assertEqual(val2, "val2", "Cache should refresh after TTL expiry")

    # -----------------------------------------------------------------------
    # 23. Partial PDF write
    # -----------------------------------------------------------------------
    def test_23_partial_pdf_write_atomicity(self):
        """Verify partial write error cleans up temp file and does not leave corrupt file."""
        downloader = PDFDownloader()
        with tempfile.TemporaryDirectory() as temp_dir:
            downloader._storage = Path(temp_dir)
            fake_content = b"%PDF-1.4 test bytes"

            with patch("pathlib.Path.replace", side_effect=IOError("Simulated write interruption")):
                with self.assertRaises(IOError):
                    downloader._save(pdf_id=999, content=fake_content)

            # Assert final destination file does not exist
            files = list(Path(temp_dir).glob("*.pdf"))
            self.assertEqual(len(files), 0, "No corrupted PDF should exist after failed atomic write")

    # -----------------------------------------------------------------------
    # 24. Disk-full error (ENOSPC)
    # -----------------------------------------------------------------------
    @patch("app.downloader.pdf_downloader.PDFDownloader._fetch_bytes")
    @patch("app.downloader.pdf_downloader.PDFDownloader._save")
    @patch("app.downloader.pdf_downloader.PDFDownloader._set_status")
    @patch("app.downloader.pdf_downloader._retry_engine.schedule_retry")
    @patch("app.downloader.pdf_downloader._duplicate_engine.is_content_duplicate", return_value=None)
    def test_24_disk_full_error_handling(self, mock_dup, mock_retry, mock_status, mock_save, mock_fetch):
        """Verify OSError: [Errno 28] No space left on device is handled cleanly without crashing."""
        downloader = PDFDownloader()
        mock_fetch.return_value = b"%PDF-1.4 sample content"
        mock_save.side_effect = OSError(28, "No space left on device")

        fake_pdf = ScrapedPDF(id=88, pdf_url="http://example.com/test.pdf", url_hash="hash88", download_attempts=0)
        success = downloader._download(fake_pdf)

        self.assertFalse(success, "Download should return False on disk error")
        mock_status.assert_called_with(88, "failed", error="Disk/IO error saving PDF: [Errno 28] No space left on device")
        mock_retry.assert_called_once()

    # -----------------------------------------------------------------------
    # 25. OCR truncation indication
    # -----------------------------------------------------------------------
    def test_25_ocr_truncation_indication(self):
        """Verify OCR adds clear truncation notice when document contains >5 pages."""
        mock_fitz = MagicMock()
        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 8 # 8 pages total
        fake_page = MagicMock()
        fake_pix = MagicMock()
        fake_pix.samples = b"\x00" * 300
        fake_pix.height = 10
        fake_pix.width = 10
        fake_page.get_pixmap.return_value = fake_pix
        mock_doc.__iter__.return_value = [fake_page] * 8
        mock_fitz.open.return_value = mock_doc

        extractor = PDFExtractor()
        with patch("app.extractor.pdf_extractor.fitz", mock_fitz):
            with patch("app.extractor.pdf_extractor.np") as mock_np:
                mock_np.frombuffer.return_value.reshape.return_value = MagicMock()
                with patch("app.extractor.pdf_extractor.cv2") as mock_cv2:
                    mock_cv2.cvtColor.return_value = MagicMock()
                    with patch.dict("sys.modules", {"pytesseract": MagicMock()}):
                        import pytesseract
                        pytesseract.image_to_data.return_value = {'conf': ['90', '95']}
                        pytesseract.image_to_string.return_value = "Page content text sample."
                        with patch.object(extractor, "_preprocess_image", return_value=MagicMock()):
                            ocr_text, conf = extractor._extract_ocr("dummy.pdf")
                            self.assertIn("OCR extraction truncated after 5 pages", ocr_text)
                            self.assertIn("Source document contains 8 pages", ocr_text)

    # -----------------------------------------------------------------------
    # 26. Text-cleaning regression
    # -----------------------------------------------------------------------
    def test_26_text_cleaning_regression(self):
        """Verify clean_extracted_text does NOT wipe subsequent paragraphs after boilerplate."""
        sample_doc = (
            "Quarterly Financial Results for FY2026.\n"
            "National Stock Exchange of India Limited, Exchange Plaza, Mumbai.\n"
            "The Company recorded revenue from operations of Rs 1,250 Crores, up 22% YoY.\n"
            "EBITDA margins expanded by 180 basis points.\n"
            "Thanking you, Yours faithfully, For ABC Limited."
        )
        cleaned = clean_extracted_text(sample_doc)
        self.assertIn("revenue from operations of Rs 1,250 Crores", cleaned)
        self.assertIn("EBITDA margins expanded", cleaned)

    # -----------------------------------------------------------------------
    # 27. Supervisor configuration
    # -----------------------------------------------------------------------
    def test_27_supervisor_configuration(self):
        """Verify supervisor config has stopwaitsecs >= 120."""
        conf_path = Path(__file__).parent.parent.parent / "deployment" / "supervisor" / "nse-automation.conf"
        conf_text = conf_path.read_text()
        match = re.search(r"stopwaitsecs\s*=\s*(\d+)", conf_text)
        self.assertIsNotNone(match, "stopwaitsecs setting must exist in supervisor config")
        stopwait = int(match.group(1))
        self.assertGreaterEqual(stopwait, 120, f"stopwaitsecs must be >= 120, found {stopwait}")

    # -----------------------------------------------------------------------
    # 28. Docker/Python version consistency
    # -----------------------------------------------------------------------
    def test_28_docker_python_version_consistency(self):
        """Verify Dockerfile and setup.sh use consistent Python 3.11."""
        dockerfile_path = Path(__file__).parent.parent.parent / "Dockerfile"
        setup_sh_path = Path(__file__).parent.parent.parent / "deployment" / "scripts" / "setup.sh"

        docker_text = dockerfile_path.read_text()
        setup_text = setup_sh_path.read_text()

        self.assertIn("python:3.11", docker_text, "Dockerfile must use Python 3.11")
        self.assertIn("python3.11", setup_text, "setup.sh must use Python 3.11")

    # -----------------------------------------------------------------------
    # 29. AI Title Repair (too long)
    # -----------------------------------------------------------------------
    @patch("app.ai.article_generator._get_client")
    def test_29_article_repair_title_too_long(self, mock_get_client):
        """Verify that a too long title is automatically repaired and validated."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        res_initial = MagicMock()
        res_initial.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates by Wide Margin Across Domestic and Global Markets",
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["word"] * 40),
            "article_body": "Tata Motors announced its financial results today. " + " ".join(["word"] * 255),
            "seo_title": "Tata Motors Q4 Results",
            "seo_description": "Tata Motors Q4 profit rises 45 percent",
            "seo_keywords": "tata, motors, q4",
            "suggested_category": "Financial Results"
        })))]
        res_initial.usage = MagicMock(total_tokens=500)

        res_repair = MagicMock()
        res_repair.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Net Profit Rises 45% YoY"
        })))]
        res_repair.usage = MagicMock(total_tokens=100)

        mock_client.chat.completions.create.side_effect = [res_initial, res_repair]

        gen = ArticleGenerator()
        source_text = "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates. " + " ".join(["content"] * 200)

        result = gen.generate(
            extracted_text=source_text,
            company_name="Tata Motors Limited",
            symbol="TATAMOTORS"
        )

        self.assertTrue(result.success)
        self.assertEqual(result.article_title, "Tata Motors Q4 Net Profit Rises 45% YoY")
        self.assertEqual(result.tokens_used, 600)
        self.assertFalse(result.transient_error)

    # -----------------------------------------------------------------------
    # 30. AI Summary Repair (too short)
    # -----------------------------------------------------------------------
    @patch("app.ai.article_generator._get_client")
    def test_30_article_repair_summary_too_short(self, mock_get_client):
        """Verify that a too short summary is automatically expanded/repaired."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        res_initial = MagicMock()
        res_initial.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Profit Up 45%",
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit.", # 12 words (too short)
            "article_body": "Tata Motors announced its financial results today. " + " ".join(["word"] * 255),
            "seo_title": "Tata Motors Q4 Results",
            "seo_description": "Tata Motors Q4 profit rises 45 percent",
            "seo_keywords": "tata, motors, q4",
            "suggested_category": "Financial Results"
        })))]
        res_initial.usage = MagicMock(total_tokens=500)

        res_repair = MagicMock()
        res_repair.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["expanded"] * 40)
        })))]
        res_repair.usage = MagicMock(total_tokens=150)

        mock_client.chat.completions.create.side_effect = [res_initial, res_repair]

        gen = ArticleGenerator()
        source_text = "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates. " + " ".join(["content"] * 200)

        result = gen.generate(
            extracted_text=source_text,
            company_name="Tata Motors Limited",
            symbol="TATAMOTORS"
        )

        self.assertTrue(result.success)
        summary_words = len(result.article_summary.split())
        self.assertTrue(50 <= summary_words <= 60, f"Summary word count {summary_words} not in [50, 60]")
        self.assertEqual(result.tokens_used, 650)
        self.assertFalse(result.transient_error)

    # -----------------------------------------------------------------------
    # 31. AI Summary Repair (too long)
    # -----------------------------------------------------------------------
    @patch("app.ai.article_generator._get_client")
    def test_31_article_repair_summary_too_long(self, mock_get_client):
        """Verify that a too long summary is automatically shortened/repaired."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        res_initial = MagicMock()
        res_initial.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Profit Up 45%",
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["excessive"] * 55), # 67 words (too long)
            "article_body": "Tata Motors announced its financial results today. " + " ".join(["word"] * 255),
            "seo_title": "Tata Motors Q4 Results",
            "seo_description": "Tata Motors Q4 profit rises 45 percent",
            "seo_keywords": "tata, motors, q4",
            "suggested_category": "Financial Results"
        })))]
        res_initial.usage = MagicMock(total_tokens=500)

        res_repair = MagicMock()
        res_repair.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["shortened"] * 40)
        })))]
        res_repair.usage = MagicMock(total_tokens=120)

        mock_client.chat.completions.create.side_effect = [res_initial, res_repair]

        gen = ArticleGenerator()
        source_text = "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates. " + " ".join(["content"] * 200)

        result = gen.generate(
            extracted_text=source_text,
            company_name="Tata Motors Limited",
            symbol="TATAMOTORS"
        )

        self.assertTrue(result.success)
        summary_words = len(result.article_summary.split())
        self.assertTrue(50 <= summary_words <= 60, f"Summary word count {summary_words} not in [50, 60]")
        self.assertEqual(result.tokens_used, 620)
        self.assertFalse(result.transient_error)

    # -----------------------------------------------------------------------
    # 32. AI Multiple Field Repair (title and summary)
    # -----------------------------------------------------------------------
    @patch("app.ai.article_generator._get_client")
    def test_32_article_repair_multiple(self, mock_get_client):
        """Verify that both title and summary are repaired in sequence if both are invalid."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        res_initial = MagicMock()
        res_initial.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates by Wide Margin Across Domestic and Global Markets",
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit.",
            "article_body": "Tata Motors announced its financial results today. " + " ".join(["word"] * 255),
            "seo_title": "Tata Motors Q4 Results",
            "seo_description": "Tata Motors Q4 profit rises 45 percent",
            "seo_keywords": "tata, motors, q4",
            "suggested_category": "Financial Results"
        })))]
        res_initial.usage = MagicMock(total_tokens=500)

        res_repair_title = MagicMock()
        res_repair_title.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Net Profit Rises 45% YoY"
        })))]
        res_repair_title.usage = MagicMock(total_tokens=100)

        res_repair_summary = MagicMock()
        res_repair_summary.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["expanded"] * 40)
        })))]
        res_repair_summary.usage = MagicMock(total_tokens=150)

        mock_client.chat.completions.create.side_effect = [res_initial, res_repair_title, res_repair_summary]

        gen = ArticleGenerator()
        source_text = "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates. " + " ".join(["content"] * 200)

        result = gen.generate(
            extracted_text=source_text,
            company_name="Tata Motors Limited",
            symbol="TATAMOTORS"
        )

        self.assertTrue(result.success)
        self.assertEqual(result.article_title, "Tata Motors Q4 Net Profit Rises 45% YoY")
        summary_words = len(result.article_summary.split())
        self.assertTrue(50 <= summary_words <= 60, f"Summary word count {summary_words} not in [50, 60]")
        self.assertEqual(result.tokens_used, 750)
        self.assertFalse(result.transient_error)

    # -----------------------------------------------------------------------
    # 33. AI Repair Failure Reverts to Retry Mechanism
    # -----------------------------------------------------------------------
    @patch("app.ai.article_generator._get_client")
    def test_33_article_repair_failed_reverts_to_retry(self, mock_get_client):
        """Verify that if repair fails to produce a valid field, it falls back to the retry mechanism."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        res_initial = MagicMock()
        res_initial.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates by Wide Margin Across Domestic and Global Markets",
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["word"] * 40),
            "article_body": "Tata Motors announced its financial results today. " + " ".join(["word"] * 255),
            "seo_title": "Tata Motors Q4 Results",
            "seo_description": "Tata Motors Q4 profit rises 45 percent",
            "seo_keywords": "tata, motors, q4",
            "suggested_category": "Financial Results"
        })))]
        res_initial.usage = MagicMock(total_tokens=500)

        # Repair returns another invalid title (too long)
        res_repair = MagicMock()
        res_repair.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Net Profit Still Exceeds 100 Characters Indeed It Does My Friend When Written Way Too Long For Validation"
        })))]
        res_repair.usage = MagicMock(total_tokens=100)

        mock_client.chat.completions.create.side_effect = [res_initial, res_repair]

        gen = ArticleGenerator()
        source_text = "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates. " + " ".join(["content"] * 200)

        result = gen.generate(
            extracted_text=source_text,
            company_name="Tata Motors Limited",
            symbol="TATAMOTORS"
        )

        self.assertFalse(result.success)
        self.assertTrue(result.transient_error)
        self.assertIn("Validation failed after repair", result.error)

    # -----------------------------------------------------------------------
    # 34. AI No Repair Attempt for Non-Length Validation Failures
    # -----------------------------------------------------------------------
    @patch("app.ai.article_generator._get_client")
    def test_34_article_no_repair_for_non_length_failures(self, mock_get_client):
        """Verify that non-length failures (e.g. body too short) immediately fail without repair."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        res_initial = MagicMock()
        res_initial.choices = [MagicMock(message=MagicMock(content=json.dumps({
            "article_title": "Tata Motors Q4 Profit Up 45%", # Valid title (no title length issue)
            "article_summary": "Tata Motors reported a robust 45 percent increase in its consolidated net profit for the fourth quarter. " + " ".join(["word"] * 40),
            "article_body": "Tata Motors results.", # Too short (non-length issue for title/summary)
            "seo_title": "Tata Motors Q4 Results",
            "seo_description": "Tata Motors Q4 profit rises 45 percent",
            "seo_keywords": "tata, motors, q4",
            "suggested_category": "Financial Results"
        })))]
        res_initial.usage = MagicMock(total_tokens=500)

        mock_client.chat.completions.create.side_effect = [res_initial]

        gen = ArticleGenerator()
        source_text = "Tata Motors Q4 Net Profit Rises 45% YoY and Beats All Analyst Estimates. " + " ".join(["content"] * 200)

        result = gen.generate(
            extracted_text=source_text,
            company_name="Tata Motors Limited",
            symbol="TATAMOTORS"
        )

        self.assertFalse(result.success)
        self.assertTrue(result.transient_error)
        self.assertIn("Validation failed: Article body too short", result.error)
        # Verify no repair calls were made (exactly 1 call to completions API)
        self.assertEqual(mock_client.chat.completions.create.call_count, 1)


if __name__ == "__main__":
    unittest.main()
