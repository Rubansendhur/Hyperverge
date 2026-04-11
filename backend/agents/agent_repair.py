import json
from agents.llm_client import call_llm, strip_json_fences
from scorer import ScoredSection
from schema_registry import COMMON_CLAUSE_SCHEMA
from agents.agent_validator import CRITICAL_FIELDS_RESCUE

# Boolean clause fields whose valid repair values include PRESENT/ABSENT.
# The rescue result filter must NOT block these values.
_BOOLEAN_CLAUSE_FIELDS = {
    "governing_law", "indemnification", "audit_rights",
    "non_compete", "non_solicitation", "confidentiality", "liability_cap",
    "exclusivity", "milestone_payments", "sublicensing_rights",
    "security_interest", "prepayment_penalty", "service_levels",
    "disaster_recovery", "price_adjustment", "quality_standards",
    "approval_rights", "morality_clause", "license_back",
    "training_obligation", "brand_standards", "operations_manual",
    "acceptance_criteria",
}


def run_repair_agent(
    scored: list[ScoredSection],
    extraction_candidates: list[ScoredSection],
    missing_critical: list[str],
    fields_to_repair: dict,
    extracted: dict,
    canonical_fields: list[str],
    field_mapping: dict = None
) -> None:
    """
    Agent 4 (Rescue LLM): Dynamically retrieves contextual clues from the LOW tier
    fallback cache to patch specifically missing or malformed fields identified by the Critic.
    Mutates `extracted` strictly in-place.

    Context priority:
      1. LOW-tier sections whose text contains phrase evidence for the missing field.
      2. HIGH/MEDIUM sections already sent to the extractor that contain phrase evidence.
      3. ALL HIGH/MEDIUM sections as a last resort when no phrase evidence is found.

    Bug fix (previously): the rescue result filter was blocking writes of PRESENT/ABSENT
    for boolean clause fields (indemnification, audit_rights, etc.) because the old
    sentinel set included "ABSENT". Now only null-like sentinels are blocked, and for
    boolean fields we write PRESENT or ABSENT unconditionally.
    """
    needed_fields = set(missing_critical) | set(fields_to_repair.keys())
    if not needed_fields:
        return

    print(f"  [extractor-agent] Repair pass for {len(needed_fields)} fields: {', '.join(needed_fields)}")

    sent_ids = {str(s.section.section_id) for s in extraction_candidates}
    low_sections = [s for s in scored if s.tier == "LOW" and str(s.section.section_id) not in sent_ids]

    # ── 1. LOW-tier sections with phrase evidence for missing_critical ────────
    rescue_sections: list[tuple[ScoredSection, str]] = []
    for ss in low_sections:
        text_lower = ss.section.text.lower()
        for field in missing_critical:
            phrases = CRITICAL_FIELDS_RESCUE.get(field, [])
            if any(phrase in text_lower for phrase in phrases):
                rescue_sections.append((ss, field))
                break

    # ── 2. HIGH/MEDIUM sections with phrase evidence for ALL needed fields ────
    # Previously only searched fields_to_repair; now also covers missing_critical.
    relevant_high: list[tuple[ScoredSection, str]] = []
    for ss in extraction_candidates:
        text_lower = ss.section.text.lower()
        for field in needed_fields:
            phrases = CRITICAL_FIELDS_RESCUE.get(field, [field.replace("_", " ")])
            if (any(phrase in text_lower for phrase in phrases)
                    or field.replace("_", " ") in ss.section.raw_title.lower()):
                relevant_high.append((ss, field))
                break

    # ── 3. Fallback: use ALL HIGH/MEDIUM sections when nothing else matched ───
    # This fixes the "No context anchors found" failure mode where contracts have
    # very few sections and the targeted phrase search returns nothing.
    all_context_sections: list[tuple[ScoredSection, str]] = []
    for item in rescue_sections[:15]:
        all_context_sections.append(item)
    for item in relevant_high[:10]:
        all_context_sections.append(item)

    matched_fields = {field for _, field in all_context_sections}
    unmatched_fields = [f for f in needed_fields if f not in matched_fields]

    if unmatched_fields:
        # Dump HIGH/MEDIUM sections so the LLM can find the answer for unmatched fields
        print(f"  [extractor-agent] No phrase match for {unmatched_fields} — including general HIGH/MEDIUM sections as repair context.")
        for chunk in extraction_candidates[:12]:
            actual_field = "general"
            if field_mapping:
                actual_field = field_mapping.get(str(chunk.section.section_id), "general")
            all_context_sections.append((chunk, actual_field))

    if not all_context_sections:
        print("  [extractor-agent] No context available for repair pass — skipping.")
        return

    # ── De-duplicate by section_id ────────────────────────────────────────────
    unique_contexts = {}
    for ss, field in all_context_sections:
        key = ss.section.section_id
        if key not in unique_contexts:
            unique_contexts[key] = f"\n=== SECTION {key} (target: {field}) ===\n{ss.section.text.strip()[:800]}"

    rescue_context = "\n".join(unique_contexts.values())

    rescue_schema_fields = {}
    feedback_lines = []
    for f in needed_fields:
        rescue_schema_fields[f] = COMMON_CLAUSE_SCHEMA.get(f, "string or PRESENT/ABSENT")
        if f in fields_to_repair:
            feedback_lines.append(f"- {f}: {fields_to_repair[f]}")

    rescue_schema_str = json.dumps(rescue_schema_fields, indent=2)
    feedback_prompt = "\n".join(feedback_lines) if feedback_lines else "None."

    # Identify phrase evidence found in the document to challenge the LLM
    found_phrases = []
    text_lower = rescue_context.lower()
    for field in needed_fields:
        phrases = CRITICAL_FIELDS_RESCUE.get(field, [])
        for p in phrases:
            if p in text_lower:
                found_phrases.append(f'- "{p}" (suggests {field} may be present)')
    
    phrase_prompt = ""
    if found_phrases:
        phrase_prompt = "\nIMPORTANT: The following phrases were found in the document:\n" + "\n".join(found_phrases) + "\n\nThese phrases strongly suggest the clause MAY be present. Look carefully at the sections below and RECONSIDER if it is truly ABSENT.\n"

    rescue_prompt = f"""You are a legal contract validation agent. Your task is to repair or gap-fill specific fields.
A previous extraction pass returned ABSENT or invalid values for the requested fields.
Your job is to RE-EXAMINE the evidence and determine if that decision was correct.

FEEDBACK FROM VALIDATOR AGENT:
{feedback_prompt}
{phrase_prompt}

Look at the following targeted sections:
{rescue_context}

Expected JSON output schema:
{rescue_schema_str}

Rules:
- For clause fields (indemnification, audit_rights, non_compete, etc.): return PRESENT, ABSENT, or REDACTED ONLY.
- For value/string fields: return the actual value as a concise string, or null if truly not found.
- Do NOT return null for a boolean clause field — always return PRESENT, ABSENT, or REDACTED.
- Do NOT invent values not found in the provided sections.

Return ONLY a valid JSON object matching the requested schema. No markdown, no explanation."""

    raw_rescue = call_llm(prompt=rescue_prompt, stage="field_repair", max_tokens=600)
    raw_rescue = strip_json_fences(raw_rescue)
    try:
        rescue_result = json.loads(raw_rescue)
        for field in needed_fields:
            val = rescue_result.get(field)
            if val is None:
                continue

            val_str = str(val).strip()
            val_upper = val_str.upper()

            if field in _BOOLEAN_CLAUSE_FIELDS:
                # Boolean fields: accept PRESENT/ABSENT/REDACTED unconditionally.
                # This was the core bug — previously "ABSENT" was in the sentinel set
                # which blocked legitimate repair results like indemnification=PRESENT.
                if val_upper in {"PRESENT", "ABSENT", "REDACTED"}:
                    extracted[field] = val_upper
                    warnings = extracted.setdefault("extraction_warnings", [])
                    warnings.append(f"{field} repaired → {val_upper}")
            else:
                # String/value fields: only write if non-null and non-empty.
                null_sentinels = {"", "NULL", "NONE", "UNKNOWN", "N/A", "NOT FOUND"}
                if val_str and val_upper not in null_sentinels:
                    extracted[field] = val
                    warnings = extracted.setdefault("extraction_warnings", [])
                    warnings.append(f"{field} recovered/repaired via agentic field_repair")

    except json.JSONDecodeError as exc:
        snippet = raw_rescue[:200].replace("\n", " ")
        print(f"  [repair] WARNING: JSON decode failed ({exc}) — raw response: '{snippet}...'")
        warnings = extracted.setdefault("extraction_warnings", [])
        warnings.append(f"repair_agent: json decode failed — {exc}")
