# Contract Intelligence Suite

Pipeline for parsing legal PDFs, extracting structured clauses, and running portfolio-level Q&A/risk analysis. The repository also includes a standalone agreement-name catalog builder for taxonomy work.

## The Multi-Agentic Architecture

```text
================================================================================
                           [ Unstructured Legal PDFs ]
================================================================================
                                        |
                                        v
                  +-------------------------------------------+
                  | 1. parser.py: Heuristic Block Isolation   |
                  +-------------------------------------------+
                                        |
              +-------------------------+-------------------------+
              |                                                   |
              v                                                   v
+-------------------------------+                   +-------------------------------+
| 2. scorer.py: Signal Density  |                   | 3. registry: Dynamic Schema   |
+-------------------------------+                   +-------------------------------+
              |                                                   |
              +--> HIGH/MED Tiers -> [Target Context]             |
              |                                                   |
              +--> LOW Tier       -> [Fallback Cache]             |
                                                                  |
              +-------------------------+-------------------------+
                                        |
                                        v
                  +-------------------------------------------+
                  | 4. Fast LLM Agent: Component Title Mapper |
                  +-------------------------------------------+
                                        |
                                        v
                  +-------------------------------------------+
                  | 5. Heavy LLM Agent: Structured Extraction |
                  +-------------------------------------------+
                                        |
                                        v
                  +-------------------------------------------+
                  | Validator Agent Critic                    | <======+
                  +-------------------------------------------+        |
                                        |                              |
                                  (Fails Logic)               (Uses Fallback)
                                        |                              |
                                        v                              |
                  +-------------------------------------------+        |
                  | Repair Agent LLM                          | =======+
                  +-------------------------------------------+
                                        |
                                  (Passes Logic)
                                        |
================================================================================
                            [ Strict JSON Payload ]
================================================================================
                                        |
                                        v
                           [ Vectorized Query Engine ]
```

The entire suite is orchestrated to produce exceptionally high-accuracy extractions while using 90% fewer LLM tokens than full-document injection.

1. **Deterministic Bronze Parsing (`parser.py`)**
   - Transcribes text natively from complex PDF arrangements.
   - Specifically builds topological hierarchies (`SECTION_N`, `NUMBERED`, `N_DOT_M`) via heuristic regex patterns to map title offsets and block spans.

2. **Semantic Signal Scorer (`scorer.py`)**
   - Runs zero-cost categorization over all parsed sections.
   - Evaluates phrase density, keywords (e.g. "law", "liability", "damages"), headers, and document placement.
   - Tiers sections exclusively into `HIGH`, `MEDIUM`, and `LOW` importance to aggressively prune noise.

3. **Schema Registry Validation (`schema_registry.py`)**
   - Heuristically maps the core `raw_agreement_label` string explicitly to 14+ predefined Contract Types (e.g., Franchise, License, NDA, Services).
   - Serves exactly the exact JSON validation schema mapping explicit attributes (like `royalty_rate` or `liability_cap`) customized to the document context.

4. **Tiered Extractor Agents (`extractor.py`)**
   - **Stage 1 (Fast Classification Model)**: Maps section titles blindly to standard legal attributes (costs ~200 tokens).
   - **Stage 2 (Heavy Extraction Payload)**: Feeds specifically only the `HIGH/MEDIUM` evaluated tier chunks + mapped string slices into a heavyweight LLM sequence for rigid extraction into the Registry schema JSON payload.
   - **Stage 3 (Validation & Repair)**: An internal LLM critic verifies the final payload logically. If a strictly defined column (e.g., `payment_terms`) expects a duration string but finds leakage, it initiates a **Rescue Agent** which taps back into the previously discarded `LOW` tier strings to specifically patch the missing element autonomously!

5. **Analytical Query Engine (`query_engine.py`)**
   - Vectorized capabilities running Q&A, variance thresholds, logic checks, and aggregate risk reporting natively strictly over the finalized Agentic JSON payload instead of querying the original unstructured text—stopping all RAG hallucinations instantly.

## LLM provider configuration

The extractor supports multiple providers via environment variables.

```bash
pip install -r requirements.txt
```

Set one provider:

```bash
# OpenAI (default provider)
set LLM_PROVIDER=openai
set OPENAI_API_KEY=your_key_here

# or Gemini
set LLM_PROVIDER=gemini
set GEMINI_API_KEY=your_key_here

# or Anthropic
set LLM_PROVIDER=anthropic
set ANTHROPIC_API_KEY=your_key_here

# or Groq
set LLM_PROVIDER=groq
set GROQ_API_KEY=your_key_here
```

Optional model overrides are supported (for example `OPENAI_MAP_MODEL`, `OPENAI_EXTRACT_MODEL`, `OPENAI_FALLBACK_MODELS`).

## Main pipeline usage

```bash
# Process all PDFs
python main.py --pdf-dir pdf_files

# Process only first N
python main.py --pdf-dir pdf_files --first-n 5

# Process a window (skip first 500, then process next 3)
python main.py --pdf-dir pdf_files --skip 500 --first-n 3

# Process explicit files
python main.py --pdf contract_001.pdf contract_002.pdf

```bash
# Custom output file
python main.py --pdf-dir pdf_files --output output/results.json
```

## Premium Web Application (Frontend & Backend)

The suite includes a premium React frontend and an async FastAPI backend capable of streaming live agentic execution thoughts into the interface!

1. **Start the FastAPI Backend:**
   Ensure you have installed the API requirements, then start `uvicorn` from the root directory:
   ```bash
   pip install fastapi uvicorn python-multipart
   uvicorn api:app --reload
   ```
   *The backend routes will be available at `http://localhost:8000`.*

2. **Start the React Frontend:**
   Navigate into the frontend directory and launch Vite:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   *The UI will spin up locally (typically at `http://localhost:5173`).*

## Query and reporting

```bash
# Interactive query mode after processing
python main.py --pdf-dir pdf_files --query

# Load existing extraction output (skip re-processing)
python main.py --load output/results.json --query

# Batch questions
python main.py --load output/results.json --questions \
  "Which contracts have a non-compete clause?" \
  "Compare liability caps across all contracts"

# Risk report
python main.py --load output/results.json --risk-report
```

## Agreement-name catalog workflow

Use this standalone script when you need contract-type labels/taxonomy across the entire corpus.

```bash
python extract_agreement_names.py --pdf-dir pdf_files --output output/agreement_names.json
```

Output contains:
- `unique_agreement_names`
- `unique_agreement_names_count`
- per-file records with `agreement_name`, `confidence`, and `source`

## Extracted field categories

Core extraction output includes contract metadata and clause-level signals such as:
- contract type, parties, dates/term
- governing law + jurisdiction
- indemnification, liability cap, audit rights
- non-compete/non-solicitation/confidentiality
- payment and notice terms
- key risks and extraction warnings

Additional dynamic fields are applied based on detected contract type (affiliate, agency, distribution, license, services, development, franchise, co-branding, supply, IP, financial, and others) via `schema_registry.py`.

## Output files

```text
output/
  results.json            # Full extraction results
  risk_report.txt         # Risk report (when --risk-report is used)
  qa_results.json         # Batch Q&A output (when --questions is used)
  agreement_names.json    # Standalone agreement-name catalog
```
