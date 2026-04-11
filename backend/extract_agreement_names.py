"""
Standalone agreement-name discovery script.

Scans PDF files, extracts the most likely agreement/document name from each
contract, and writes a JSON catalog with both per-file labels and a deduped
set of unique agreement names.

Usage:
    python tools/extract_agreement_names.py
    python tools/extract_agreement_names.py --pdf-dir pdf_files --output output/agreement_names.json
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import pdfplumber

from parser import ContractParser


TITLE_SUFFIXES = (
    "AGREEMENT",
    "LICENSE",
    "CONTRACT",
    "CONDITIONS",
)

NOISE_LINES = {
    "EXECUTION COPY",
    "FORM OF",
    "EXHIBIT",
    "SCHEDULE",
    "TABLE OF CONTENTS",
    "IN WITNESS WHEREOF",
    "WHEREAS",
    "NOW THEREFORE",
    "RECITALS",
    "TERMS AND CONDITIONS",
}

NOISE_PHRASES = (
    "certain information has been excluded",
    "confidential treatment has been requested",
    "this exhibit is hereby incorporated",
    "this statement of work is issued",
    "reference is hereby made",
    "acting on behalf",
    "is subject to",
    "all obligations under this contract",
    "term under the agreement",
    "currently effective injunctive",
    "portions of this agreement",
    "made a part of the master services agreement",
)

GENERIC_ONLY_TITLES = {
    "AGREEMENT",
    "LICENSE",
    "CONTRACT",
    "CONDITIONS",
}

TITLE_PREFIX_STRIP_RE = re.compile(
    r"^(?:EXHIBIT|ATTACHMENT|APPENDIX|SCHEDULE)\s+[A-Z0-9]+(?:\s+[A-Z0-9]+){0,2}\s+",
    re.IGNORECASE,
)

TITLE_NOISE_PREFIX_RE = re.compile(
    r"^(?:CONFIDENTIAL(?:\s+EXECUTION)?\s+VERSION|EXECUTION\s+VERSION|FINAL\s+VERSION|FORM\s+OF|THIS|THE)\s+",
    re.IGNORECASE,
)

AMENDMENT_RE = re.compile(
    r"\b(AMENDMENT\s+\d+\s+TO\s+[A-Z][A-Z0-9&/,'\-\s]{6,140})\b",
    re.IGNORECASE,
)

TITLE_RE = re.compile(
    r"\b([A-Z][A-Z0-9&/,'\-\s]{4,140}?(?:AGREEMENT|LICENSE|CONTRACT|CONDITIONS|TERM|TERMS|ORDER|SCHEDULE))\b",
    re.IGNORECASE,
)

MIXED_CASE_TITLE_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9&/,'\-\s]{4,140}?(?:Agreement|License|Contract|Conditions|Terms|Order|Schedule))\b"
)


@dataclass
class AgreementHit:
    file_name: str
    agreement_name: str
    confidence: str
    source: str


def _clean_text(text: str) -> str:
    text = text.replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pages(pdf_path: Path, max_pages: int = 2) -> list[str]:
    pages: list[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages[:max_pages]:
            text = page.extract_text() or ""
            pages.append(_clean_text(text))
    return pages


def _merge_header_lines(lines: Iterable[str]) -> list[str]:
    merged: list[str] = []
    buffer = ""

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # Merge split uppercase title lines such as:
        # "CHARTER AFFILIATE"
        # "AFFILIATION AGREEMENT"
        if re.fullmatch(r"[A-Z0-9&/,'\-\s]{4,}", stripped) and len(stripped.split()) <= 8:
            if buffer:
                buffer = f"{buffer} {stripped}"
            else:
                buffer = stripped
            continue

        if buffer:
            merged.append(buffer)
            buffer = ""
        merged.append(stripped)

    if buffer:
        merged.append(buffer)

    return merged


def _normalize_candidate(candidate: str) -> str:
    candidate = re.sub(r"\s+", " ", candidate).strip().rstrip(".,;:")
    candidate = re.sub(r"^Execution Copy\s+", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"\b\d+\s*of\s*\d+\b", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"\s+", " ", candidate).strip().rstrip(".,;:")
    return candidate


def _contains_noise_phrase(text: str) -> bool:
    lowered = text.lower()
    return any(phrase in lowered for phrase in NOISE_PHRASES)


def _canonicalize_candidate(candidate: str) -> str:
    candidate = _normalize_candidate(candidate)
    candidate = TITLE_PREFIX_STRIP_RE.sub("", candidate)
    candidate = TITLE_NOISE_PREFIX_RE.sub("", candidate)

    # If the candidate contains separator noise, prefer the final meaningful chunk.
    if re.search(r"[-–—]{3,}", candidate):
        parts = [part.strip() for part in re.split(r"\s*[-–—]{3,}\s*", candidate) if part.strip()]
        for part in reversed(parts):
            if re.search(r"(?:AGREEMENT|LICENSE|CONTRACT|CONDITIONS)$", part, re.IGNORECASE):
                candidate = part
                break
        else:
            candidate = parts[-1] if parts else candidate

    candidate = _normalize_candidate(candidate)
    candidate = re.sub(r"\s+(?:This is the First Amendment|This is the Second Amendment|This is the Third Amendment)$", "", candidate, flags=re.IGNORECASE)
    candidate = _normalize_candidate(candidate)
    return candidate


def _is_plausible_agreement_name(candidate: str) -> bool:
    if not candidate or candidate == "UNKNOWN":
        return False
    if _contains_noise_phrase(candidate):
        return False
    if len(candidate) > 150:
        return False
    if re.search(r"\d{4,}", candidate):
        return False
    if candidate.upper() in GENERIC_ONLY_TITLES:
        return False
    # Prefer specific agreement names over generic single-word labels.
    alpha_words = re.findall(r"[A-Za-z]+", candidate)
    if len(alpha_words) < 2:
        return False
    if not any(candidate.upper().endswith(sfx) for sfx in TITLE_SUFFIXES):
        return False
    # Reject obvious sentence-like boilerplate.
    if re.search(r"\b(?:has been|is subject to|acting on behalf|reference is hereby made|made a part of|requested with respect to|requested for portions of|all obligations under)\b", candidate, re.IGNORECASE):
        return False
    return True


def _looks_like_noise(line: str) -> bool:
    upper = line.upper().strip()
    if upper in NOISE_LINES:
        return True
    if re.search(r"\$\s*[\d,]+(?:\.\d{2})?", line):
        return True
    if re.search(r"\b(?:page|confidential|draft)\b", upper):
        return True
    return False


def _score_candidate(candidate: str, source: str) -> tuple[str, str]:
    """Return (normalized_label, confidence)."""
    candidate = _canonicalize_candidate(candidate)
    if not candidate:
        return "UNKNOWN", "LOW"

    if _contains_noise_phrase(candidate):
        return "UNKNOWN", "LOW"

    if AMENDMENT_RE.search(candidate):
        return _normalize_candidate(AMENDMENT_RE.search(candidate).group(1)), "HIGH"

    if _is_plausible_agreement_name(candidate):
        confidence = "HIGH" if source == "header" else "MEDIUM"
        return candidate, confidence

    return "UNKNOWN", "LOW"


def _extract_from_text_blob(text: str) -> tuple[str, str, str]:
    """Return (agreement_name, confidence, source)."""
    cleaned = _clean_text(text)
    if not cleaned:
        return "UNKNOWN", "LOW", "none"

    candidates: list[tuple[str, str]] = []

    # 1) Explicit amendment titles.
    m = AMENDMENT_RE.search(cleaned)
    if m:
        label, conf = _score_candidate(m.group(1), source="amendment-regex")
        if label != "UNKNOWN":
            return label, conf, "amendment-regex"

    # 2) High-signal title lines from the top of the document.
    lines = _merge_header_lines(cleaned.splitlines()[:40])
    for line in lines:
        if _looks_like_noise(line):
            continue

        # Prefer uppercase title lines with legal suffixes.
        m = TITLE_RE.search(line)
        if m:
            candidates.append((m.group(1), "uppercase-title-regex"))

        # Mixed-case title lines like "Master Lease Agreement".
        m = MIXED_CASE_TITLE_RE.search(line)
        if m:
            candidates.append((m.group(1), "mixed-case-title-regex"))

        # Also consider the full line after canonicalizing common boilerplate prefixes.
        candidates.append((line, "line-candidate"))

    # 3) Score all candidates and keep the best plausible title.
    best_label = "UNKNOWN"
    best_confidence = "LOW"
    best_source = "none"
    best_rank = (-1, -1, -1)

    for raw_candidate, source in candidates:
        label, conf = _score_candidate(raw_candidate, source=source)
        if label == "UNKNOWN":
            continue

        rank = (
            3 if conf == "HIGH" else 2 if conf == "MEDIUM" else 1,
            1 if source in {"uppercase-title-regex", "mixed-case-title-regex"} else 0,
            -min(len(label), 140),
        )
        if rank > best_rank:
            best_rank = rank
            best_label = label
            best_confidence = conf
            best_source = source

    if best_label != "UNKNOWN":
        return best_label, best_confidence, best_source

    # 4) Broad fallback: any line near the top that looks like a title.
    for line in lines:
        if _looks_like_noise(line):
            continue
        if len(line) > 160:
            continue
        if re.fullmatch(r"[A-Z0-9&/,'\-\s]{8,160}", line):
            label, conf = _score_candidate(line, source="fallback-uppercase")
            if label != "UNKNOWN":
                return label, conf, "fallback-uppercase"

    # 5) Last resort: use parser label extraction, which is already battle-tested.
    parser = ContractParser()
    label, confidence = parser._extract_label(cleaned[:8000])
    label, confidence = _score_candidate(label, source="parser-fallback")
    if label != "UNKNOWN":
        return label, confidence, "parser-fallback"

    return "UNKNOWN", "LOW", "none"


def extract_agreement_name(pdf_path: Path) -> AgreementHit:
    pages = _extract_pages(pdf_path, max_pages=2)
    header_blob = "\n".join(pages[:2])
    agreement_name, confidence, source = _extract_from_text_blob(header_blob)
    return AgreementHit(
        file_name=pdf_path.name,
        agreement_name=agreement_name,
        confidence=confidence,
        source=source,
    )


def build_catalog(pdf_dir: Path) -> dict:
    pdf_paths = sorted(pdf_dir.glob("*.pdf"))
    hits = [extract_agreement_name(pdf_path) for pdf_path in pdf_paths]

    unique_names = sorted({hit.agreement_name for hit in hits if hit.agreement_name != "UNKNOWN"})

    return {
        "pdf_dir": str(pdf_dir),
        "total_files": len(pdf_paths),
        "unique_agreement_names": unique_names,
        "unique_agreement_names_count": len(unique_names),
        "files": [hit.__dict__ for hit in hits],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Extract agreement names from PDF contracts")
    ap.add_argument("--pdf-dir", default="pdf_files", help="Directory containing PDF files")
    ap.add_argument("--output", default="output/agreement_names.json", help="Output JSON path")
    args = ap.parse_args()

    pdf_dir = Path(args.pdf_dir)
    if not pdf_dir.exists():
        raise SystemExit(f"PDF directory not found: {pdf_dir}")

    catalog = build_catalog(pdf_dir)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(catalog, indent=2), encoding="utf-8")

    print(f"Processed {catalog['total_files']} PDF files")
    print(f"Unique agreement names: {catalog['unique_agreement_names_count']}")
    print(f"Saved catalog to {output_path}")

    for name in catalog["unique_agreement_names"][:20]:
        print(f"- {name}")


if __name__ == "__main__":
    main()
