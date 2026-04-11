"""
contract_intelligence/extractor.py  —  Silver layer orchestration pipeline
Calls cleanly decoupled agent modules to form the advanced inference lifecycle
"""

from parser import ParsedContract
from scorer import score_all_sections
from schema_registry import detect_contract_type, get_dynamic_schema, COMMON_CLAUSE_SCHEMA

from agents.agent_mapper import map_sections_to_fields
from agents.agent_extractor import extract_fields_from_sections
from agents.agent_validator import run_validator_agent, CRITICAL_FIELDS_RESCUE
from agents.agent_repair import run_repair_agent

CONFIDENCE_THRESHOLD = 0.5
RELAXED_CONFIDENCE_FIELDS = {
    "governing_law", "governing_law_state", "payment_terms", "audit_rights",
    "commission_rate", "agency_scope", "compensation", "territory", "pricing_terms",
    "royalty_rate", "sublicensing", "ip_ownership", "deliverables", "development_scope",
    "milestone_payments", "franchise_fee", "revenue_share", "product_scope", "loan_amount",
    "interest_rate", "service_levels", "uptime_guarantee", "service_scope", "venture_scope",
    "ownership_split", "profit_sharing"
}
RELAXED_CONFIDENCE_THRESHOLD = 0.35

CRITICAL_TITLE_KEYWORDS = [
    "governing law", "construction", "audit", "payment", "fee", "notice", "termination",
]
CRITICAL_TEXT_PHRASES = [
    "governed by", "laws of the state of", "payment", "net 30", "net 45", "interest",
    "audit", "books and records",
]


# Fields in COMMON_CLAUSE_SCHEMA that are BOOLEAN clauses (PRESENT/ABSENT/REDACTED).
# String fields like governing_law_state and jurisdiction are NOT in this set.
_BOOLEAN_CLAUSE_FIELDS = {
    "governing_law", "indemnification", "audit_rights",
    "non_compete", "non_solicitation", "confidentiality",
    "liability_cap",
}


def _is_boolean_clause(field: str) -> bool:
    """True if this field expects PRESENT/ABSENT/REDACTED as its value."""
    return (
        field in _BOOLEAN_CLAUSE_FIELDS
        or field.endswith("_clause")
        or field.endswith("_rights")
        or "exclusivity" in field
    )


def _field_coverage(extracted: dict, canonical_fields: list[str]) -> tuple[list[str], list[str]]:
    """Return (included_fields, missing_fields) across canonical fields.

    Two distinct paths:
    - Boolean clause fields (PRESENT/ABSENT/REDACTED): included only when PRESENT or REDACTED.
    - String/list fields (e.g. governing_law_state, jurisdiction, payment_terms):
      included when non-empty/non-null.
    """
    included = []
    missing  = []

    for field in canonical_fields:
        if field == "extraction_warnings":
            included.append(field)
            continue
            
        value = extracted.get(field)

        if _is_boolean_clause(field):
            # Boolean clause: valid only when explicitly PRESENT or REDACTED.
            status = str(value).strip().upper() if value is not None else ""
            if status in {"PRESENT", "REDACTED"}:
                included.append(field)
            else:
                missing.append(field)
            continue

        # String / structured field — just needs a non-empty, non-null value.
        if value is None:
            missing.append(field)
            continue
        if isinstance(value, str) and not value.strip():
            missing.append(field)
            continue
        if isinstance(value, str) and value.strip().upper() in {"NULL", "ABSENT", "NONE", "UNKNOWN"}:
            missing.append(field)
            continue
        if isinstance(value, list) and len(value) == 0:
            missing.append(field)
            continue

        included.append(field)

    return included, missing


# ==============================================================================
# MAIN PIPELINE ORCHESTRATOR
# ==============================================================================

def extract_contract(contract: ParsedContract) -> dict:
    """
    Full extraction pipeline for one contract.
    Returns structured JSON with all fields via sequential agent composition.
    """
    print(f"  [extractor] Scoring {contract.section_count} sections...")
    
    type_id = detect_contract_type(contract.raw_agreement_label)
    schema_str, canonical_fields = get_dynamic_schema(type_id)
    valid_fields = set(canonical_fields)
    
    print(f"  [extractor] Detected contract type: {type_id}. Found {len(canonical_fields)} canonical fields.")
    
    scored = score_all_sections(contract.sections)

    high_medium = [s for s in scored if s.tier in ('HIGH', 'MEDIUM')]
    high_only   = [s for s in scored if s.tier == 'HIGH']
    critical_low = [
        s for s in scored if s.tier == 'LOW' and (
            any(k in s.section.raw_title.lower() for k in CRITICAL_TITLE_KEYWORDS)
            or any(p in s.section.text.lower() for p in CRITICAL_TEXT_PHRASES)
        )
    ]
    extraction_candidates = high_medium + [
        s for s in critical_low
        if str(s.section.section_id) not in {str(x.section.section_id) for x in high_medium}
    ]
    low_count   = len(scored) - len(high_medium)

    print(f"  [extractor] HIGH/MEDIUM: {len(high_medium)}, LOW (skipped): {low_count}")

    # ==============================================
    # AGENT 0: SUSPICION-BASED FALLBACK
    # ==============================================
    is_suspicious = False
    if contract.section_count == 0:
        is_suspicious = True
        contract.parse_warnings.append("zero sections")
    elif len(extraction_candidates) <= 1 and contract.total_pages > 2:
        is_suspicious = True
        contract.parse_warnings.append("undersampled context")

    if is_suspicious:
        print("  [extractor-agent] Document undersampled or zero sections! Including ALL sections as extraction candidates.")
        extraction_candidates = scored
        high_medium = scored
        high_only = scored

    # ==============================================
    # AGENT 1: TITLE MAPPER
    # ==============================================
    print("  [extractor-agent] Component Title Mapper initiated...")
    field_mapping = map_sections_to_fields(high_medium, canonical_fields)

    # Retry mapping once if the first attempt returns empty.
    if not field_mapping:
        print("  [extractor-agent] Mapper empty, retrying with isolated HIGH tiers...")
        field_mapping = map_sections_to_fields(high_only, canonical_fields)

    score_by_section_id = {
        str(s.section.section_id): s.importance_score
        for s in scored
    }

    # Filter out invalid/garbage mapping outputs
    filtered_mapping = {}
    for k, v in field_mapping.items():
        if v not in valid_fields:
            continue
        threshold = RELAXED_CONFIDENCE_THRESHOLD if v in RELAXED_CONFIDENCE_FIELDS else CONFIDENCE_THRESHOLD
        if score_by_section_id.get(str(k), 0.0) >= threshold:
            filtered_mapping[k] = v
    field_mapping = filtered_mapping

    print(f"  [extractor] Mapped {len(field_mapping)} sections to canonical fields")

    # ==============================================
    # AGENT 2: TARGETED EXTRACTOR
    # ==============================================
    print("  [extractor-agent] Heavy Extractor initiated on targeted payload...")
    extracted = extract_fields_from_sections(contract, extraction_candidates, field_mapping, schema_str, canonical_fields)

    # ==============================================
    # AGENT 3: CRITIC VALIDATOR
    # ==============================================
    print("  [extractor-agent] Critic Validator initiated...")
    missing_critical, fields_to_repair = run_validator_agent(
        extracted=extracted,
        full_text=contract.full_text,
        type_id=type_id,
        canonical_fields=canonical_fields
    )
    
    # ==============================================
    # AGENT 4: RECOVERY / REPAIR
    # ==============================================
    if missing_critical or fields_to_repair:
        run_repair_agent(
            scored=scored,
            extraction_candidates=extraction_candidates,
            missing_critical=missing_critical,
            fields_to_repair=fields_to_repair,
            extracted=extracted,
            canonical_fields=canonical_fields
        )

    # ── Post-processing ────────────────────────────────────────────────────────

    included_fields, missing_fields = _field_coverage(extracted, canonical_fields)

    # Attach metadata
    result = {
        "file_name":              contract.file_name,
        "file_hash":              contract.file_hash[:12],
        "total_pages":            contract.total_pages,
        "section_count":          contract.section_count,
        "section_style":          contract.section_style,
        "raw_agreement_label":    contract.raw_agreement_label,
        "contract_type_id":       type_id,
        "is_amendment":           contract.is_amendment,
        "has_redactions":         contract.has_redactions,
        "parties_detected":       contract.parties_raw,
        "sections_sent_to_llm":   len(extraction_candidates),
        "sections_skipped":       low_count,
        "section_field_mapping":  field_mapping,
        "extracted_fields":       extracted,
        "included_fields":        included_fields,
        "missing_fields":         missing_fields,
        "included_fields_count":  len(included_fields),
        "missing_fields_count":   len(missing_fields),
        "parse_warnings":         contract.parse_warnings,
        "scorer_summary": [
            {
                "id":    s.section.section_id,
                "title": s.section.raw_title,
                "text":  s.section.text,
                "score": s.importance_score,
                "tier":  s.tier,
            }
            for s in scored
        ],
    }

    return result