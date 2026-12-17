"""
app/scraper/nse_scraper.py  — enhanced with duplicate engine integration.
Original scraping logic fully preserved.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any, Optional
from urllib.parse import urljoin

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import get_settings
from app.database import ScrapedPDF, ScraperLog, get_db_session
from app.services.duplicate_engine import DuplicateEngine
from app.utils.helpers import sha256_hash
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()

try:
    from curl_cffi import requests
    from curl_cffi.requests.errors import RequestsError
except Exception as exc:
    logger.warning(f"Scraper: curl_cffi not available: {exc}")
    requests = None
    RequestsError = Exception

try:
    from bs4 import BeautifulSoup
except Exception as exc:
    logger.warning(f"Scraper: BeautifulSoup not available: {exc}")
    BeautifulSoup = None

_duplicate_engine = DuplicateEngine()

# UPGRADE: relevance pre-filter (safe import — never break scraping)
try:
    from app.services.relevance_engine import relevance_engine
except Exception as exc:  # pragma: no cover - defensive
    logger.error(f"NSEScraper: relevance_engine import failed: {exc}")
    relevance_engine = None

# UPGRADE: runtime-configurable date window (safe import).
try:
    from app.services.settings_service import settings_service
except Exception as exc:  # pragma: no cover - defensive
    logger.error(f"NSEScraper: settings_service import failed: {exc}")
    settings_service = None

# NEW: Market Impact Scoring gate #1 — "by Subject" (pre-download, safe import).
# Scores each kept announcement's subject line BEFORE the PDF is downloaded so
# low-impact filings never consume bandwidth, extraction, or LLM tokens.
try:
    from app.services.subject_impact_scorer import subject_impact_scorer
except Exception as exc:  # pragma: no cover - defensive
    logger.error(f"NSEScraper: subject_impact_scorer import failed: {exc}")
    subject_impact_scorer = None

_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0",
    "Mozilla/5.0 (AppleWebKit/537.36; KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
]


def _build_session() -> requests.Session:
    import random
    session = requests.Session(impersonate="chrome")
    ua = random.choice(_USER_AGENTS)
    session.headers.update({
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Referer": "https://www.google.com/",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    })
    return session


class NSEScraper:

    def __init__(self) -> None:
        self._session: Optional[requests.Session] = None

    def run(self) -> int:
        logger.info("Starting NSE scrape cycle")
        new_count = 0
        try:
            self._session = self._init_session()
            announcements = self._fetch_announcements()
            logger.info(f"Fetched {len(announcements)} announcements from NSE")

            # UPGRADE: collect per-subject decisions and flush to scraper_logs in
            # ONE DB write at end of cycle (dashboard-visible, but lightweight).
            audit: list[tuple[str, str]] = []
            audit.append(("INFO", f"Cycle start — fetched {len(announcements)} announcements from NSE feed"))

            skipped_irrelevant = 0
            skipped_lowvalue = 0
            kept: list[dict] = []
            for ann in announcements:
                pdf_url = ann.get("pdf_url")
                if not pdf_url:
                    continue

                url_hash = sha256_hash(pdf_url)
                symbol = ann.get("symbol", "") or "—"
                subject = (ann.get("announcement_type") or "")[:120]

                # UPGRADE 1: URL hash duplicate check
                if _duplicate_engine.is_url_duplicate(url_hash):
                    audit.append(("DEBUG", f"Skip (dup URL) [{symbol}] subj=\"{subject}\""))
                    continue

                # UPGRADE: RSS/subject relevance pre-filter (fail-open).
                # Drop confidently-irrelevant announcements before download so
                # they never consume bandwidth, CPU or LLM tokens downstream.
                if relevance_engine is not None:
                    keep, score, event_type, reason = relevance_engine.should_download(
                        ann.get("announcement_type", "")
                    )
                    if not keep:
                        skipped_irrelevant += 1
                        logger.info(
                            f"Pre-filter skip [{symbol}] "
                            f"score={score} reason={reason} subj={subject}"
                        )
                        audit.append(("DEBUG",
                            f"Skip (not relevant) [{symbol}] event={event_type} "
                            f"score={score} ({reason}) subj=\"{subject}\""))
                        continue

                    # Low-value subject hard filter: drop routine 'other'
                    # filings (General Updates / Updates / Shareholders meeting /
                    # ESOP) BEFORE download, extraction and AI. Applies ONLY when
                    # event=='other'; never affects high-priority events or scoring.
                    if event_type == "other" and relevance_engine.is_low_value_subject(
                        ann.get("announcement_type", "")
                    ):
                        skipped_lowvalue += 1
                        logger.info(
                            f"Skip (low-value subject filter) [{symbol}] "
                            f"event=other subj=\"{subject}\""
                        )
                        audit.append(("INFO",
                            f"Skip (low-value subject filter) [{symbol}] "
                            f"event=other subj=\"{subject}\""))
                        continue

                    # Kept — defer queuing until after company-level dedup.
                    kept.append({
                        "ann": ann, "url_hash": url_hash, "symbol": symbol,
                        "subject": subject, "event_type": event_type, "score": score,
                    })
                else:
                    kept.append({
                        "ann": ann, "url_hash": url_hash, "symbol": symbol,
                        "subject": subject, "event_type": "", "score": 0,
                    })

            # UPGRADE: Company-level dedup/consolidation (within THIS cycle only).
            # Keep the single highest-priority announcement per company; suppress
            # the rest so they never download / extract / call AI. Additive layer;
            # does not change classification, scoring or any existing filter.
            primaries = self._consolidate_by_company(kept, audit)
            suppressed_dedup = len(kept) - len(primaries)

            # UPGRADE: Market Impact Scoring gate #1 — "by Subject". Runs AFTER
            # the free keyword filters + company dedup (so the AI is only ever
            # called once per surviving company/announcement per cycle), and
            # BEFORE the PDF is persisted/downloaded. Announcements that score
            # below threshold are never scraped at all — this is the main
            # token/bandwidth saving of the two-gate design.
            skipped_low_impact = 0
            for item in primaries:
                ann = item["ann"]
                symbol = item["symbol"]
                subject = item["subject"]
                impact_score, impact_grade = None, None

                if subject_impact_scorer is not None:
                    try:
                        result = subject_impact_scorer.score_subject(
                            symbol=symbol if symbol != "—" else "",
                            company_name=ann.get("company_name", ""),
                            subject=ann.get("announcement_type", ""),
                        )
                        impact_score, impact_grade = result.score, result.grade
                        if not result.should_proceed:
                            skipped_low_impact += 1
                            logger.info(
                                f"Skip (low subject impact) [{symbol}] "
                                f"score={result.score} grade={result.grade} subj=\"{subject}\""
                            )
                            audit.append(("INFO",
                                f"Skip (low subject impact) [{symbol}] score={result.score} "
                                f"grade={result.grade} subj=\"{subject}\""))
                            continue
                    except Exception as exc:
                        logger.warning(f"Subject impact scoring call failed (proceeding): {exc}")

                self._persist(ann, item["url_hash"], impact_score, impact_grade)
                new_count += 1

            audit.append(("INFO",
                f"Cycle summary — {new_count} queued, {skipped_irrelevant} skipped "
                f"(irrelevant), {skipped_lowvalue} skipped (low-value), "
                f"{skipped_low_impact} skipped (low subject impact), "
                f"{suppressed_dedup} suppressed (company dedup) "
                f"of {len(announcements)} announcements"))
            self._write_audit(audit)

            if skipped_irrelevant:
                logger.info(
                    f"Pre-filter: skipped {skipped_irrelevant} irrelevant of "
                    f"{len(announcements)} announcements ({new_count} queued)"
                )

        except Exception as exc:
            logger.error(f"Scrape cycle failed: {exc}", exc_info=True)
        finally:
            if self._session:
                self._session.close()

        logger.info(f"Scrape cycle complete – {new_count} new PDFs queued")
        return new_count

    @staticmethod
    def _consolidate_by_company(kept: list[dict], audit: list[tuple[str, str]]) -> list[dict]:
        """
        Within a single scrape cycle, keep only the highest-priority announcement
        per company. Suppressed announcements are logged and attached to the
        primary as related context (no extra PDF/AI). Different companies are
        never merged; empty/unknown symbols are processed individually.

        FAIL-OPEN: if disabled, the engine is unavailable, or anything errors,
        every kept announcement is returned unchanged (prior behavior).
        """
        def _queue_all(items: list[dict]) -> list[dict]:
            for it in items:
                audit.append(("INFO",
                    f"Queued [{it['symbol']}] event={it['event_type']} "
                    f"score={it['score']} subj=\"{it['subject']}\""))
            return items

        enabled = True
        if settings_service:
            try:
                enabled = settings_service.get_bool("company_dedup_enabled", True)
            except Exception:
                enabled = True

        if not enabled or relevance_engine is None or len(kept) <= 1:
            return _queue_all(kept)

        try:
            # Group by company; unknown/empty symbols are never grouped together.
            groups: dict[str, list[dict]] = {}
            singles: list[dict] = []
            for it in kept:
                sym = it["symbol"]
                if not sym or sym == "—":
                    singles.append(it)
                else:
                    groups.setdefault(sym, []).append(it)

            primaries: list[dict] = _queue_all(singles)

            for sym, items in groups.items():
                for it in items:
                    it["priority"] = relevance_engine.event_priority(
                        it["event_type"], it["ann"].get("announcement_type", "")
                    )
                # Stable sort keeps feed order on ties; highest priority first.
                ordered = sorted(items, key=lambda x: x["priority"], reverse=True)
                primary, suppressed = ordered[0], ordered[1:]

                # Step 4: attach suppressed metadata to the primary (no schema change).
                if suppressed:
                    primary["ann"]["related_events"] = [
                        {"subject": s["ann"].get("announcement_type", ""),
                         "event_type": s["event_type"], "priority": s["priority"]}
                        for s in suppressed
                    ]

                primaries.append(primary)
                audit.append(("INFO",
                    f"Queued [{sym}] event={primary['event_type']} "
                    f"score={primary['score']} subj=\"{primary['subject']}\""))
                audit.append(("INFO",
                    f"Dedup Group [{sym}] Primary: {primary['subject']} "
                    f"(priority={primary['priority']})"))
                if suppressed:
                    for s in suppressed:
                        audit.append(("INFO",
                            f"  Suppressed [{sym}]: {s['subject']} "
                            f"(priority={s['priority']})"))
                    logger.info(
                        f"Dedup Group [{sym}] primary={primary['subject']!r} "
                        f"suppressed={[s['subject'] for s in suppressed]}")
                else:
                    audit.append(("INFO", f"  Suppressed [{sym}]: None"))

            return primaries
        except Exception as exc:
            logger.warning(f"Company dedup failed (processing all): {exc}")
            return _queue_all(kept)

    @staticmethod
    def _write_audit(rows: list[tuple[str, str]]) -> None:
        """Flush per-subject scrape decisions to scraper_logs in one DB write.

        Dashboard 'Logs' view (stage=scraper) shows which subjects were queued
        vs skipped. Non-fatal: logging must never break the scrape cycle.
        """
        if not rows:
            return
        try:
            with get_db_session() as session:
                session.add_all([
                    ScraperLog(pdf_id=None, level=level, stage="scraper", message=message)
                    for level, message in rows
                ])
        except Exception as exc:
            logger.warning(f"Failed to write scrape audit logs (non-fatal): {exc}")

    def _init_session(self) -> requests.Session:
        import random
        session = _build_session()
        try:
            # Random delay before warm-up
            time.sleep(random.uniform(1.0, 3.0))
            resp = session.get(settings.nse_base_url, timeout=settings.nse_request_timeout)
            resp.raise_for_status()
            time.sleep(random.uniform(0.5, 1.5))
        except RequestsError as exc:
            logger.warning(f"Session warm-up failed: {exc}")
        return session

    @retry(
        retry=retry_if_exception_type(RequestsError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=5, max=30),
        reraise=True,
    )
    def _fetch_announcements(self) -> list[dict]:
        api_url = f"{settings.nse_base_url}/api/corporate-announcements?index=equities"
        try:
            # Add Referer and other headers required specifically for the API call
            self._session.headers.update({
                "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
                "Accept": "*/*",
                "X-Requested-With": "XMLHttpRequest",
            })
            resp = self._session.get(api_url, timeout=settings.nse_request_timeout)
            status = resp.status_code
            resp.raise_for_status()

            # NSE often answers a blocked request with HTTP 200 but an HTML
            # challenge page instead of JSON. Detect that and surface it to the
            # dashboard so empty cycles are explained (not silently swallowed).
            try:
                data = resp.json()
            except ValueError:
                snippet = (resp.text or "")[:160].replace("\n", " ").strip()
                self._write_audit([("ERROR",
                    f"NSE API HTTP {status} but body is NOT JSON — likely an IP "
                    f"block / challenge page. Body starts: {snippet!r}")])
                logger.warning(f"NSE API non-JSON (HTTP {status}); falling back to HTML")
                return self._html_fallback()

            raw = len(data.get("data", [])) if isinstance(data, dict) else len(data or [])
            results = self._parse_json_announcements(data)
            self._write_audit([("INFO" if raw else "WARNING",
                f"NSE API HTTP {status}: {raw} raw items from feed, "
                f"{len(results)} kept after date window")])
            if not results:
                return self._html_fallback()
            return results
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", "?")
            self._write_audit([("ERROR",
                f"NSE API request failed (HTTP {status}): {str(exc)[:160]} — "
                f"trying HTML fallback")])
            logger.warning(f"JSON API failed ({exc}), falling back to HTML")
            return self._html_fallback()

    def _html_fallback(self) -> list[dict]:
        """HTML scrape fallback, with dashboard-visible result count."""
        html = self._scrape_html_announcements()
        self._write_audit([("INFO" if html else "ERROR",
            f"HTML fallback returned {len(html)} announcements"
            + ("" if html else " — NSE appears to be blocking this host (no data via API or HTML)"))])
        return html

    def _parse_json_announcements(self, data: list | dict) -> list[dict]:
        import pytz
        results: list[dict] = []
        if isinstance(data, dict):
            items = data.get("data", [])
        else:
            items = data

        # Current time in India/scheduler timezone (e.g. Asia/Kolkata).
        tz = pytz.timezone(settings.scheduler_timezone or "Asia/Kolkata")
        now_ist = datetime.now(tz).replace(tzinfo=None)  # naive IST to match NSE dates

        # Rolling look-back window instead of a strict calendar-today filter.
        # At ~9 AM the NSE feed is mostly the *previous* day's filings (few post
        # before the 09:15 open); a calendar-today filter discarded them all and
        # produced 0 results. A 24h window keeps "latest news only" while not
        # going empty overnight/early-morning. Runtime-configurable; 0 disables.
        lookback_hours = 24
        if settings_service:
            try:
                lookback_hours = settings_service.get_int("scraper_lookback_hours", 24)
            except Exception:
                lookback_hours = 24
        cutoff = now_ist - timedelta(hours=lookback_hours) if lookback_hours > 0 else None

        # Diagnostic counters so the dashboard distinguishes "API returned
        # nothing" from "everything filtered out by the date window".
        raw_count = len(items)
        dropped_old = 0
        kept_nodate = 0
        dropped_nopdf = 0

        # One-time visibility into the live NSE field names (the API uses
        # `desc`/`attchmntText`/`sm_name`, not `subject`/`corp_name`).
        if items:
            try:
                logger.info(f"NSE raw item keys: {sorted(items[0].keys())}")
            except Exception:
                pass
        else:
            logger.warning(
                "NSE API returned 0 raw items — likely a session/cookie or "
                "rate-limit issue (not a date-filter problem)."
            )

        for item in items:
            pdf_url = item.get("attchmntFile") or item.get("pdf_link") or ""
            if not pdf_url:
                dropped_nopdf += 1
                continue
            if not pdf_url.startswith("http"):
                pdf_url = urljoin(settings.nse_base_url, pdf_url)
            if not pdf_url.lower().endswith(".pdf") and "pdf" not in pdf_url.lower():
                dropped_nopdf += 1
                continue

            raw_date = item.get("an_dt") or item.get("exchdisstime") or ""
            ann_date = self._parse_date(raw_date)

            # Filter: keep only recent filings (rolling look-back window).
            if not ann_date:
                # No parseable date — keep (fail-open) so we never lose news to
                # an unexpected date format.
                kept_nodate += 1
            elif cutoff is not None and ann_date < cutoff:
                dropped_old += 1
                logger.debug(f"Skipping stale announcement {ann_date} (cutoff {cutoff})")
                continue

            # NSE corporate-announcements API field names: the subject/purpose
            # is `desc` (with richer detail in `attchmntText`) and the company
            # name is `sm_name`. Older fallbacks kept for resilience.
            subject = (
                item.get("desc")
                or item.get("subject")
                or item.get("attchmntText")
                or ""
            ).strip()
            company = (
                item.get("sm_name")
                or item.get("corp_name")
                or item.get("companyName")
                or ""
            ).strip()

            results.append({
                "pdf_url": pdf_url,
                "company_name": company[:512],
                "symbol": item.get("symbol", ""),
                "announcement_type": subject[:255],
                "announcement_date": ann_date,
            })

        logger.info(
            f"NSE parse: {raw_count} raw → {len(results)} kept "
            f"(window={lookback_hours}h; dropped_old={dropped_old}, "
            f"no_pdf={dropped_nopdf}, kept_no_date={kept_nodate})"
        )
        return results

    def _scrape_html_announcements(self) -> list[dict]:
        results: list[dict] = []
        try:
            resp = self._session.get(settings.nse_announcements_url, timeout=settings.nse_request_timeout)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")
            for a_tag in soup.find_all("a", href=True):
                href: str = a_tag["href"]
                if ".pdf" in href.lower():
                    pdf_url = href if href.startswith("http") else urljoin(settings.nse_base_url, href)
                    results.append({
                        "pdf_url": pdf_url,
                        "company_name": "",
                        "symbol": "",
                        "announcement_type": a_tag.get_text(strip=True)[:255],
                        "announcement_date": None,
                    })
        except Exception as exc:
            logger.error(f"HTML fallback scraping failed: {exc}")
        return results

    @staticmethod
    def _persist(
        ann: dict, url_hash: str,
        impact_score: Optional[int] = None, impact_grade: Optional[str] = None,
    ) -> None:
        """Persist announcement to DB using ON DUPLICATE KEY UPDATE to avoid crashes.

        impact_score/impact_grade (optional) are the subject-based market impact
        gate's result, stored immediately so the dashboard/audit trail shows WHY
        this announcement was queued, with no extra DB round-trip.
        """
        from sqlalchemy import text
        try:
            sql = text("""
                INSERT INTO scraped_pdfs
                    (pdf_url, url_hash, company_name, symbol, announcement_type,
                     announcement_date, status, discovered_at, updated_at,
                     download_attempts, extract_attempts, ai_attempts,
                     market_impact_score, market_impact_grade)
                VALUES
                    (:pdf_url, :url_hash, :company_name, :symbol, :ann_type,
                     :ann_date, :status, :now, :now, 0, 0, 0,
                     :impact_score, :impact_grade)
                ON DUPLICATE KEY UPDATE
                    updated_at = VALUES(updated_at)
            """)

            with get_db_session() as session:
                session.execute(sql, {
                    "pdf_url": ann["pdf_url"],
                    "url_hash": url_hash,
                    "company_name": ann.get("company_name", ""),
                    "symbol": ann.get("symbol", ""),
                    "ann_type": ann.get("announcement_type", ""),
                    "ann_date": ann.get("announcement_date"),
                    "status": "pending",
                    "now": datetime.utcnow(),
                    "impact_score": impact_score,
                    "impact_grade": impact_grade,
                })
        except Exception as exc:
            logger.error(f"Failed to persist PDF record: {exc}")

    @staticmethod
    def _parse_date(raw: str) -> Optional[datetime]:
        formats = ["%d-%b-%Y %H:%M:%S", "%d-%b-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"]
        for fmt in formats:
            try:
                return datetime.strptime(raw.strip(), fmt)
            except ValueError:
                continue
        return None
