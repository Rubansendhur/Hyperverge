import json
from agents.llm_client import call_llm, strip_json_fences
from scorer import ScoredSection

# Max sections to include in a single mapping LLM call.
# For large contracts (200+ sections) this batches calls to avoid output truncation.
MAPPER_BATCH_SIZE = 40


def _build_title_line(s: ScoredSection) -> str:
    """
    Build a rich title hint for the Mapper by injecting the scorer's
    heuristic clues (matched_fields) alongside the section title.
    This grounds the fast LLM and reduces hallucinations significantly.

    Example output:
        - Section 12: General Provisions  [Heuristic clues: governing_law, jurisdiction]
    """
    title = s.section.enriched_title or s.section.raw_title
    clues = s.matched_fields  # zero-cost, already computed
    clue_str = f"  [Heuristic clues: {', '.join(clues)}]" if clues else ""
    return f"- Section {s.section.section_id}: {title}{clue_str}"


def _call_mapper_batch(titles_block: str, canonical_fields: list[str]) -> dict:
    """Send one batch of section titles to the Fast LLM for mapping."""
    prompt = f"""You are a legal document analyst. Map each section title to the most relevant canonical field.

Section titles:
{titles_block}

Canonical fields available:
{', '.join(canonical_fields)}

Return ONLY a JSON object mapping section_id to canonical_field name.
Example: {{"1": "governing_law", "2": "payment_terms", "9": "indemnification"}}
If a section does not map to any canonical field, omit it.
Return only JSON, no explanation."""

    raw = call_llm(prompt=prompt, stage="map", max_tokens=600)
    raw = strip_json_fences(raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def map_sections_to_fields(scored_sections: list[ScoredSection], canonical_fields: list[str]) -> dict:
    """
    Agent 1 (Fast LLM): Routes section titles to canonical fields.

    Improvements over v1:
    - Heuristic hint injection: scorer's matched_fields are embedded into each
      title line, grounding the LLM with zero extra token cost.
    - Context batching: splits large section lists into chunks of MAPPER_BATCH_SIZE
      to prevent output truncation on smaller models (llama-3-8b, gpt-4o-mini).

    Returns: {section_id: canonical_field} mapping dict.
    """
    if not scored_sections:
        return {}

    # Build enriched title lines with heuristic clues injected
    title_lines = [_build_title_line(s) for s in scored_sections]

    # Batch into chunks for large contracts
    mapping: dict = {}
    for i in range(0, len(title_lines), MAPPER_BATCH_SIZE):
        batch_lines = title_lines[i: i + MAPPER_BATCH_SIZE]
        titles_block = "\n".join(batch_lines)
        batch_result = _call_mapper_batch(titles_block, canonical_fields)
        mapping.update(batch_result)

    return mapping
