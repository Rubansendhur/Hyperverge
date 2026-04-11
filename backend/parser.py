"""
contract_intelligence/parser.py  —  Bronze layer ingestion
Handles all section styles found in the real dataset.
"""

import re
import json
import hashlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
import pdfplumber


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class SectionChunk:
    section_id: str
    raw_title: str
    enriched_title: str
    page_start: int
    char_start: int
    char_end: int
    text: str
    is_truncated: bool = False
    word_count: int = 0

@dataclass
class ParsedContract:
    file_name: str
    file_hash: str
    total_pages: int
    raw_agreement_label: str
    agreement_label_confidence: str
    is_amendment: bool
    has_redactions: bool
    exhibit_reference: Optional[str]
    parties_raw: list
    full_text: str
    full_text_word_count: int
    section_style: str
    sections: list
    section_count: int
    parse_warnings: list = field(default_factory=list)


# ── Constants ─────────────────────────────────────────────────────────────────

MAX_SECTION_CHARS   = 4500 
MAX_FULL_TEXT_CHARS = 150_000

AGREEMENT_TITLE_PATTERNS = [
    r'(AMENDMENT\s+\d+\s+TO\s+[A-Z][A-Z\s]+)',
    r'((?:[A-Z][A-Z\s]+?)\s+AGREEMENT)',
    r'((?:[A-Z][A-Z\s]+?)\s+LICENSE)',
    r'((?:[A-Z][A-Z\s]+?)\s+CONTRACT)',
    r'((?:[A-Z][A-Z\s]+?)\s+CONDITIONS)',
    r'(Affiliate Program\s*/\s*[A-Za-z\s]+)',
]

SECTION_PATTERNS = [
    ("SECTION_N", r'^SECTION\s+(\d+)\.\s*(.{0,80})'),
    ("SECTION_N", r'^§\s*(\d+)\s+([A-Z].{0,80})'),
    ("SECTION_N", r'^(I{1,3}V?|VI{0,3}|IX|X{1,2}I{0,3})\.\s+([A-Z].{0,60})'),
    ("ARTICLE_N", r'^ARTICLE\s+(I{1,3}V?|VI{0,3}|IX|X{1,2}I{0,3}|\d+)[\.\s]*([A-Z].{0,80})'),
    ("N_DOT_M",   r'^Section\s+(\d+\.\d+)\s+([A-Z].{0,80})'),
    ("N_DOT_M",   r'^(\d+\.\d+(?:\.\d+)?)\s+([A-Z].{0,80})'),
    ("NUMBERED",  r'^(\d+\.?\s*\([a-zA-Z]\))\s+([A-Z].{0,80})'),
    ("N_DOT_M",   r'^(\d+)\.\s+([A-Z][A-Z\s,;]{2,60})[.:]$'),
    ("N_DOT_M",   r'^(\d+)\.([A-Z][A-Z\s,;]{2,60})[.;:]$'),
    ("NUMBERED",  r'^(\d+)\.\s+([A-Z][A-Z\s]{2,50}):?$'),
    ("NUMBERED",  r'^(\d+)\.\s+([A-Z].{0,80})'),
    # Fallback: three-level subsections (e.g. 3.5.4) whose title begins lowercase.
    # Placed last so it doesn't shadow uppercase-first patterns above.
    ("N_DOT_M",   r'^(\d+\.\d+\.\d+)\s+(\S.{0,80})'),
]

# Fallback: purely ALL-CAPS headings with no numeric prefix (e.g. TERMINATION, INDEMNIFICATION)
# Only used when numbered patterns produce <3 sections.
UNNUMBERED_SECTION_PATTERN = re.compile(
    r'^([A-Z][A-Z\s\-]{4,50})$'
)
UNNUMBERED_IGNORE = {
    "FORM OF", "EXHIBIT", "SCHEDULE", "TABLE OF CONTENTS",
    "IN WITNESS WHEREOF", "WHEREAS", "NOW THEREFORE", "RECITALS",
    "TERMS AND CONDITIONS", "EXECUTION COPY", "SIGNATURE PAGE",
    "AGREED AND ACCEPTED",
}

IGNORE_LINES = {
    "FORM OF", "EXHIBIT", "SCHEDULE", "TABLE OF CONTENTS",
    "IN WITNESS WHEREOF", "WHEREAS", "NOW THEREFORE",
    "RECITALS", "TERMS AND CONDITIONS", "EXECUTION COPY",
}

PARTY_RE = re.compile(
    r'(?:by and between|between)\s+'
    r'([A-Z][\w\s,\.\(\)&-]{3,150}?)\s+'
    r'(?:and)\s+'
    r'([A-Z][\w\s,\.\(\)&-]{3,150}?)'
    r'(?:\.|\n\n)',
    re.DOTALL | re.IGNORECASE
)

CORP_SUFFIX = re.compile(
    r'\b(Inc\.?|LLC\.?|Corp\.?|S\.A\.S\.?|L\.L\.C\.?|Ltd\.?|LLP\.?|GmbH|Company)\b'
)


# ── Parser ────────────────────────────────────────────────────────────────────

class ContractParser:

    def parse(self, pdf_path: str) -> ParsedContract:
        path = Path(pdf_path)
        pages_text, full_text = self._extract_text(path)

        if not full_text.strip():
            raise ValueError(f"No text extracted from {path.name}.")

        file_hash  = hashlib.sha256(path.read_bytes()).hexdigest()
        header     = "\n".join(pages_text[:2])
        raw_label, confidence = self._extract_label(header)
        # clean "Execution Copy" prefix
        raw_label = re.sub(r'^Execution\s+Copy\s+', '', raw_label, flags=re.IGNORECASE).strip()
        sections, style, warnings = self._build_sections(pages_text, full_text)

        if len(sections) < 3 and len(pages_text) > 5:
            warnings.append(
                f"Only {len(sections)} sections detected in {len(pages_text)}-page document."
            )

        return ParsedContract(
            file_name=path.name,
            file_hash=file_hash,
            total_pages=len(pages_text),
            raw_agreement_label=raw_label,
            agreement_label_confidence=confidence,
            is_amendment=bool(re.search(r'\bAMENDMENT\b', header, re.IGNORECASE)),
            has_redactions=bool(re.search(r'\[\*{2,3}\]|\[REDACTED\]', full_text)),
            exhibit_reference=self._extract_exhibit(header),
            parties_raw=self._extract_parties(header),
            full_text=full_text[:MAX_FULL_TEXT_CHARS],
            full_text_word_count=len(full_text.split()),
            section_style=style,
            sections=sections,
            section_count=len(sections),
            parse_warnings=warnings,
        )

    def _extract_text(self, path: Path):
        """
        Extract text page by page with three enhancements:
        1. Header/footer stripping via bbox crop (top 8% and bottom 8% of page height).
        2. Table → Markdown conversion so LLMs correctly parse fee schedules and SLAs.
        3. Standard text extraction as fallback.
        """
        pages = []
        with pdfplumber.open(str(path)) as pdf:
            for page in pdf.pages:
                h = float(page.height)
                w = float(page.width)

                # ── 1. Strip header/footer bands ──────────────────────────────
                # Crop away top 8% and bottom 8% of the page to remove
                # repeating document titles and page numbers.
                try:
                    cropped = page.crop((0, h * 0.08, w, h * 0.92))
                except Exception:
                    cropped = page

                # ── 2. Extract tables as Markdown ──────────────────────────────
                table_md_blocks = []
                try:
                    for table in cropped.extract_tables():
                        if not table or not any(any(cell for cell in row) for row in table):
                            continue
                        rows = []
                        for i, row in enumerate(table):
                            cells = [str(c).strip() if c else "" for c in row]
                            rows.append("| " + " | ".join(cells) + " |")
                            if i == 0:
                                rows.append("|" + "---|" * len(cells))
                        table_md_blocks.append("\n".join(rows))
                except Exception:
                    pass

                # ── 3. Extract body text (with tables blanked to avoid duplication) ──
                try:
                    txt = cropped.extract_text(x_tolerance=3, y_tolerance=3) or ""
                except Exception:
                    txt = page.extract_text() or ""

                txt = re.sub(r'[ \t]+', ' ', txt)
                txt = re.sub(r'\n{3,}', '\n\n', txt)

                # Append any markdown tables after body text
                if table_md_blocks:
                    txt = txt + "\n\n" + "\n\n".join(table_md_blocks)

                pages.append(txt)

        return pages, "\n".join(pages)

    def _extract_label(self, header: str) -> tuple:
        # Strip exhibit/schedule prefix lines before searching
        lines = header.split('\n')
        lines = [l for l in lines if not re.match(
            r'^\s*(Exhibit|Schedule|Annex)\s*[\d\.\w]*', l, re.IGNORECASE
        )]
        header = '\n'.join(lines)
        
        merged = []
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if re.match(r'^[A-Z][A-Z\s/]{4,}$', line) and i + 1 < len(lines):
                nxt = lines[i + 1].strip()
                if re.match(r'^[A-Z][A-Z\s/]{4,}$', nxt):
                    merged.append(line + ' ' + nxt)
                    i += 2
                    continue
            merged.append(line)
            i += 1

        search_text = '\n'.join(merged[:40])

        for pattern in AGREEMENT_TITLE_PATTERNS:
            m = re.search(pattern, search_text, re.IGNORECASE)
            if m:
                label      = re.sub(r'\s+', ' ', m.group(1)).strip()
                confidence = "HIGH" if m.start() < 400 else "MEDIUM"
                return label, confidence

        for line in merged[:30]:
            if (re.match(r'^[A-Z][A-Z\s]{8,60}$', line)
                    and len(line.split()) >= 2
                    and line.strip() not in IGNORE_LINES):
                return line.strip(), "LOW"

        return "UNKNOWN", "LOW"

    def _extract_exhibit(self, header: str) -> Optional[str]:
        m = re.search(r'(Exhibit\s+[\d\.]+[A-Za-z]?)', header, re.IGNORECASE)
        return m.group(1).strip() if m else None

    def _extract_parties(self, header: str) -> list:
        flat = re.sub(r'\n', ' ', header[:1500])
        flat = re.sub(r'\s+', ' ', flat)

        m = PARTY_RE.search(flat)
        if m:
            p1, p2 = m.group(1).strip().rstrip(','), m.group(2).strip().rstrip(',')
            if len(p1) < 90 and len(p2) < 90 and len(p1) > 3 and len(p2) > 3:
                trim = r'\s+(through|having|with its|a corporation|organized|LLC|Inc\.).*'
                p1 = re.sub(trim, '', p1, flags=re.IGNORECASE).strip()
                p2 = re.sub(trim, '', p2, flags=re.IGNORECASE).strip()
                return [p1, p2]

        parties, seen = [], set()
        for line in header.split('\n'):
            line = line.strip()
            if not CORP_SUFFIX.search(line):
                continue
            if len(line) > 100 or len(line) < 5:
                continue
            if re.search(r'\d{4,}|\b(Street|Avenue|Blvd|Drive|Road|Suite|Floor)\b', line, re.I):
                continue
            name = re.sub(r'\s+(a corporation|organized|existing|having|with its).*', '', line, flags=re.I)
            name = re.sub(r'[\u201c\u201d"\(\)]+', '', name).strip().rstrip(',.')
            if name and name not in seen and len(name) > 3:
                seen.add(name)
                parties.append(name)
            if len(parties) >= 2:
                break
        return parties

    def _build_sections(self, pages_text: list, full_text: str):
        warnings, raw_hits, detected_styles = [], [], []
        char_cursor = 0
        current_article_title = None
        pending_article_num = None

        for page_num, page_text in enumerate(pages_text):
            for line in page_text.split('\n'):
                stripped = line.strip()
                
                # Skip empty lines and lines shorter than 4 chars
                if len(stripped) < 4:
                    char_cursor += len(line) + 1
                    continue

                # Check if this line is an ARTICLE heading (just the number/roman numeral)
                # Do this BEFORE IGNORE_LINES check so we can set pending_article_num
                article_match = re.match(r'^ARTICLE\s+(I{1,3}V?|VI{0,3}|IX|X{1,2}I{0,3}|\d+)\s*$', stripped, re.IGNORECASE)
                if article_match:
                    pending_article_num = article_match.group(1)
                    char_cursor += len(line) + 1
                    continue

                # If previous line was ARTICLE N, this line is its title
                # Do this BEFORE IGNORE_LINES check so we capture the title even if it's in IGNORE_LINES
                if pending_article_num and re.match(r'^[A-Z][A-Z\s]{2,40}$', stripped):
                    current_article_title = f"ARTICLE {pending_article_num} {stripped}"
                    pending_article_num = None
                    char_cursor += len(line) + 1
                    continue

                # Skip lines in IGNORE_LINES (now safe since article titles were already captured above)
                if stripped.upper() in IGNORE_LINES:
                    char_cursor += len(line) + 1
                    continue

                # Skip lines with dollar amounts (table rows in structured data)
                if re.search(r'\$[\d,]+', stripped):
                    char_cursor += len(line) + 1
                    continue

                # Reset article context if we had pending_article_num and didn't match a title
                if pending_article_num:
                    pending_article_num = None

                # Try to match against SECTION_PATTERNS
                for style, pattern in SECTION_PATTERNS:
                    m = re.match(pattern, stripped, re.IGNORECASE)
                    if m:
                        sec_id = m.group(1).strip()
                        sec_id = re.sub(r'\s+', '', sec_id)
                        raw_title = (m.group(2).strip() if len(m.groups()) > 1 else stripped).rstrip('.,;:')
                        
                        # Skip duplicate sections on same page
                        if raw_hits and raw_hits[-1][2] == sec_id and raw_hits[-1][1] == page_num:
                            break

                        # Enrich title with article context if available
                        if current_article_title and style in ("N_DOT_M", "NUMBERED"):
                            enriched_title = f"{current_article_title} > {raw_title}"
                        else:
                            enriched_title = raw_title

                        raw_hits.append((char_cursor, page_num + 1, sec_id, raw_title, enriched_title, style))
                        detected_styles.append(style)
                        break

                char_cursor += len(line) + 1

        style = Counter(detected_styles).most_common(1)[0][0] if detected_styles else "UNKNOWN"

        # ── Fallback: unnumbered ALL-CAPS section detection ─────────────────────
        # For contracts that use bold all-caps headings without numeric IDs
        # (e.g. "TERMINATION", "INDEMNIFICATION"). Only activate when few sections detected.
        if len(raw_hits) < 3:
            warnings.append("Fewer than 3 numbered sections found — activating unnumbered ALL-CAPS fallback.")
            char_cursor = 0
            synthetic_id = 0
            raw_hits = []
            detected_styles = []
            for page_num, page_text in enumerate(pages_text):
                for line in page_text.split('\n'):
                    stripped = line.strip()
                    if len(stripped) < 5 or len(stripped) > 60:
                        char_cursor += len(line) + 1
                        continue
                    upper = stripped.upper()
                    if upper in UNNUMBERED_IGNORE:
                        char_cursor += len(line) + 1
                        continue
                    if UNNUMBERED_SECTION_PATTERN.match(stripped):
                        synthetic_id += 1
                        raw_hits.append((char_cursor, page_num + 1, str(synthetic_id), stripped, stripped, "CAPS"))
                        detected_styles.append("CAPS")
                    char_cursor += len(line) + 1
            style = "CAPS" if raw_hits else "UNKNOWN"

        if not raw_hits:
            warnings.append("No section headers detected — contract may be unstructured")
            return [], style, warnings

        sections = []
        for i, (char_pos, page_num, sec_id, raw_title, enriched_title, _) in enumerate(raw_hits):
            char_end  = raw_hits[i + 1][0] if i + 1 < len(raw_hits) else len(full_text)
            text      = full_text[char_pos:char_end].strip()
            truncated = len(text) > MAX_SECTION_CHARS
            sections.append(SectionChunk(
                section_id=sec_id,
                raw_title=raw_title,
                enriched_title=enriched_title,
                page_start=page_num,
                char_start=char_pos,
                char_end=char_end,
                text=text[:MAX_SECTION_CHARS],
                is_truncated=truncated,
                word_count=len(text.split()),
            ))

        return sections, style, warnings