import re
from typing import Optional

from scorer import FORCE_INCLUDE_PHRASES

CRITICAL_FIELDS_RESCUE = FORCE_INCLUDE_PHRASES


def _fallback_governing_law(full_text: str) -> tuple[Optional[str], Optional[str]]:
    """Deterministically detect governing-law presence/state from explicit legal phrasing."""
    text = re.sub(r'\s+', ' ', full_text)

    state_patterns = [
        r'(?:governed|construed|interpreted|enforced)[^\.\n]{0,160}?laws?\s+of\s+the\s+state\s+of\s+([A-Z][A-Za-z\s]{1,30})',
        r'laws?\s+of\s+the\s+state\s+of\s+([A-Z][A-Za-z\s]{1,30})[^\.\n]{0,120}?(?:governed|construed|interpreted|enforced)',
        r'law\s+of\s+(?:the\s+)?([A-Z][A-Za-z\s]{2,40})\s+(?:applies|shall\s+apply)',
    ]
    for pattern in state_patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            state = re.sub(r'\s+', ' ', m.group(1)).strip().rstrip('.,;:')
            words = state.split()
            clean_words = []
            for w in words:
                if w and (w[0].isupper() or w.lower() in ("of", "the", "and")):
                    clean_words.append(w)
                else:
                    break
            state = " ".join(clean_words) if clean_words else state
            return "PRESENT", state

    generic_patterns = [
        r'(?:governed|construed|interpreted|enforced)[^\.\n]{0,120}?laws?\s+of\s+((?:the\s+)?(?:District\s+of\s+Columbia|[A-Z][A-Za-z\s]{2,40}))',
        r'governing\s+law[^\.\n]{0,120}?laws?\s+of\s+((?:the\s+)?(?:District\s+of\s+Columbia|[A-Z][A-Za-z\s]{2,40}))',
        r'applicable\s+law\s+and\s+jurisdiction',
    ]
    for pattern in generic_patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            if m.lastindex:
                captured = re.sub(r'\s+', ' ', m.group(1)).strip().rstrip('.,;:')
                words = captured.split()
                clean_words = []
                for w in words:
                    if w and (w[0].isupper() or w.lower() in ("of", "the", "and")):
                        clean_words.append(w)
                    else:
                        break
                captured = " ".join(clean_words) if clean_words else captured
                return "PRESENT", captured
            else:
                return "PRESENT", None

    return None, None


def run_validator_agent(extracted: dict, full_text: str, type_id: str, canonical_fields: list[str]) -> tuple[list[str], dict]:
    """
    Agent 3 (Deterministic): Critic node that enforces hard logical consistency,
    flags missing critical fields, and executes heuristic recovery logic.
    Returns (missing_critical_fields, fields_to_repair_dict)
    """
    missing_critical = []
    fields_to_repair = {}

    # 1. Deterministic governing_law recovery
    gov_value = extracted.get("governing_law")
    gov_value_norm = str(gov_value).strip().upper() if gov_value is not None else ""
    fallback_status, fallback_state = _fallback_governing_law(full_text)

    if gov_value_norm in {"", "ABSENT", "NONE", "NULL", "UNKNOWN"} and fallback_status == "PRESENT":
        extracted["governing_law"] = "PRESENT"
        if fallback_state:
            extracted["governing_law_state"] = fallback_state
        warnings = extracted.get("extraction_warnings", [])
        if isinstance(warnings, str) or warnings is None:
            warnings = [warnings] if warnings and str(warnings).lower() != "none" else []
        elif isinstance(warnings, list) and len(warnings) == 1 and str(warnings[0]).lower() == "none":
            warnings = []
        warnings.append("governing_law recovered via deterministic fallback span")
        extracted["extraction_warnings"] = warnings
    elif gov_value_norm == "PRESENT" and not extracted.get("governing_law_state") and fallback_state:
        extracted["governing_law_state"] = fallback_state

    # 1b. Deterministic jurisdiction recovery
    # Scan for explicit place-of-jurisdiction clauses the LLM may have missed.
    if not extracted.get("jurisdiction"):
        _JURIS_PATTERNS = [
            r'place\s+of\s+jurisdiction[^.\n]{0,60}?\b([A-Z][A-Za-z,\s]{2,50}?)(?:[,.]|$)',
            r'jurisdiction[^.]{0,80}?is\s+([A-Z][A-Za-z,\s]{2,40}?)(?:[,;.])',
            r'courts?\s+of\s+(?:the\s+)?([A-Z][A-Za-z,\s]{2,40}?)(?:[,;.]|\s+shall\b)',
            r'exclusive\s+jurisdiction[^.\n]{0,80}?(?:courts?\s+of\s+(?:the\s+)?|in\s+)([A-Z][A-Za-z,\s]{2,40}?)(?:[,;.]|$)',
            r'venue\s+(?:shall\s+be|is|will\s+be)[^.\n]{0,60}?(?:in\s+)?([A-Z][A-Za-z,\s]{2,40}?)(?:[,;.]|$)',
            r'jurisdiction\s+and\s+venue[^.\n]{0,80}?(?:in\s+)?([A-Z][A-Za-z,\s]{2,40}?)(?:[,;.]|$)',
            r'shall\s+be\s+brought\s+in[^.\n]{0,60}?(?:the\s+courts?\s+of\s+)?([A-Z][A-Za-z,\s]{2,40}?)(?:[,;.]|$)',
            r'arbitration\s+in\s+([A-Z][A-Za-z,\s]{2,40}?)(?:[,;.]|$)',
        ]
        
        NOISE_PHRASES = {"competent jurisdiction", "said courts", "said court", "not so qualified", "competent courts"}
        
        for pat in _JURIS_PATTERNS:
            m = re.search(pat, full_text, re.IGNORECASE)
            if m and m.lastindex:
                captured = re.sub(r'\s+', ' ', m.group(1)).strip().rstrip('.,;')
                words = len(captured.split())
                is_noise = captured.lower() in NOISE_PHRASES or (words < 3 and "jurisdiction" in captured.lower())
                if is_noise:
                    continue
                if 3 < len(captured) < 60:  # sanity filter
                    extracted["jurisdiction"] = captured
                    break

    # 2. Hard Logical Consistency Checks
    gov_val = str(extracted.get("governing_law", "ABSENT")).strip().upper()
    state_val = extracted.get("governing_law_state")
    if gov_val == "PRESENT" and (not state_val or str(state_val).strip() == "" or str(state_val).lower() == "null"):
        fields_to_repair["governing_law_state"] = "governing_law is PRESENT, but state is missing. Extract the actual jurisdiction state."

    term_notice = extracted.get("termination_notice")
    if isinstance(term_notice, str) and term_notice.strip() and str(term_notice).lower() != "null":
        # Check for duration pattern (days, months, weeks, hours, year)
        if not re.search(r'\b(day|days|month|months|week|weeks|year|years|hour|hours)\b', term_notice, re.IGNORECASE):
            fields_to_repair["termination_notice"] = f"Extracted '{term_notice}' but missing time duration pattern. Must find explicit duration (e.g. 30 days)."

    payment_terms = extracted.get("payment_terms")
    if isinstance(payment_terms, str) and str(payment_terms).strip() and str(payment_terms).lower() != "null":
        pt_lower = str(payment_terms).lower()
        if "notice" in pt_lower:
            snippet = str(payment_terms)
            fields_to_repair["payment_terms"] = f"Leaked notice information into payment terms: '{snippet[:50]}...'. Re-extract focusing ONLY on payment amounts schedules."
        elif not re.search(r'\d', pt_lower) and not re.search(r'\b(commission|cost|fee|net|invoice|payment|dollar|compensation)\b', pt_lower):
            fields_to_repair["payment_terms"] = "Extracted payment terms lacks numeric values or standard financial terminology. Please find explicit compensation phrases or return null."

    # 3. Contract-specific hard routing checks
    if type_id in ["services_agreement", "development_agreement"]:
        if "payment_terms" in canonical_fields and not extracted.get("payment_terms"):
            missing_critical.append("payment_terms")
        dels = extracted.get("deliverables") or extracted.get("development_scope")
        if not dels:
            missing_critical.append("deliverables" if "deliverables" in canonical_fields else "development_scope")

    elif type_id == "license_agreement":
        excl = extracted.get("exclusivity")
        if str(excl).upper() not in ["PRESENT", "ABSENT", "REDACTED"]:
            fields_to_repair["exclusivity"] = "exclusivity must be strictly PRESENT or ABSENT."
        scope = extracted.get("license_scope")
        if not scope:
            missing_critical.append("license_scope")

    elif type_id == "financial_agreement":
        if "loan_amount" in canonical_fields and not extracted.get("loan_amount"):
            missing_critical.append("loan_amount")
        if "interest_rate" in canonical_fields and not extracted.get("interest_rate"):
            missing_critical.append("interest_rate")

    # 4. Evidence-gated critical absence check
    # Only flag a field as missing_critical if the document contains at least
    # one phrase that suggests the clause might exist and the LLM just missed it.
    # An ABSENT value with ZERO phrase evidence in the document is a CORRECT answer
    # and should NOT trigger a costly repair LLM call.
    #
    # SCAN WINDOW: full_text here is contract.full_text, which is already capped
    # at MAX_FULL_TEXT_CHARS=150,000 chars by the parser — exactly the same window
    # the LLM extractor saw. No misalignment possible.
    full_text_lower = full_text.lower()
    for f in CRITICAL_FIELDS_RESCUE.keys():
        if f not in canonical_fields:
            continue
        val = extracted.get(f)
        if str(val).strip().upper() not in {"", "ABSENT", "NONE", "NULL", "UNKNOWN"}:
            continue  # already has a real value — no rescue needed
        if f in missing_critical:
            continue  # already queued by a contract-type check above
        # Check if ANY rescue phrase for this field appears anywhere in the document.
        # If no evidence exists, ABSENT is correct — do not repair.
        phrases = CRITICAL_FIELDS_RESCUE.get(f, [])
        has_evidence = any(phrase in full_text_lower for phrase in phrases)
        if has_evidence:
            missing_critical.append(f)
            # Record which phrases triggered the rescue for transparency.
            triggered = [p for p in phrases if p in full_text_lower]
            warnings = extracted.setdefault("extraction_warnings", [])
            warnings.append(f"{f} queued for repair — phrase evidence found: {triggered[:3]}")

    return missing_critical, fields_to_repair
