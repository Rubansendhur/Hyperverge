"""
contract_intelligence/scorer.py  —  Section Importance Scoring (Zero LLM cost)

Four signals combined into a 0-1.0 importance score per section.
Only HIGH-scoring sections are sent to the LLM extractor.
"""

import re
from dataclasses import dataclass
from typing import List, Tuple

from parser import SectionChunk


# ── Signal 1: Title keyword map ───────────────────────────────────────────────
# Maps regex patterns on section titles → importance score (0-1.0)
# Ordered by priority (first match wins)

TITLE_IMPORTANCE_MAP: List[Tuple[str, float]] = [
    # Canonical high-value clauses
    (r'governing\s*law|applicable\s*law|choice\s*of\s*law',        1.0),
    (r'construction\b',                                             0.85),  # indirect governing law
    (r'indemni(fy|fication|ties)',                                  1.0),
    (r'audit\s*rights?|right\s*to\s*audit|inspection\s*rights?',   1.0),
    (r'audit\b',                                                     0.9),
    (r'non.compet\w+',                                              1.0),
    (r'non.solicit\w+',                                             1.0),
    (r'liability\s*cap|limitation\s*of\s*liability|limit.*liab',    1.0),
    (r'liability\b',                                                0.85),
    # Structured fields
    (r'the\s+offering|retention\s+of\s+agent|appointment|scope\s+of\s+agency|duties\s+of\s+agent|equipment\s+orders', 0.85),
    (r'economic\s+terms|compensation|fee\s+structure|proceeds|payment\s+of\s+purchase\s+price', 0.85),
    (r'payment\s*terms?|fees?\b|remuneration',        0.95),
    (r'termination|term\s+and\s+termination',                      0.90),
    (r'^\s*term\s*$',                                               0.80),
    (r'payments?\s+due\s+shall',                                    0.90),  # section 3.5.x payment-due headers
    (r'notice\s*period|notices?\b',                                0.85),
    (r'jurisdiction|venue|dispute\s*resolution|arbitration',        0.90),
    (r'warrant(y|ies)|representations?\s*and\s*warrant',           0.80),
    (r'confidential(ity)?|proprietary\s*information',              0.80),
    (r'intellectual\s*property|ip\s*ownership|ownership',          0.80),
    (r'assignment\b',                                               0.65),
    (r'force\s*majeure',                                            0.60),
    (r'amendment|modification',                                     0.55),
    # Low-value boilerplate
    (r'definitions?|interpretation',                               0.15),
    (r'recitals?|whereas\b|background',                            0.05),
    (r'miscellaneous|general\s*provisions?',                       0.40),  # raised: body may contain governing law
    (r'execution|signature|counterpart',                           0.05),
    (r'exhibit|schedule|annex',                                    0.05),
    (r'table\s*of\s*contents',                                     0.02),
]

# ── Signal 3: Content keyword density ────────────────────────────────────────
# Legal trigger phrases inside section body text

DENSITY_KEYWORDS = [
    # Governing law / jurisdiction
    "governed by", "laws of the state", "laws of the state of",
    "jurisdiction", "courts of",
    # Indemnification
    "indemnify", "hold harmless", "defend and indemnify",
    "indemnification obligations",
    # Liability
    "shall not exceed", "aggregate liability", "in no event",
    "consequential damages", "limitation of liability",
    # Audit
    "audit", "inspect", "right to examine", "books and records",
    "verify", "quarterly report",
    # Payment
    "payment due", "invoice", "net 30", "net 45", "per annum",
    "interest rate", "late payment",
    "within 30 days", "within 45 days", "within 60 days", "within 90 days",
    "due and payable", "days from invoice", "days of invoice",
    "payments due", "payment schedule", "remit payment",
    "days of the close", "close of each calendar quarter", "calendar quarter",
    # Contract term / duration
    "perpetuity", "remain in force", "continues in effect",
    "shall continue until", "initial term",
    # Non-compete / non-solicit
    "shall not compete", "shall not solicit", "competing business",
    "restricted period",
    # Termination / notice
    "written notice", "days notice", "days' notice",
    "material breach", "cure period",
    # Arbitration / disputes
    "arbitration", "arbitrator", "binding arbitration",
    "dispute resolution",
]

FORCE_INCLUDE_PHRASES = {
    "governing_law": [
        "governed by",
        "laws of the state of",
        "law of the federal republic",
        "place of jurisdiction",
        "jurisdiction for all claims",
        "law of england",
        "courts of",
        "applicable law and jurisdiction",
    ],
    "jurisdiction": [
        "place of jurisdiction",
        "jurisdiction for all claims",
        "courts of",
    ],
    "indemnification": [
        "hold harmless",
        "duty to defend",
    ],
    "liability_cap": [
        "shall not exceed",
        "aggregate liability",
    ],
    "audit_rights": [
        "audit",
        "right to conduct an audit",
        "right to inspect",
        "books and records",
    ],
    "payment_terms": [
        "royalty rate",
        "commission",
    ],
}

LATE_DOCUMENT_FIELDS = {"governing_law", "jurisdiction", "termination", "termination_notice"}
LATE_SECTION_TITLE_HINTS = [
    "governing law", "jurisdiction", "construction", "miscellaneous", "general provisions", "termination",
    "final provisions", "general terms",
]


@dataclass
class ScoredSection:
    section: SectionChunk
    importance_score: float
    title_score: float
    density_score: float
    length_score: float
    position_score: float
    tier: str           # HIGH / MEDIUM / LOW
    matched_fields: List[str]   # which canonical fields this likely maps to


# ── Individual signal scorers ─────────────────────────────────────────────────

def _title_score(raw_title: str, enriched_title: str = "") -> Tuple[float, List[str]]:
    """Score based on section title keyword match. Returns (score, matched_fields).
    
    If enriched_title is provided (e.g., "ARTICLE III TERMINATION > Section 3.01"),
    it's used for keyword matching to inherit parent context.
    """
    # Combine enriched_title (for context) with raw_title for matching
    combined = f"{enriched_title} {raw_title}".lower() if enriched_title else raw_title.lower()
    matched = []

    for pattern, score in TITLE_IMPORTANCE_MAP:
        if re.search(pattern, combined):
            # Map pattern to canonical field name
            field = _pattern_to_field(pattern)
            matched.append(field)
            return score, matched     # first match wins

    return 0.3, []   # unknown title — moderate default


def _pattern_to_field(pattern: str) -> str:
    mapping = {
        r'governing': 'governing_law',
        r'construction': 'governing_law',
        r'applicable.*law': 'governing_law',
        r'indemni': 'indemnification',
        r'audit': 'audit_rights',
        r'non.compet': 'non_compete',
        r'non.solicit': 'non_solicitation',
        r'liab': 'liability_cap',
        r'payment|fees': 'payment_terms',
        r'economic|compensation|fee\s+structure|proceeds|payment\s+of\s+purchase': 'compensation',
        r'offering|retention|appointment|scope\s+of\s+agency|duties\s+of\s+agent|equipment\s+orders': 'agency_scope',
        r'terminat': 'termination',
        r'notice': 'notice_period',
        r'jurisdict|venue|arbitrat|dispute': 'jurisdiction',
        r'warrant': 'warranties',
        r'confident|proprietary': 'confidentiality',
        r'intellectual|ip\s': 'ip_ownership',
        r'assignment': 'assignment',
    }
    for key, field in mapping.items():
        if re.search(key, pattern, re.IGNORECASE):
            return field
    return 'other'


def _density_score(text: str) -> float:
    """Score based on density of legal trigger keywords in body text."""
    words = len(text.split())
    if words < 20:
        return 0.0

    text_lower = text.lower()
    hits = sum(1 for kw in DENSITY_KEYWORDS if kw in text_lower)

    # Normalise: 3+ hits = max score
    raw = hits / 3.0
    return min(raw, 1.0)


def _length_score(word_count: int) -> float:
    """Score based on section length — penalise stubs and extremely long mixed sections."""
    if word_count < 15:   return 0.05   # one-liner stub
    if word_count < 40:   return 0.30   # short
    if word_count < 100:  return 0.65
    if word_count < 400:  return 1.00   # ideal extraction length
    if word_count < 700:  return 0.85   # still ok
    return 0.65                          # very long — likely mixed content


def _position_score(rank: int, total: int, matched_fields: List[str], raw_title: str) -> float:
    """Score based on position in document — core terms appear in first half."""
    if total == 0:
        return 0.5

    relative = rank / total

    # Some clauses are commonly placed late in the contract; avoid penalizing them.
    title_lower = raw_title.lower()
    if (
        any(field in LATE_DOCUMENT_FIELDS for field in matched_fields)
        or any(hint in title_lower for hint in LATE_SECTION_TITLE_HINTS)
    ) and relative > 0.75:
        return 0.80

    if total <= 10:
        # Small contracts should not zero out later sections too aggressively.
        score = 1.0 - (relative * 0.9)
        return max(0.4, min(1.0, score))

    # Larger contracts can keep a stronger front-loaded decay.
    score = 1.0 - (relative * 1.3)
    return max(0.0, min(1.0, score))


# ── Main scorer ───────────────────────────────────────────────────────────────

WEIGHTS = {
    'title':    0.40,
    'density':  0.25,
    'length':   0.20,
    'position': 0.15,
}

TIER_THRESHOLDS = {
    'HIGH':   0.65,
    'MEDIUM': 0.35,
    # < 0.35 → LOW
}


def score_section(section: SectionChunk, rank: int, total: int) -> ScoredSection:
    # Use enriched_title if available, otherwise fall back to raw_title
    title_for_scoring = getattr(section, 'enriched_title', section.raw_title) or section.raw_title
    
    t_score, matched = _title_score(section.raw_title, title_for_scoring)
    d_score          = _density_score(section.text)
    l_score          = _length_score(section.word_count)
    p_score          = _position_score(rank, total, matched, section.raw_title)

    final = (
        WEIGHTS['title']    * t_score +
        WEIGHTS['density']  * d_score +
        WEIGHTS['length']   * l_score +
        WEIGHTS['position'] * p_score
    )

    # Tier assignment
    if final >= TIER_THRESHOLDS['HIGH']:
        tier = 'HIGH'
    elif final >= TIER_THRESHOLDS['MEDIUM']:
        tier = 'MEDIUM'
    else:
        tier = 'LOW'

    # Never skip potential critical text even if composite score is low.
    text_lower = section.text.lower()
    if tier == 'LOW':
        for field, phrases in FORCE_INCLUDE_PHRASES.items():
            if any(phrase in text_lower for phrase in phrases):
                tier = 'MEDIUM'
                final = max(final, TIER_THRESHOLDS['MEDIUM'])
                if field not in matched:
                    matched.append(field)
                break

    # Explicit audit clause titles should be treated as high-priority.
    title_lower = section.raw_title.lower().strip().rstrip('.:;')
    if 'audit_rights' in matched and title_lower == 'audit':
        tier = 'HIGH'
        final = max(final, TIER_THRESHOLDS['HIGH'])

    return ScoredSection(
        section=section,
        importance_score=round(final, 3),
        title_score=round(t_score, 3),
        density_score=round(d_score, 3),
        length_score=round(l_score, 3),
        position_score=round(p_score, 3),
        tier=tier,
        matched_fields=matched,
    )


def score_all_sections(sections: list) -> List[ScoredSection]:
    """Score all sections and return sorted by importance descending."""
    total   = len(sections)
    scored  = [score_section(s, rank, total) for rank, s in enumerate(sections)]
    return sorted(scored, key=lambda x: x.importance_score, reverse=True)


def get_sections_for_extraction(sections: list, include_medium: bool = True) -> List[ScoredSection]:
    """
    Return only sections worth sending to the LLM.
    HIGH always included. MEDIUM included if include_medium=True.
    """
    scored = score_all_sections(sections)
    tiers  = {'HIGH', 'MEDIUM'} if include_medium else {'HIGH'}
    return [s for s in scored if s.tier in tiers]