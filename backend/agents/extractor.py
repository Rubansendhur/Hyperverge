import json
from agents.llm_client import call_llm, strip_json_fences
from parser import ParsedContract
from scorer import ScoredSection, FORCE_INCLUDE_PHRASES

IMPORTANT_KEYWORDS = ["law", "govern", "jurisdiction", "notice", "termination"]

def extract_fields_from_sections(
    contract: ParsedContract,
    scored_sections: list[ScoredSection],
    field_mapping: dict,
    extraction_schema_str: str,
    canonical_fields: list[str] = None
) -> dict:
    """
    Agent 2 (Heavy LLM): Extracts structured JSON using the mapped component routes
    and isolated HIGH/MEDIUM section context blocks.
    Sends ~2000-4000 tokens instead of full document.
    """
    # Build targeted context — only relevant sections
    context_parts = []

    # Always include header
    header_text = contract.full_text[:600].strip()
    context_parts.append(f"=== CONTRACT HEADER ===\n{header_text}")

    added_ids = set()

    for ss in scored_sections:
        sec_id = str(ss.section.section_id)
        title = ss.section.raw_title.lower()
        text_lower = ss.section.text.lower()

        include_section = False
        mapped_field = "UNMAPPED"

        if sec_id in field_mapping:
            include_section = True
            mapped_field = field_mapping[sec_id]
        elif ss.tier == "HIGH":
            include_section = True
        elif "miscellaneous" in title:
            include_section = True
            mapped_field = "governing_law"
        elif any(k in title for k in IMPORTANT_KEYWORDS):
            include_section = True
            if "law" in title or "govern" in title or "jurisdiction" in title:
                mapped_field = "governing_law"
            elif "notice" in title:
                mapped_field = "notice_period"
            elif "termination" in title:
                mapped_field = "termination_notice"

        if not include_section and canonical_fields:
            for field, phrases in FORCE_INCLUDE_PHRASES.items():
                if field in canonical_fields:
                    if any(phrase in text_lower for phrase in phrases):
                        include_section = True
                        mapped_field = field
                        break

        if not include_section:
            continue

        if ss.section.section_id in added_ids:
            continue

        clean_text = ss.section.text.strip().replace("\n", " ")
        if mapped_field in ["notice_period", "termination_notice", "payment_terms"]:
            section_text = clean_text[:800]
        else:
            section_text = clean_text[:400]

        context_parts.append(
            f"\n=== SECTION {sec_id} ({mapped_field}) ===\n{section_text}"
        )

        added_ids.add(ss.section.section_id)

    targeted_context = "\n".join(context_parts)

    mapping_info = "\n".join(
        f"Section {k} → {v}" for k, v in field_mapping.items()
    ) if field_mapping else "No mapping available"

    prompt = f"""You are a legal contract analyst. Extract structured data from the contract text below.

Section-to-field mapping:
{mapping_info}

CONTRACT TEXT (targeted sections only):
{targeted_context}

Extract ALL fields in this exact JSON schema:
{extraction_schema_str}

Rules:
- For clause fields (governing_law, indemnification, etc.): use PRESENT, ABSENT, or REDACTED only
- For value fields: extract the actual value as a concise string, or null if not found
- For REDACTED: use when the value exists but is obscured (e.g. [***], [REDACTED])
- If a section is mapped to a field, you MUST try to extract it from that section
- governing_law_state must ONLY be extracted if explicitly stated as governing law
- If a section contains termination conditions with time duration, extract it as termination_notice
- contract_term: extract the duration (e.g. "1 year", "3 years") or "Perpetuity" if the agreement
  has no fixed end date. Do NOT return null if a TERM section exists in the context — look for
  phrasing like "perpetuity", "remain in force", "no fixed term", "shall continue until terminated".
- DO NOT infer governing_law_state from company location, address, or incorporation state
- key_risks: identify unusual, one-sided, or high-risk clauses
- extraction_warnings: flag fields where you had low confidence
- notice_period MUST be a duration (e.g., "30 days", "60 days")
- DO NOT extract delivery methods like "written notice", "email", "postal service"
- Do NOT hallucinate values. If not found, use null or ABSENT.

Return ONLY valid JSON matching the schema exactly. No markdown, no explanation."""

    raw = call_llm(prompt=prompt, stage="extract", max_tokens=1500)
    raw = strip_json_fences(raw)

    try:
        extracted = json.loads(raw)

        # Normalise string "null"/"none" to Python None
        for k, v in list(extracted.items()):
            if isinstance(v, str) and v.strip().lower() in {"null", "none", "n/a", "unknown"}:
                extracted[k] = None

        print(f"  [extractor-agent] Extracted {len(extracted)} keys successfully.")
    except json.JSONDecodeError:
        extracted = {"extraction_warnings": ["JSON parse error in LLM response"]}

    return extracted
