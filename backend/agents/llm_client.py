import json
import re
import os
from urllib import request as urlrequest
from urllib import error as urlerror
from dotenv import load_dotenv

load_dotenv()

# Manually set this in code if you prefer: "gemini", "openai", or "groq".
# You can also override with environment variable LLM_PROVIDER.
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "openai").strip().lower()

# Per-provider models for the two extraction stages.
OPENAI_MAP_MODEL = os.environ.get("OPENAI_MAP_MODEL", "gpt-4o-mini")
OPENAI_EXTRACT_MODEL = os.environ.get("OPENAI_EXTRACT_MODEL", "gpt-4o-mini")
OPENAI_FALLBACK_MODELS = [
    m.strip()
    for m in os.environ.get("OPENAI_FALLBACK_MODELS", "gpt-4o-mini,gpt-4o-mini").split(",")
    if m.strip()
]

GROQ_MAP_MODEL = os.environ.get("GROQ_MAP_MODEL", "llama-3.1-8b-instant")
GROQ_EXTRACT_MODEL = os.environ.get("GROQ_EXTRACT_MODEL", "llama-3.3-70b-versatile")

GEMINI_MAP_MODEL = os.environ.get("GEMINI_MAP_MODEL", "gemini-2.0-flash")
GEMINI_EXTRACT_MODEL = os.environ.get("GEMINI_EXTRACT_MODEL", "gemini-2.0-flash")
GEMINI_FALLBACK_MODELS = [
    m.strip()
    for m in os.environ.get(
        "GEMINI_FALLBACK_MODELS",
        "gemini-2.5-flash,gemini-2.0-flash,gemini-1.5-flash",
    ).split(",")
    if m.strip()
]

ANTHROPIC_MAP_MODEL = os.environ.get("ANTHROPIC_MAP_MODEL", "claude-haiku-4-5-20251001")
ANTHROPIC_EXTRACT_MODEL = os.environ.get("ANTHROPIC_EXTRACT_MODEL", "claude-sonnet-4-6")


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

    # Gemini uses HTTP API directly to avoid extra SDK dependency.
    if provider == "gemini":
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise EnvironmentError("GEMINI_API_KEY environment variable not set.")
        return {"api_key": api_key}

    raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")


client = _create_client(LLM_PROVIDER)


def strip_json_fences(text: str) -> str:
    return re.sub(r'^```json\s*|\s*```$', '', text, flags=re.MULTILINE).strip()


def _normalize_model_name(model_name: str) -> str:
    return model_name.strip().lower().replace(" ", "-")


def _ordered_model_candidates(primary: str, fallbacks: list[str]) -> list[str]:
    ordered = [_normalize_model_name(primary)] + [_normalize_model_name(m) for m in fallbacks]
    seen = set()
    unique = []
    for model in ordered:
        if model and model not in seen:
            seen.add(model)
            unique.append(model)
    return unique


def _resolve_model(stage: str) -> str:
    # gap_fill intentionally uses the same model as extract.
    stage_key = "extract" if stage == "gap_fill" or stage == "field_repair" else stage

    if LLM_PROVIDER == "openai":
        return OPENAI_MAP_MODEL if stage_key == "map" else OPENAI_EXTRACT_MODEL
    if LLM_PROVIDER == "groq":
        return GROQ_MAP_MODEL if stage_key == "map" else GROQ_EXTRACT_MODEL
    if LLM_PROVIDER == "anthropic":
        return ANTHROPIC_MAP_MODEL if stage_key == "map" else ANTHROPIC_EXTRACT_MODEL
    if LLM_PROVIDER == "gemini":
        return GEMINI_MAP_MODEL if stage_key == "map" else GEMINI_EXTRACT_MODEL
    raise ValueError(f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}")


def _gemini_candidates(primary_model: str) -> list[str]:
    ordered = [primary_model] + GEMINI_FALLBACK_MODELS
    seen = set()
    unique = []
    for model in ordered:
        if model not in seen:
            seen.add(model)
            unique.append(model)
    return unique


def call_llm(prompt: str, stage: str, max_tokens: int) -> str:
    model = _resolve_model(stage)

    if LLM_PROVIDER == "openai":
        tried_models = []
        for candidate_model in _ordered_model_candidates(model, OPENAI_FALLBACK_MODELS):
            tried_models.append(candidate_model)
            try:
                response = client.chat.completions.create(
                    model=candidate_model,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                )
                return response.choices[0].message.content.strip()
            except Exception as exc:
                msg = str(exc).lower()
                if "invalid model" in msg or "model id" in msg or "does not exist" in msg:
                    continue
                raise

        raise RuntimeError(
            "OpenAI call failed for all candidate models: " + ", ".join(tried_models)
        )

    if LLM_PROVIDER == "groq":
        response = client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()

    if LLM_PROVIDER == "anthropic":
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text.strip()

    if LLM_PROVIDER == "gemini":
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": prompt}],
                }
            ],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }

        tried_models = []
        for candidate_model in _gemini_candidates(model):
            tried_models.append(candidate_model)
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{candidate_model}:generateContent?key={client['api_key']}"
            )
            req = urlrequest.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )

            try:
                with urlrequest.urlopen(req) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urlerror.HTTPError as exc:
                if exc.code == 404:
                    continue
                body = exc.read().decode("utf-8", errors="ignore")
                raise RuntimeError(
                    f"Gemini HTTP {exc.code} for model '{candidate_model}': {body}"
                ) from exc

            candidates = data.get("candidates", [])
            if not candidates:
                continue

            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(part.get("text", "") for part in parts).strip()
            if text:
                return text

        raise RuntimeError(
            "Gemini call failed for all candidate models: " + ", ".join(tried_models)
        )

    raise ValueError(f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}")
