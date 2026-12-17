"""
app/services/stock_sector_mapper.py
=====================================
Auto-assigns existing stock_id, stock_symbol, and sector_id records to
a generated news article row in the `news` table.

Design rules (production-safe):
  * READ-ONLY from master tables (stocks, sectors). NEVER inserts, updates,
    or deletes any stock or sector record.
  * ONLY writes to the `news` table (existing columns: stock_id, sector_id, stock_symbol).
  * FAIL-OPEN: any exception is caught, logged, and swallowed — news storage
    is NEVER blocked by a classification failure.
  * IDEMPOTENT: calling assign() twice with the same slug produces the same
    result. No duplicate records are created.
  * Feature-flag: disabled immediately by setting `stock_sector_auto_assign`
    to `false` in scraper_settings without a server restart.
  * Zero additional AI calls — deterministic DB lookup only.
"""

import re
from typing import Optional, Tuple

from sqlalchemy import text

from app.database import get_db_session
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Safe import — a missing settings_service must never break the pipeline.
try:
    from app.services.settings_service import settings_service
except Exception as _exc:  # pragma: no cover
    logger.error(f"[STOCK-MAPPING] settings_service import failed: {_exc}")
    settings_service = None

# Sector synonyms and abbreviations mapping
_SECTOR_SYNONYMS: dict[str, list[str]] = {
    "it": ["information technology", "software", "tech", "it services", "it & ites"],
    "information technology": ["it", "software", "it services", "it & ites"],
    "banking": ["financial services", "banks", "bank", "finance", "banking & financial", "banking and financial"],
    "finance": ["financial services", "banking", "banks", "non-banking financial", "nbfc"],
    "financial services": ["banking", "finance", "banks", "banking & financial", "banking and financial"],
    "pharma": ["pharmaceuticals", "healthcare", "pharma & healthcare", "pharma and healthcare", "drugs & pharmaceuticals"],
    "pharmaceuticals": ["pharma", "healthcare", "drugs & pharmaceuticals", "pharma & healthcare"],
    "auto": ["automobiles", "automotive", "auto ancillaries", "automobile"],
    "automobile": ["auto", "automotive", "automobiles", "auto ancillaries"],
    "automobiles": ["auto", "automotive", "automobile", "auto ancillaries"],
    "telecom": ["telecommunication", "telecommunications"],
    "telecommunication": ["telecom", "telecommunications"],
    "telecommunications": ["telecom", "telecommunication"],
    "fmcg": ["fast moving consumer goods", "consumer goods", "consumer durables"],
    "power": ["energy", "power & energy", "power and energy", "utilities"],
    "energy": ["power", "oil & gas", "power & energy", "utilities"],
    "metals": ["metal", "mining", "metals & mining", "metals and mining", "steel"],
    "metal": ["metals", "mining", "metals & mining", "steel"],
    "infrastructure": ["infra", "construction", "capital goods", "engineering"],
    "oil & gas": ["oil and gas", "petroleum", "energy"],
    "oil and gas": ["oil & gas", "petroleum", "energy"],
    "realty": ["real estate", "construction", "property"],
    "real estate": ["realty", "construction", "property"],
    "chemicals": ["specialty chemicals", "agrochemicals", "fertilisers & chemicals"],
    "cement": ["cement & construction materials", "building materials"],
}


def _clean_company_name(name: str) -> str:
    """
    Normalize company names by removing punctuation, legal entity suffixes,
    and extra whitespace to enable resilient comparison.
    """
    if not name:
        return ""
    s = name.lower()
    # Normalize & to and
    s = s.replace("&", " and ")
    # Strip common legal entity suffixes
    s = re.sub(r"\b(limited|ltd|private|pvt|corporation|corp|inc|llp|plc|co)\b\.?", " ", s)
    # Remove punctuation
    s = re.sub(r"[^\w\s]", " ", s)
    # Collapse whitespace
    s = re.sub(r"\s+", " ", s).strip()
    return s


class StockSectorMapper:
    """
    Maps a generated news article to existing stock and sector records using
    deterministic, read-only DB lookups against the `stocks` and `sectors`
    master tables.

    Lookup chain:
        1. stocks.Symbol   (exact, case-insensitive)  → stock_id, sector_text, stock_symbol
        2. stocks.name     (exact, case-insensitive)  → stock_id, sector_text, stock_symbol  [fallback]
        3. stocks.name     (clean/fuzzy match)        → stock_id, sector_text, stock_symbol  [fallback]
        4. text_content    (symbol/name scan in text) → stock_id, sector_text, stock_symbol  [fallback]
        5. sectors.name    (exact, case-insensitive)  → sector_id
        6. sectors.name    (synonyms / bidirectional) → sector_id                            [fallback]
        7. UPDATE news SET stock_id, sector_id, stock_symbol WHERE slug = :slug
    """

    def assign(
        self,
        symbol: str,
        company_name: str,
        news_slug: str,
        text_content: str = "",
    ) -> Tuple[Optional[int], Optional[int]]:
        """
        Find the best-matching stock and sector from existing master data and
        UPDATE the corresponding `news` row.

        Parameters
        ----------
        symbol       : NSE symbol string already stored on the ScrapedPDF record
        company_name : Company name already stored on the ScrapedPDF record
        news_slug    : Unique slug of the just-inserted `news` row
        text_content : Optional raw/extracted text or article body for fallback matching

        Returns
        -------
        (stock_id, sector_id) — both may be None when no confident match exists.

        Guarantees
        ----------
        * Never raises an exception.
        * Never inserts or modifies any stock/sector master record.
        * Always safe to call more than once (idempotent UPDATE).
        """
        try:
            # ── Feature flag ───────────────────────────────────────────────
            if settings_service:
                try:
                    if not settings_service.get_bool("stock_sector_auto_assign", True):
                        logger.debug("[STOCK-MAPPING] Feature disabled via settings — skipping")
                        return None, None
                except Exception:
                    pass  # default: enabled

            # ── Input sanitisation ─────────────────────────────────────────
            symbol = (symbol or "").strip().upper()
            company_name = (company_name or "").strip()
            news_slug = (news_slug or "").strip()
            text_content = (text_content or "").strip()

            if not news_slug:
                logger.warning("[STOCK-MAPPING] No slug provided — skipping assignment")
                return None, None

            if not symbol and not company_name and not text_content:
                logger.debug("[STOCK-MAPPING] No symbol, company_name, or text_content — skipping")
                return None, None

            logger.info(
                f"[STOCK-MAPPING] Processing article: slug={news_slug} "
                f"symbol={symbol!r} company={company_name!r}"
            )

            stock_id: Optional[int] = None
            resolved_symbol: Optional[str] = None
            sector_text: Optional[str] = None
            sector_id: Optional[int] = None

            with get_db_session() as session:

                # ── Step 1: Resolve stock_id (READ-ONLY from stocks) ───────

                if symbol:
                    # Primary: exact NSE symbol match
                    row = session.execute(
                        text(
                            "SELECT id, Sector, Symbol, name FROM stocks "
                            "WHERE Symbol = :sym AND status = 'active' "
                            "LIMIT 1"
                        ),
                        {"sym": symbol},
                    ).fetchone()
                    if row:
                        stock_id = row[0]
                        sector_text = row[1]
                        resolved_symbol = row[2]
                        logger.info(
                            f"[STOCK-MAPPING] Detected stock by symbol: "
                            f"{symbol} -> id={stock_id} symbol={resolved_symbol} sector_label={sector_text!r}"
                        )

                if stock_id is None and company_name:
                    # Fallback 1: exact company name match (case-insensitive)
                    row = session.execute(
                        text(
                            "SELECT id, Sector, Symbol, name FROM stocks "
                            "WHERE LOWER(name) = LOWER(:cname) AND status = 'active' "
                            "LIMIT 1"
                        ),
                        {"cname": company_name},
                    ).fetchone()
                    if row:
                        stock_id = row[0]
                        sector_text = row[1]
                        resolved_symbol = row[2]
                        logger.info(
                            f"[STOCK-MAPPING] Detected stock by exact company name: "
                            f"{company_name!r} -> id={stock_id} symbol={resolved_symbol} sector_label={sector_text!r}"
                        )

                if stock_id is None and company_name:
                    # Fallback 2: normalized/fuzzy company name match
                    clean_target = _clean_company_name(company_name)
                    if len(clean_target) >= 3:
                        stocks_rows = session.execute(
                            text(
                                "SELECT id, Sector, Symbol, name FROM stocks "
                                "WHERE status = 'active'"
                            )
                        ).fetchall()

                        # First pass: exact normalized match
                        for s_row in stocks_rows:
                            s_clean = _clean_company_name(s_row[3] or "")
                            if s_clean and s_clean == clean_target:
                                stock_id = s_row[0]
                                sector_text = s_row[1]
                                resolved_symbol = s_row[2]
                                logger.info(
                                    f"[STOCK-MAPPING] Detected stock by normalized company name: "
                                    f"{company_name!r} -> {s_row[3]!r} id={stock_id} symbol={resolved_symbol}"
                                )
                                break

                        # Second pass: prefix/base word match (length threshold >= 5)
                        if stock_id is None and len(clean_target) >= 5:
                            for s_row in stocks_rows:
                                s_clean = _clean_company_name(s_row[3] or "")
                                if len(s_clean) >= 5 and (
                                    s_clean.startswith(clean_target)
                                    or clean_target.startswith(s_clean)
                                ):
                                    stock_id = s_row[0]
                                    sector_text = s_row[1]
                                    resolved_symbol = s_row[2]
                                    logger.info(
                                        f"[STOCK-MAPPING] Detected stock by prefix company name: "
                                        f"{company_name!r} -> {s_row[3]!r} id={stock_id} symbol={resolved_symbol}"
                                    )
                                    break

                if stock_id is None and text_content:
                    # Fallback 3: scan text_content or news_slug for known active stocks
                    search_scope = f" {news_slug} {text_content[:4000]} "
                    stocks_rows = session.execute(
                        text(
                            "SELECT id, Sector, Symbol, name FROM stocks "
                            "WHERE status = 'active'"
                        )
                    ).fetchall()

                    matched_stocks = []
                    # Scan for symbol (length >= 3 to avoid false positives on common words)
                    for s_row in stocks_rows:
                        s_sym = (s_row[2] or "").strip()
                        if len(s_sym) >= 3 and re.search(r"\b" + re.escape(s_sym) + r"\b", search_scope, re.IGNORECASE):
                            matched_stocks.append(s_row)

                    # Scan for company name if no symbol matches were found
                    if not matched_stocks:
                        for s_row in stocks_rows:
                            s_clean = _clean_company_name(s_row[3] or "")
                            if len(s_clean) >= 5 and re.search(r"\b" + re.escape(s_clean) + r"\b", search_scope, re.IGNORECASE):
                                matched_stocks.append(s_row)

                    # Deduplicate matches by stock_id
                    unique_matches = {s_row[0]: s_row for s_row in matched_stocks}

                    if len(unique_matches) == 1:
                        # Exactly one clear match
                        s_row = next(iter(unique_matches.values()))
                        stock_id = s_row[0]
                        sector_text = s_row[1]
                        resolved_symbol = s_row[2]
                        logger.info(
                            f"[STOCK-MAPPING] Detected unique stock by text scan: "
                            f"{resolved_symbol} ({s_row[3]}) in text -> id={stock_id}"
                        )
                    elif len(unique_matches) > 1:
                        # Multiple ambiguous matches detected -> DO NOT map to avoid false stock assignment
                        matched_syms = [s_row[2] for s_row in unique_matches.values()]
                        logger.info(
                            f"[STOCK-MAPPING] Ambiguous stock match in text: found multiple stocks {matched_syms}. "
                            f"Leaving stock_id as NULL to avoid false assignment."
                        )

                if stock_id is None:
                    logger.info(
                        f"[STOCK-MAPPING] No stock match found for "
                        f"symbol={symbol!r} company={company_name!r}"
                    )

                # ── Step 2: Resolve sector_id (READ-ONLY from sectors) ─────

                if sector_text:
                    sector_name_clean = sector_text.strip()
                    sec_lower = sector_name_clean.lower()

                    # 1. Exact name match (case-insensitive)
                    row = session.execute(
                        text(
                            "SELECT id FROM sectors "
                            "WHERE LOWER(name) = LOWER(:sname) AND status = 'active' "
                            "LIMIT 1"
                        ),
                        {"sname": sector_name_clean},
                    ).fetchone()
                    if row:
                        sector_id = row[0]
                        logger.info(
                            f"[STOCK-MAPPING] Detected sector (exact): "
                            f"{sector_name_clean!r} -> id={sector_id}"
                        )

                    # 2. Sector synonyms lookup
                    if sector_id is None:
                        synonyms = _SECTOR_SYNONYMS.get(sec_lower, [])
                        for syn in synonyms:
                            row = session.execute(
                                text(
                                    "SELECT id FROM sectors "
                                    "WHERE LOWER(name) = LOWER(:syn) AND status = 'active' "
                                    "LIMIT 1"
                                ),
                                {"syn": syn},
                            ).fetchone()
                            if row:
                                sector_id = row[0]
                                logger.info(
                                    f"[STOCK-MAPPING] Detected sector (synonym): "
                                    f"{sector_name_clean!r} ({syn}) -> id={sector_id}"
                                )
                                break

                    # 3. Bidirectional prefix / LIKE match
                    if sector_id is None:
                        prefix = sector_name_clean[:25]
                        row = session.execute(
                            text(
                                "SELECT id FROM sectors "
                                "WHERE (LOWER(name) LIKE CONCAT(LOWER(:prefix), '%') "
                                "   OR LOWER(:sname) LIKE CONCAT(LOWER(name), '%')) "
                                "AND status = 'active' "
                                "LIMIT 1"
                            ),
                            {"prefix": prefix, "sname": sec_lower},
                        ).fetchone()
                        if row:
                            sector_id = row[0]
                            logger.info(
                                f"[STOCK-MAPPING] Detected sector (bidirectional/prefix): "
                                f"{sector_name_clean!r} -> id={sector_id}"
                            )
                        else:
                            logger.info(
                                f"[STOCK-MAPPING] No sector match for label: "
                                f"{sector_name_clean!r}"
                            )

                # ── Step 3: UPDATE the news row (READ from stocks/sectors is done) ─

                if stock_id is not None or sector_id is not None or resolved_symbol is not None:
                    final_symbol = resolved_symbol or symbol or None
                    session.execute(
                        text(
                            """
                            UPDATE news
                               SET stock_id     = COALESCE(:stock_id,     stock_id),
                                   sector_id    = COALESCE(:sector_id,    sector_id),
                                   stock_symbol = COALESCE(:stock_symbol, stock_symbol)
                             WHERE slug = :slug
                            """
                        ),
                        {
                            "stock_id":     stock_id,
                            "sector_id":    sector_id,
                            "stock_symbol": final_symbol,
                            "slug":         news_slug,
                        },
                    )
                    logger.info(
                        f"[STOCK-MAPPING] Assignment completed — "
                        f"slug={news_slug} stock_id={stock_id} symbol={final_symbol} sector_id={sector_id}"
                    )
                else:
                    logger.info(
                        f"[STOCK-MAPPING] No assignment made (no confident match) — "
                        f"slug={news_slug}"
                    )

            return stock_id, sector_id

        except Exception as exc:
            # FAILSAFE: classification failure MUST NOT affect news storage.
            logger.warning(
                f"[STOCK-MAPPING] Classification failed for article slug={news_slug!r}: "
                f"{exc}"
            )
            logger.warning("[STOCK-MAPPING] Error logged — continuing existing news workflow")
            return None, None


# Module-level singleton — mirrors the project's existing service pattern.
stock_sector_mapper = StockSectorMapper()
