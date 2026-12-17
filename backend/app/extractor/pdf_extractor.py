import re
from datetime import datetime
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

from app.config import get_settings
from app.database import ScrapedPDF, get_db_session
from app.services.retry_engine import RetryEngine
from app.utils.helpers import sanitise_text
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()

try:
    import fitz
except Exception as exc:
    logger.warning(f"Extractor: fitz (PyMuPDF) not available: {exc}")
    fitz = None

try:
    import pdfplumber
except Exception as exc:
    logger.warning(f"Extractor: pdfplumber not available: {exc}")
    pdfplumber = None

try:
    import cv2
    import numpy as np
    from PIL import Image
except Exception as exc:
    logger.warning(f"Extractor: cv2/numpy/PIL not available: {exc}")
    cv2 = None
    np = None
    Image = None

# UPGRADE: Safe import of settings_service
try:
    from app.services.settings_service import settings_service
except Exception as exc:
    logger.error(f"Extractor: Failed to import settings_service: {exc}")
    settings_service = None
from app.utils.helpers import sanitise_text

settings = get_settings()

# UPGRADE: first-page relevance gate (safe import — never break extraction)
try:
    from app.services.relevance_engine import relevance_engine
except Exception as exc:  # pragma: no cover - defensive
    logger.error(f"Extractor: relevance_engine import failed: {exc}")
    relevance_engine = None

_MIN_TEXT_CHARS = 100
_OCR_CONFIDENCE_THRESHOLD = 60
_retry_engine = RetryEngine()


class PDFExtractor:

    def process_downloaded(self) -> int:
        batch_size = settings_service.get_int("extractor_batch_size", 20) if settings_service else 20
        concurrency = settings_service.get_int("extractor_concurrency", 4) if settings_service else 4
        
        records = self._get_downloaded(batch_size)
        if not records:
            logger.debug("No downloaded PDFs to extract")
            return 0

        logger.info(f"Extractor: Starting concurrent extraction of {len(records)} PDFs (concurrency={concurrency})")
        
        success_count = 0
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            results = list(executor.map(self._extract, records))
            success_count = sum(1 for r in results if r)

        logger.info(f"Extractor: {success_count}/{len(records)} successful")
        return success_count

    def _extract(self, record: ScrapedPDF) -> bool:
        pdf_id = record.id
        path = record.local_path

        if not path or not Path(path).exists():
            logger.warning(f"[PDF {pdf_id}] Local file not found: {path}. Resetting to pending for redownload.")
            self._update(pdf_id, status="pending", error="Local file missing - reset to pending")
            return False

        logger.info(f"[PDF {pdf_id}] Extracting text from {path}")

        # UPGRADE: First-page relevance gate (Step 2-4). Cheaply read page 1
        # and bail out before full extraction/OCR if clearly irrelevant.
        # Fail-open: any error or doubt proceeds with normal extraction.
        if relevance_engine is not None:
            try:
                page1 = self._first_page_text(path)
                if not relevance_engine.is_first_page_relevant(page1, record.announcement_type or ""):
                    logger.info(f"[PDF {pdf_id}] First-page gate: irrelevant – skipping full extraction")
                    self._update(pdf_id, status="skipped", error="Filtered: first-page not investor-relevant")
                    return False
            except Exception as exc:
                logger.warning(f"[PDF {pdf_id}] First-page gate error (proceeding): {exc}")

        try:
            ocr_enabled = settings_service.get_bool("ocr_enabled", True) if settings_service else True
            text, ocr_used, quality_score = self._extract_text(path, ocr_enabled)
        except Exception as exc:
            logger.error(f"[PDF {pdf_id}] Extraction error: {exc}", exc_info=True)
            self._update(pdf_id, status="failed", error=str(exc))
            extract_attempts = (record.extract_attempts or 0) + 1
            _retry_engine.schedule_retry(pdf_id, "extract", str(exc), extract_attempts)
            return False

        if not text.strip():
            logger.warning(f"[PDF {pdf_id}] No text extracted – skipping")
            self._update(pdf_id, status="failed", error="No extractable text found")
            return False

        clean = clean_extracted_text(text)
        
        # Final quality check
        min_threshold = settings_service.get_int("min_extraction_threshold", _MIN_TEXT_CHARS) if settings_service else _MIN_TEXT_CHARS
        if len(clean) < min_threshold:
             logger.warning(f"[PDF {pdf_id}] Extracted text too short ({len(clean)} chars) even after OCR")
             # Mark as failed but maybe don't retry if OCR already used
             self._update(pdf_id, status="failed", error="Insufficient text quality")
             return False

        self._update(pdf_id, status="extracted", extracted_text=clean, ocr_used=ocr_used)
        _retry_engine.mark_retry_succeeded(pdf_id, "extract")
        logger.info(f"[PDF {pdf_id}] Extracted {len(clean)} chars (ocr={ocr_used}, score={quality_score})")
        return True

    def _extract_text(self, path: str, ocr_enabled: bool = True) -> tuple[str, bool, int]:
        fitz_text = self._extract_fitz(path)
        plumber_text = self._extract_plumber(path)
        
        # Prefer plumber for tables, fitz for speed
        combined = fitz_text if len(fitz_text) >= len(plumber_text) else plumber_text
        
        min_chars = settings_service.get_int("ocr_trigger_threshold", _MIN_TEXT_CHARS) if settings_service else _MIN_TEXT_CHARS
        
        # Improved sparse-text detection: check for alphanumeric ratio
        alpha_ratio = len([c for c in combined if c.isalnum()]) / max(len(combined.strip()), 1)
        is_sparse = len(combined.strip()) < min_chars or alpha_ratio < 0.3
        
        if ocr_enabled and is_sparse:
            logger.info(f"Text sparse/low-quality ({len(combined.strip())} chars, ratio={alpha_ratio:.2f}), running enhanced OCR")
            ocr_text, confidence = self._extract_ocr(path)
            if len(ocr_text) > len(combined) * 0.8: # Even if slightly shorter, OCR might be better quality
                return ocr_text, True, confidence
            
        return combined, False, 100

    @staticmethod
    def _first_page_text(path: str) -> str:
        """Cheaply read text from page 1 only (used by the relevance gate)."""
        try:
            doc = fitz.open(path)
            try:
                if doc.page_count == 0:
                    return ""
                return doc[0].get_text("text") or ""
            finally:
                doc.close()
        except Exception as exc:
            logger.debug(f"First-page read failed for {path}: {exc}")
            return ""

    @staticmethod
    def _extract_fitz(path: str) -> str:
        pages: list[str] = []
        try:
            doc = fitz.open(path)
            for page in doc:
                pages.append(page.get_text("text"))
            doc.close()
        except Exception as exc:
            logger.warning(f"PyMuPDF failed for {path}: {exc}")
        return "\n".join(pages)

    @staticmethod
    def _extract_plumber(path: str) -> str:
        pages: list[str] = []
        try:
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages:
                    page_text = page.extract_text() or ""
                    # Table extraction is slow, only do it if page text is very low
                    if len(page_text.strip()) < 200:
                        tables = page.extract_tables() or []
                        for table in tables:
                            for row in table:
                                cleaned_row = [cell.strip() if cell else "" for cell in (row or [])]
                                if any(cleaned_row):
                                    page_text += " | ".join(cleaned_row) + "\n"
                    pages.append(page_text)
        except Exception as exc:
            logger.warning(f"pdfplumber failed for {path}: {exc}")
        return "\n".join(pages)

    def _extract_ocr(self, path: str) -> tuple[str, int]:
        try:
            import pytesseract
            pages: list[str] = []
            confidences: list[int] = []
            
            doc = fitz.open(path)
            total_pages = len(doc)
            truncated = total_pages > 5
            # Limit OCR to first 5 pages for performance in production
            for page_num, page in enumerate(doc):
                if page_num >= 5: break
                
                # Dynamic DPI scaling
                dpi = 300
                mat = fitz.Matrix(dpi / 72, dpi / 72)
                pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB)
                img_data = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                
                img_bgr = cv2.cvtColor(img_data, cv2.COLOR_RGB2BGR)
                processed = self._preprocess_image(img_bgr)
                
                # Use image_to_data for confidence scoring
                data = pytesseract.image_to_data(processed, output_type='dict')
                
                # Filter low-confidence words
                conf_values = [int(c) for c in data['conf'] if c != '-1']
                avg_conf = sum(conf_values) / len(conf_values) if conf_values else 0
                
                min_ocr_conf = settings_service.get_int("ocr_min_confidence", _OCR_CONFIDENCE_THRESHOLD) if settings_service else _OCR_CONFIDENCE_THRESHOLD
                if avg_conf < min_ocr_conf:
                    logger.warning(f"OCR page {page_num+1} confidence low: {avg_conf}")
                    # Try fallback preprocessing if confidence is very low
                    processed = self._preprocess_fallback(img_bgr)
                    data = pytesseract.image_to_data(processed, output_type='dict')
                    conf_values = [int(c) for c in data['conf'] if c != '-1']
                    avg_conf = sum(conf_values) / len(conf_values) if conf_values else 0

                text = pytesseract.image_to_string(processed, lang="eng", config="--psm 1")
                if len(text.strip()) > 10:
                    pages.append(text)
                    confidences.append(avg_conf)
                
                logger.debug(f"OCR page {page_num + 1}: {len(text)} chars (conf={avg_conf:.1f})")
                
            doc.close()
            final_conf = sum(confidences) / len(confidences) if confidences else 0
            combined_ocr = "\n".join(pages)
            if truncated and combined_ocr:
                combined_ocr += f"\n\n[Note: OCR extraction truncated after 5 pages. Source document contains {total_pages} pages.]"
            return combined_ocr, int(final_conf)
        except Exception as exc:
            logger.error(f"OCR extraction failed: {exc}")
            return "", 0

    @staticmethod
    def _preprocess_image(img):
        """Standard high-quality preprocessing."""
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # Adaptive Thresholding instead of simple binarization
        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
            cv2.THRESH_BINARY, 11, 2
        )
        
        # Median blur to remove salt and pepper noise
        denoised = cv2.medianBlur(thresh, 3)
        
        return denoised

    @staticmethod
    def _preprocess_fallback(img):
        """Fallback for difficult/scanned documents."""
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        # Dilate then erode to connect broken characters
        kernel = np.ones((1, 1), np.uint8)
        img = cv2.dilate(gray, kernel, iterations=1)
        img = cv2.erode(img, kernel, iterations=1)
        # Otsu's binarization
        _, thresh = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return thresh

    @staticmethod
    def _get_downloaded(limit: int = 20) -> list[ScrapedPDF]:
        try:
            with get_db_session() as session:
                return (
                    session.query(ScrapedPDF)
                    .filter_by(status="downloaded")
                    .order_by(ScrapedPDF.downloaded_at.asc())
                    .limit(limit)
                    .all()
                )
        except Exception as exc:
            logger.error(f"Failed to fetch downloaded PDFs: {exc}")
            return []

    @staticmethod
    def _update(pdf_id: int, status: str, extracted_text: Optional[str] = None,
                ocr_used: bool = False, error: Optional[str] = None,
                attempt_increment: bool = False) -> None:
        try:
            with get_db_session() as session:
                record = session.get(ScrapedPDF, pdf_id)
                if record:
                    record.status = status
                    if extracted_text is not None:
                        record.extracted_text = extracted_text
                    record.ocr_used = ocr_used
                    if error:
                        record.last_error = error
                    if attempt_increment or status == "failed":
                        record.extract_attempts = (record.extract_attempts or 0) + 1
                    record.processed_at = datetime.utcnow()
        except Exception as exc:
            logger.error(f"Failed to update extraction status: {exc}")


def clean_extracted_text(text: str) -> str:
    if not text:
        return ""
    text = sanitise_text(text)
    # Remove junk patterns
    text = re.sub(r"(?m)^\s*-?\s*\d+\s*-?\s*$", "", text)
    text = re.sub(r"(?im)^\s*page\s+\d+\s+(of\s+\d+)?\s*$", "", text)
    text = re.sub(r"CIN\s*:\s*[A-Z0-9]+", "", text, flags=re.IGNORECASE)
    
    # Financial PDF specific junk removal (line-level matching without DOTALL)
    junk_patterns = [
        r"National Stock Exchange of India Limited.*",
        r"NSE\s*-\s*Exchange.*",
        r"This is a computer generated.*",
        r"Thanking you.*",
        r"Yours (faithfully|truly|sincerely).*",
        r"Regd\. Office.*",
        r"Tel\s*:\s*[\d\s-]+",
        r"Fax\s*:\s*[\d\s-]+",
        r"Website\s*:\s*\S+",
    ]
    for pat in junk_patterns:
        text = re.sub(pat, "", text, flags=re.IGNORECASE)
        
    # Remove excessive special characters that often appear in bad OCR
    text = re.sub(r"[^\x20-\x7E\n\r\t\u00C0-\u024F₹%().,;:/\\-]", " ", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
