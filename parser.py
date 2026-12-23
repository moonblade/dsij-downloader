#!/usr/bin/env python3
"""
DSIJ PDF Digest Parser
======================
Keyword/content-based parser that extracts the investment-relevant pages from
a DSIJ issue PDF and produces a cut-down digest PDF.

INCLUDE sections:
  - Choice Scrip intro + stock page (P10/P11 or P10/P12 depending on issue)
  - Low Priced Scrip stock page (identified by "P R I C E D  S C R I P" label)
  - Stock Recommendations / Analysis pages (multi-page company analysis with
    "STOCK RECOMMENDATIONS" section header, 1-year horizon)
  - Technicals page (Nifty technical analysis with RSI/support/DMA)
  - Kerbside (editorial investment column)
  - Special Supplement sector pages (annual Top-1000 supplement)

EXCLUDE sections:
  - Blank / near-blank pages (< 60 chars)
  - Subscriber watermark pages ("This is personal copy of subscriber")
  - Masthead / editorial staff page
  - TOC page
  - Hot Chips / 15-day scrips ("15-day investment horizon")
  - Databank (52-Week High/Low tables)
  - MF section pages ("MF  Page")
  - Spotlight advertorials
  - Company notices / board resolution / financial result announcements
  - Editor's column after Kerbside (Shashikant Singh)
"""

import logging
import sys
from pathlib import Path

try:
    import fitz  # PyMuPDF
except ImportError:
    print("ERROR: PyMuPDF not installed. Run: pip install pymupdf", file=sys.stderr)
    sys.exit(1)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Section classification
# ---------------------------------------------------------------------------

class PageClass:
    INCLUDE_CHOICE_SCRIP    = "Choice Scrip"
    INCLUDE_LOW_PRICED      = "Low Priced Scrip"
    INCLUDE_STOCK_RECO      = "Stock Recommendation"
    INCLUDE_TECHNICALS      = "Technicals"
    INCLUDE_KERBSIDE        = "Kerbside"
    INCLUDE_SPECIAL_SUPP    = "Special Supplement"
    SKIP_BLANK              = "SKIP:blank"
    SKIP_WATERMARK          = "SKIP:watermark"
    SKIP_MASTHEAD           = "SKIP:masthead"
    SKIP_TOC                = "SKIP:toc"
    SKIP_HOT_CHIPS          = "SKIP:hot_chips"
    SKIP_DATABANK           = "SKIP:databank"
    SKIP_MF                 = "SKIP:mf_section"
    SKIP_SPOTLIGHT          = "SKIP:spotlight"
    SKIP_COMPANY_NOTICE     = "SKIP:company_notice"
    SKIP_EDITOR_COL         = "SKIP:editor_column"
    SKIP_OTHER              = "SKIP:other"


def classify_page(text: str, page_idx: int = -1) -> str:
    """
    Classify a page by its text content.
    page_idx is 0-based and used only as a supplemental tiebreaker
    when keyword signals are ambiguous — never as the primary signal.
    Returns one of the PageClass constants.
    Priority: EXCLUDE checks first, then INCLUDE checks, then SKIP:other.
    """
    t = text.strip()
    tu = t.upper()
    head = t[:400]
    hu = head.upper()

    # -----------------------------------------------------------------------
    # EXCLUDE — absolute rules
    # -----------------------------------------------------------------------

    # Blank / near-blank
    if len(t) < 60:
        return PageClass.SKIP_BLANK

    # Subscriber personal copy watermark
    if "THIS IS PERSONAL COPY OF SUBSCRIBER" in tu and len(t) < 300:
        return PageClass.SKIP_WATERMARK

    # Masthead / editorial staff page
    if ("MANAGING DIRECTOR" in hu and "EXECUTIVE DIRECTOR" in hu
            and "EDITORIAL TEAM" in hu):
        return PageClass.SKIP_MASTHEAD

    # TOC page — Vol. N No. N near the top, with section page listings
    if ("VOL." in hu[:100] and "NO." in hu[:100]
            and ("CHOICE SCRIP" in tu or "KERBSIDE" in tu or "DATA BANK" in tu)):
        return PageClass.SKIP_TOC

    # MF section pages — "MF  Page" or "MF Page" anywhere
    if "MF  PAGE" in tu or "MF PAGE" in tu:
        return PageClass.SKIP_MF

    # MF Select embedded in MF zone
    if "MF SELECT" in tu and "MF" in tu[:150]:
        return PageClass.SKIP_MF

    # Investor Education (last ad pages)
    if "INVESTOR EDUCATION AND AWARENESS INITIATIVE" in tu:
        return PageClass.SKIP_OTHER

    # Spotlight advertorials
    if (t.startswith("Spotlight") or "| Spotlight |" in t[:120]
            or "Spotlight |" in t[:80] or t[:40].strip() == "Spotlight"):
        return PageClass.SKIP_SPOTLIGHT

    # Company notices / legal ads — Regd. Office with CIN or Tel.
    if "REGD. OFFICE" in tu:
        if "CIN:" in tu or "TEL.:" in tu or "BY ORDER OF THE BOARD" in tu:
            return PageClass.SKIP_COMPANY_NOTICE

    # Board resolution / financial results notices
    if ("FOR AND ON BEHALF OF THE BOARD" in tu[:200]
            or "BY ORDER OF THE BOARD" in tu[:200]):
        return PageClass.SKIP_COMPANY_NOTICE

    # Quarterly financial results pages
    if "STATEMENT OF UNAUDITED FINANCIAL RESULTS" in tu and "NOTES:" in tu:
        return PageClass.SKIP_COMPANY_NOTICE

    # Shashikant Singh editor column — appears after Kerbside
    if t.startswith("Shashikant Singh") and "Executive Editor" in t[:120]:
        return PageClass.SKIP_EDITOR_COL

    # Hot Chips — 15-day investment horizon (must come BEFORE Low Priced check)
    if "15-DAY INVESTMENT HORIZON" in tu or (
            "CARRY HIGH RISK" in tu and "15-DAY" in tu):
        return PageClass.SKIP_HOT_CHIPS

    # Databank — 52-week high/low tables
    if "52-WEEK" in hu and "HIGH/LOW" in hu and "CEQT." in hu:
        return PageClass.SKIP_DATABANK
    if "DATABANK" in hu and ("COMPANY INDEX" in hu or ("TICKER" in hu and "NSE" in hu)):
        return PageClass.SKIP_DATABANK

    # Named editorial sections that are NOT stock recommendations —
    # these start new sections and should NOT be swept in via continuation.
    # Roll of Honour = banking awards; Trackpad = news briefs;
    # Jayesh Dadia = Tax Column.
    if "ROLL OF HONOUR" in tu[:200]:
        return PageClass.SKIP_OTHER
    if t.startswith("Jayesh Dadia") or "JAYESH DADIA" in tu[:100]:
        return PageClass.SKIP_OTHER
    if "TRACKPAD" in tu[:200] and "BSE CODE:" not in tu[:600]:
        return PageClass.SKIP_OTHER
    # Special Report / Cover Story pages that are general market analysis
    # (not stock-specific recommendations). These follow the reco section
    # in some issues and would otherwise be swept in via continuation.
    # We identify them by: running header has "Special Report" or "Cover Story"
    # in the FIRST 50 chars (the PDF running header) WITHOUT a BSE Code sidebar.
    if ("SPECIAL REPORT" in tu[:150] or "COVER STORY" in tu[:150]):
        if "STOCK RECOMMENDATIONS" not in tu and "BSE CODE:" not in tu[:700]:
            return PageClass.SKIP_OTHER

    # -----------------------------------------------------------------------
    # INCLUDE checks
    # -----------------------------------------------------------------------

    # Choice Scrip / Low Priced Scrip stock page
    # Both have "Monthly Stock Market Returns" in the financial table sidebar.
    # Low Priced Scrip additionally has the "P R I C E D  S C R I P" section label.
    # Must check before "CHOICE SCRIP" text check below.
    if "MONTHLY STOCK MARKET RETURNS" in tu:
        if "P R I C E D  S C R I P" in tu or "LOW PRICED" in tu:
            return PageClass.INCLUDE_LOW_PRICED
        return PageClass.INCLUDE_CHOICE_SCRIP

    # Choice Scrip intro text — editorial analysis page (P10 in most issues).
    # Has "Choice Scrip" in body text; no financial table header.
    if "CHOICE SCRIP" in tu and "MANAGING DIRECTOR" not in hu:
        return PageClass.INCLUDE_CHOICE_SCRIP

    # Stock Recommendations (1-year horizon company analysis)
    # First page has "STOCK RECOMMENDATIONS" section header (~2700+ chars in).
    # Continuation pages are caught by second-pass propagation below.
    if "STOCK RECOMMENDATIONS" in tu and "15-DAY" not in tu:
        return PageClass.INCLUDE_STOCK_RECO

    # Also catch reco pages where BSE Code sidebar appears near top
    # (some issues embed the financial table in the analysis text itself,
    # e.g. Nov-16 issue where BSE Code appears within first 700 chars).
    if ("BSE CODE:" in tu[:700] and "CMP:" in tu[:700]
            and "MONTHLY STOCK MARKET RETURNS" not in tu
            and "KERBSIDE" not in tu[:200]
            and "P R I C E D  S C R I P" not in tu
            and "15-DAY" not in tu):
        return PageClass.INCLUDE_STOCK_RECO

    # Technicals page — dedicated Nifty chart analysis column.
    # Two complementary signals (either suffices):
    #   1. NIFTY in headline (first 300 chars) + 1 hard technical indicator
    #   2. Chart-dense page: NIFTY 4+ times + SUPPORT 2+ times + 1 indicator
    # Page-position guard (idx 8-20): Technicals column is always P9-P21.
    # This prevents Cover Story Nifty charts (P22+) and Market Watch (P8) from matching.
    tech_indicators = sum([
        "RSI" in tu,
        "MOVING AVERAGE" in tu,
        "DMA" in tu,
        "BOLLINGER" in tu,
        "RESISTANCE ZONE" in tu,
        "SUPPORT ZONE" in tu,
        "EMA" in tu,
        "CANDLESTICK" in tu,
        "STOCHASTIC" in tu,
    ])
    nifty_count = tu.count("NIFTY")
    support_count = tu.count("SUPPORT")
    # Headline signal: NIFTY starts a line in first 300 chars (e.g. "Nifty Slides...",
    # "Can Nifty Extend..."). Mid-sentence mentions like "outperforming the Nifty 50"
    # don't qualify.
    nifty_headline_lines = [ln.strip() for ln in t[:300].split("\n")
                            if ln.strip().upper().startswith("NIFTY")
                            or ln.strip().upper().startswith("CAN NIFTY")
                            or ln.strip().upper().startswith("IS THE NIFTY")]
    is_technical_headline = bool(nifty_headline_lines) and support_count >= 1 and tech_indicators >= 1
    is_technical_dense   = nifty_count >= 4 and support_count >= 2 and tech_indicators >= 1
    if (is_technical_headline or is_technical_dense):
        if "BSE CODE:" not in tu[:600] and "KERBSIDE" not in tu[:200]:
            if page_idx < 0 or (8 <= page_idx <= 20):
                return PageClass.INCLUDE_TECHNICALS

    # Kerbside — section header appears in first 200 chars
    if "KERBSIDE" in tu[:200]:
        return PageClass.INCLUDE_KERBSIDE

    # Special Supplement sector pages
    # Intro page has spaced-out header; subsequent pages have running header.
    if "S P E C I A L  S U P P L E M E N T" in tu[:300]:
        return PageClass.INCLUDE_SPECIAL_SUPP
    if ("SPECIAL SUPPLEMENT" in tu[:120] or "| SPECIAL SUPPLEMENT |" in tu[:120]
            or "SPECIAL SUPPLEMENT |" in tu[:80]):
        if "MF" not in tu[:100]:
            return PageClass.INCLUDE_SPECIAL_SUPP

    return PageClass.SKIP_OTHER


# ---------------------------------------------------------------------------
# Multi-page span: Stock Reco / Technicals continue across pages
# ---------------------------------------------------------------------------

INCLUDE_CLASSES = {
    PageClass.INCLUDE_CHOICE_SCRIP,
    PageClass.INCLUDE_LOW_PRICED,
    PageClass.INCLUDE_STOCK_RECO,
    PageClass.INCLUDE_TECHNICALS,
    PageClass.INCLUDE_KERBSIDE,
    PageClass.INCLUDE_SPECIAL_SUPP,
}

# Classes that positively start a NEW section (stop reco continuation)
SECTION_BREAKERS = {
    PageClass.INCLUDE_CHOICE_SCRIP,
    PageClass.INCLUDE_LOW_PRICED,
    PageClass.INCLUDE_KERBSIDE,
    PageClass.INCLUDE_SPECIAL_SUPP,
    PageClass.SKIP_HOT_CHIPS,
    PageClass.SKIP_DATABANK,
    PageClass.SKIP_MF,
    PageClass.SKIP_EDITOR_COL,
    PageClass.SKIP_SPOTLIGHT,
    PageClass.SKIP_COMPANY_NOTICE,
}


def classify_all_pages(doc: fitz.Document) -> list:
    """
    Returns list of (page_index, text, classification) for all pages.
    Applies continuation logic: SKIP:other pages that follow a Stock Reco or
    Technicals page (and are not a section breaker) are promoted to INCLUDE.
    """
    results = []
    for i in range(doc.page_count):
        t = doc[i].get_text("text").strip()
        cls = classify_page(t, page_idx=i)
        results.append((i, t, cls))

    # Second pass: propagate Stock Reco section across continuation pages.
    # A SKIP:other page is promoted to INCLUDE only if:
    #   1. The previous non-blank page was INCLUDE_STOCK_RECO or INCLUDE_TECHNICALS
    #   2. The page itself doesn't start a named section (checked by is_section_start)
    final = list(results)
    for idx in range(1, len(final)):
        i, t, cls = final[idx]
        if cls != PageClass.SKIP_OTHER:
            continue
        if _is_named_section_start(t):
            continue  # don't promote — it starts a new section

        # Look back (skipping blanks) to find last meaningful classification
        for back in range(idx - 1, max(idx - 6, -1), -1):
            _, _, back_cls = final[back]
            if back_cls == PageClass.SKIP_BLANK:
                continue
            if back_cls in (PageClass.INCLUDE_STOCK_RECO,
                            PageClass.INCLUDE_TECHNICALS):
                final[idx] = (i, t, PageClass.INCLUDE_STOCK_RECO)
            break

    return final


def _is_named_section_start(text: str) -> bool:
    """
    Returns True if this page clearly starts a named editorial section
    that is NOT a stock recommendation (so it shouldn't be swept in
    by the continuation propagation pass).

    The running header occupies the first ~65 chars on even pages
    (DALAL STREET... | NN | dsij.in |) and similar on odd pages.
    Section labels therefore appear in the first ~150 chars.
    """
    tu = text.upper()
    # Special Report / Cover Story running header label — appears within
    # first 150 chars (after the standard date/page running header).
    # Exclude pages that ARE stock recommendations (have BSE Code sidebar).
    if "SPECIAL REPORT" in tu[:150] or "COVER STORY" in tu[:150]:
        if "STOCK RECOMMENDATIONS" not in tu and "BSE CODE:" not in tu[:700]:
            return True
    # Roll of Honour = banking/industry awards section
    if "ROLL OF HONOUR" in tu[:200]:
        return True
    # Trackpad = short news briefs (no BSE Code rec)
    if "TRACKPAD" in tu[:200] and "BSE CODE:" not in tu[:600]:
        return True
    # Tax Column
    if text.startswith("Jayesh Dadia") or "JAYESH DADIA" in tu[:100]:
        return True
    return False


# ---------------------------------------------------------------------------
# PDF generation
# ---------------------------------------------------------------------------

def build_digest(input_pdf: Path, output_pdf: Path,
                 verbose: bool = False) -> dict:
    """
    Parse input_pdf, extract digest pages, write to output_pdf.
    Returns a summary dict: {section: [page_numbers]}.
    """
    doc = fitz.open(str(input_pdf))
    classified = classify_all_pages(doc)

    include_pages = []  # list of (page_index, section_label)
    summary = {}

    for page_idx, text, cls in classified:
        if cls in INCLUDE_CLASSES:
            include_pages.append((page_idx, cls))
            summary.setdefault(cls, []).append(page_idx + 1)
            if verbose:
                brief = text[:100].replace("\n", " ")
                logger.info("  INCLUDE P%02d [%s]: %s", page_idx + 1, cls, brief)
        else:
            if verbose:
                brief = text[:80].replace("\n", " ") if text else ""
                logger.debug("  skip    P%02d [%s]: %s", page_idx + 1, cls, brief)

    if not include_pages:
        logger.warning("No pages matched include criteria for %s", input_pdf.name)
        return summary

    # Build output PDF
    out = fitz.open()
    for page_idx, cls in include_pages:
        out.insert_pdf(doc, from_page=page_idx, to_page=page_idx)
    out.save(str(output_pdf), garbage=4, deflate=True)
    out.close()
    doc.close()

    logger.info("Digest: %d pages → %s", len(include_pages), output_pdf.name)
    return summary


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Extract digest pages from a DSIJ PDF issue.")
    parser.add_argument("input", help="Input DSIJ PDF file")
    parser.add_argument("-o", "--output",
                        help="Output digest PDF (default: <input>-digest.pdf)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Show page-by-page classification")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s")

    input_pdf = Path(args.input)
    if not input_pdf.exists():
        logger.error("File not found: %s", input_pdf)
        sys.exit(1)

    output_pdf = Path(args.output) if args.output else \
        input_pdf.with_name(input_pdf.stem + "-digest.pdf")

    logger.info("Parsing: %s", input_pdf.name)
    summary = build_digest(input_pdf, output_pdf, verbose=args.verbose)

    if summary:
        logger.info("--- Digest sections ---")
        for section, pages in sorted(summary.items()):
            logger.info("  %-30s pages: %s", section, pages)
        logger.info("Written: %s", output_pdf)
    else:
        logger.warning("No digest output generated.")
        sys.exit(1)


if __name__ == "__main__":
    main()
