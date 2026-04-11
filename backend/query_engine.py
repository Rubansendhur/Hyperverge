"""
contract_intelligence/query_engine.py  —  Gold layer: Multi-contract Q&A

Enables complex queries across a portfolio of extracted contracts:
- Absence queries  ("Does contract X have a non-compete?")
- Comparative queries ("Which contract has the strictest liability cap?")
- Risk queries ("Which contract is riskiest?")
- Cross-contract aggregation ("What governing laws are used across all contracts?")
"""

import json
import re
import os
from urllib import request as urlrequest
from typing import Optional
from dotenv import load_dotenv


load_dotenv()


# Manually set this in code if you prefer: "gemini", "openai", or "groq".
# You can also override with environment variable LLM_PROVIDER.
RAW_LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "openai").strip()


def _normalize_provider(provider_value: str) -> str:
    value = provider_value.strip().lower()
    if value in {"openai", "groq", "gemini", "anthropic"}:
        return value

    # Accept model-like values and infer provider.
    if "gpt" in value or value.startswith(("o1", "o3", "o4")):
        return "openai"
    if "gemini" in value:
        return "gemini"
    if any(token in value for token in ["llama", "mixtral", "qwen"]):
        return "groq"
    if "claude" in value:
        return "anthropic"

    raise ValueError(
        f"Unsupported LLM_PROVIDER: {provider_value}. "
        "Use one of: openai, groq, gemini, anthropic."
    )


LLM_PROVIDER = _normalize_provider(RAW_LLM_PROVIDER)

# Default models (override with env vars if needed).
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-1.5-flash")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")

# If user put a model name in LLM_PROVIDER (e.g. "gpt-5 nano"), treat it as OPENAI model.
if LLM_PROVIDER == "openai" and "OPENAI_MODEL" not in os.environ:
    raw_lower = RAW_LLM_PROVIDER.strip().lower()
    if "gpt" in raw_lower or raw_lower.startswith(("o1", "o3", "o4")):
        OPENAI_MODEL = raw_lower.replace(" ", "-")


def _create_client(provider: str):
    if provider == "openai":
        from openai import OpenAI

        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise EnvironmentError("OPENAI_API_KEY environment variable not set.")
        return OpenAI(api_key=api_key)

    if provider == "groq":
        from groq import Groq

        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise EnvironmentError("GROQ_API_KEY environment variable not set.")
        return Groq(api_key=api_key)

    if provider == "anthropic":
        from anthropic import Anthropic

        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise EnvironmentError("ANTHROPIC_API_KEY environment variable not set.")
        return Anthropic(api_key=api_key)

    # Gemini uses HTTP API directly (no SDK dependency required here).
    if provider == "gemini":
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise EnvironmentError("GEMINI_API_KEY environment variable not set.")
        return {"api_key": api_key}

    raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")


client = _create_client(LLM_PROVIDER)


QUERY_SYSTEM_PROMPT = """You are a senior legal analyst with expertise in contract analysis.
You have been given structured data extracted from a portfolio of contracts.

Your job is to answer questions about these contracts accurately and concisely.

Rules:
- Always cite which contract(s) your answer comes from using the file_name field
- For ABSENT fields, clearly state the clause is not present
- For comparative questions, compare across ALL provided contracts
- For risk assessment, consider: one-sided liability, missing standard protections, broad indemnification, weak notice periods
- Never invent information not present in the data
- If information is insufficient, say so clearly
- Structure your answer with: Direct Answer → Evidence → (if comparative) Comparison Table"""


def build_portfolio_context(extracted_contracts: list[dict]) -> str:
    """
    Build a compact portfolio context string from all extracted contracts.
    Only sends extracted_fields + metadata, not raw text — keeps tokens low.
    """
    parts = []
    for i, contract in enumerate(extracted_contracts, 1):
        ef = contract.get("extracted_fields", {})
        parts.append(f"""
CONTRACT {i}: {contract['file_name']}
Type: {ef.get('contract_type', contract.get('raw_agreement_label', 'Unknown'))}
Parties: {ef.get('parties', contract.get('parties_detected', []))}
Effective Date: {ef.get('effective_date', 'Unknown')}
Term: {ef.get('contract_term', 'Unknown')}
Governing Law: {ef.get('governing_law', 'UNKNOWN')} — State: {ef.get('governing_law_state', 'Unknown')}
Jurisdiction: {ef.get('jurisdiction', 'Unknown')}
Payment Terms: {ef.get('payment_terms', 'Unknown')}
Notice Period: {ef.get('notice_period', 'Unknown')}
Termination Notice: {ef.get('termination_notice', 'Unknown')}
Indemnification: {ef.get('indemnification', 'UNKNOWN')}
Audit Rights: {ef.get('audit_rights', 'UNKNOWN')}
Non-Compete: {ef.get('non_compete', 'UNKNOWN')}
Non-Solicitation: {ef.get('non_solicitation', 'UNKNOWN')}
Confidentiality: {ef.get('confidentiality', 'UNKNOWN')}
Liability Cap: {ef.get('liability_cap', 'UNKNOWN')} — Amount: {ef.get('liability_cap_amount', 'Unknown')}
Key Risks: {ef.get('key_risks', [])}
Warnings: {ef.get('extraction_warnings', [])}
""")

    return "\n---\n".join(parts)


def query(
    question: str,
    extracted_contracts: list[dict],
    conversation_history: Optional[list] = None
) -> tuple[str, list]:
    """
    Answer a question about the contract portfolio.

    Args:
        question: Natural language question
        extracted_contracts: List of dicts from extractor.extract_contract()
        conversation_history: Previous messages for multi-turn Q&A

    Returns:
        (answer_text, updated_conversation_history)
    """
    portfolio_context = build_portfolio_context(extracted_contracts)

    # Build message history
    history = conversation_history or []

    if not history:
        # First turn — inject portfolio context as system context
        user_message = f"""Here is the extracted data from {len(extracted_contracts)} contracts in the portfolio:

{portfolio_context}

Question: {question}"""
    else:
        # Follow-up turn — just ask the question
        user_message = question

    history.append({"role": "user", "content": user_message})

    answer = _call_llm(
        system_prompt=QUERY_SYSTEM_PROMPT,
        messages=history,
        max_tokens=1500,
    )
    history.append({"role": "assistant", "content": answer})

    return answer, history


def batch_questions(
    questions: list[str],
    extracted_contracts: list[dict]
) -> list[dict]:
    """
    Run a batch of independent questions against the portfolio.
    Each question gets a fresh context (no conversation history).
    """
    results = []
    for q in questions:
        answer, _ = query(q, extracted_contracts)
        results.append({"question": q, "answer": answer})
    return results


def risk_report(extracted_contracts: list[dict]) -> str:
    """
    Generate a comparative risk report across all contracts.
    """
    standard_questions = [
        "Which contract has the broadest or most one-sided indemnification clause?",
        "Which contracts are missing standard protections (audit rights, liability cap, non-compete)?",
        "Compare the governing law and jurisdiction across all contracts — are there any unusual choices?",
        "Which contract poses the highest overall legal risk and why?",
        "Summarise payment terms and flag any contracts with aggressive late payment penalties.",
    ]

    portfolio_context = build_portfolio_context(extracted_contracts)

    prompt = f"""Here is the extracted data from {len(extracted_contracts)} contracts:

{portfolio_context}

Generate a comprehensive risk report covering:
1. MISSING PROTECTIONS: Which standard clauses are absent from each contract?
2. RISK RANKING: Rank contracts from highest to lowest legal risk with reasoning
3. GOVERNING LAW SUMMARY: Table of governing law/jurisdiction per contract
4. PAYMENT RISK: Flag any aggressive or unusual payment terms
5. RECOMMENDATIONS: Top 3 actionable recommendations for the legal team

Format clearly with headers. Be specific, cite contract names."""

    return _call_llm(
        system_prompt=QUERY_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=2000,
    )


def _call_llm(system_prompt: str, messages: list[dict], max_tokens: int = 1500) -> str:
    if LLM_PROVIDER == "openai":
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            max_tokens=max_tokens,
            messages=[{"role": "system", "content": system_prompt}] + messages,
        )
        return response.choices[0].message.content.strip()

    if LLM_PROVIDER == "groq":
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            max_tokens=max_tokens,
            messages=[{"role": "system", "content": system_prompt}] + messages,
        )
        return response.choices[0].message.content.strip()

    if LLM_PROVIDER == "anthropic":
        response = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=messages,
        )
        return response.content[0].text.strip()

    if LLM_PROVIDER == "gemini":
        # Map chat turns to Gemini content format.
        contents = []
        for message in messages:
            role = "model" if message.get("role") == "assistant" else "user"
            contents.append(
                {
                    "role": role,
                    "parts": [{"text": str(message.get("content", ""))}],
                }
            )

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"maxOutputTokens": max_tokens},
        }

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{GEMINI_MODEL}:generateContent?key={client['api_key']}"
        )
        req = urlrequest.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlrequest.urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        candidates = data.get("candidates", [])
        if not candidates:
            raise RuntimeError(f"Gemini returned no candidates: {data}")

        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(part.get("text", "") for part in parts).strip()
        if not text:
            raise RuntimeError(f"Gemini returned empty text: {data}")
        return text

    raise ValueError(f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}")