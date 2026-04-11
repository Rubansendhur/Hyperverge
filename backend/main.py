"""
contract_intelligence/main.py  —  Full pipeline orchestrator

Usage:
    python main.py --pdf-dir pdf_files                  # process all PDFs
    python main.py --pdf contract_001.pdf               # process single file
    python main.py --pdf-dir pdf_files --skip 500 --first-n 3  # process window
    python main.py --load results.json --query          # query mode on saved results
    python main.py --pdf-dir pdf_files --risk-report    # generate risk report
"""

import argparse
import json
import sys
import os
import typing
from pathlib import Path

from parser import ContractParser
from orchestrator import extract_contract
from query_engine import query, risk_report, batch_questions


def run_pipeline(pdf_paths: list[Path], output_path: Path, logger_callback: typing.Callable[[str], None] = None, databricks: bool = False, max_workers: int = 5) -> list[dict]:
    """Parse + score + extract all contracts concurrently. Save results to JSON."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    def log(msg: str):
        print(msg)
        if logger_callback: logger_callback(str(msg))
        
    parser   = ContractParser()
    results  = []

    log(f"\n{'='*60}")
    log(f"CONTRACT INTELLIGENCE SUITE")
    log(f"Processing {len(pdf_paths)} contract(s)")
    log(f"{'='*60}\n")
    
    databricks_active = databricks
    if databricks_active:
        from databricks_storage import save_bronze, save_silver, save_gold

    def process_single_pdf(i: int, pdf_path: Path) -> dict:
        log(f"[{i}/{len(pdf_paths)}] {pdf_path.name}")
        log("-" * 40)

        try:
            # Bronze layer: parse
            log("  [parser] Extracting text and sections...")
            contract = parser.parse(str(pdf_path))
            log(f"  [parser] {contract.section_count} sections, style={contract.section_style}, label='{contract.raw_agreement_label}'")
            
            if databricks_active:
                log("  [databricks] Syncing to Unity Catalog Bronze layer...")
                save_bronze(
                    contract_id=pdf_path.name, 
                    file_hash=contract.file_hash, 
                    file_name=pdf_path.name, 
                    total_pages=contract.total_pages,
                    section_count=contract.section_count,
                    section_style=contract.section_style,
                    raw_agreement_label=contract.raw_agreement_label,
                    is_amendment=contract.is_amendment,
                    has_redactions=contract.has_redactions,
                    parties_raw=json.dumps(contract.parties_raw) if contract.parties_raw else "[]",
                    raw_text=getattr(contract, 'raw_text', '')
                )

            if contract.parse_warnings:
                for w in contract.parse_warnings:
                    log(f"  [parser] WARNING: {w}")

            # Silver layer: score + extract
            result = extract_contract(contract)
            result["file_name"] = pdf_path.name
            result["file_hash"] = pdf_path.name
            
            if databricks_active:
                log("  [databricks] Syncing to Unity Catalog Silver layer...")
                save_silver(contract_id=pdf_path.name, sections_summary=result.get("scorer_summary", []))
                
                log("  [databricks] Syncing to Unity Catalog Gold layer...")
                save_gold(result)

            ef = result["extracted_fields"]
            log(f"  [done] {pdf_path.name} | Type: {ef.get('contract_type', 'Unknown')} | Law: {ef.get('governing_law_state', '?')}")
            return result

        except Exception as e:
            log(f"  [ERROR] {pdf_path.name} -> {e}")
            return {
                "file_name": pdf_path.name,
                "status": "error",
                "error": str(e)
            }

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_pdf = {executor.submit(process_single_pdf, i, path): path for i, path in enumerate(pdf_paths, 1)}
        for future in as_completed(future_to_pdf):
            res = future.result()
            results.append(res)
            
    # Sort results to maintain deterministic file order
    results.sort(key=lambda x: x.get("file_name", ""))
    
    log("")

    # Save results locally
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w') as f:
        json.dump(results, f, indent=2)

    log(f"\n✓ Results saved to {output_path}")
        
    return results


def interactive_query_mode(results: list[dict]):
    """Multi-turn interactive Q&A over the extracted portfolio."""
    print(f"\n{'='*60}")
    print(f"QUERY ENGINE — {len(results)} contracts loaded")
    print("Type your question, 'risk' for risk report, or 'quit' to exit")
    print(f"{'='*60}\n")

    history = []

    while True:
        try:
            q = input("Query> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not q:
            continue
        if q.lower() in ('quit', 'exit', 'q'):
            break
        if q.lower() == 'risk':
            print("\nGenerating risk report...\n")
            report = risk_report(results)
            print(report)
            print()
            continue

        print("\nThinking...\n")
        answer, history = query(q, results, history)
        print(answer)
        print()


def main():
    ap = argparse.ArgumentParser(description="Contract Intelligence Suite")
    ap.add_argument("--pdf",       nargs="+", help="PDF file(s) to process")
    ap.add_argument("--pdf-dir",   default="pdf_files", help="Directory of PDFs")
    ap.add_argument("--skip",      type=int, default=0, help="Skip first N PDFs when using --pdf-dir")
    ap.add_argument("--first-n",   type=int, default=10, help="Process first N PDFs")
    ap.add_argument("--output",    default="output/results.json", help="Output JSON path")
    ap.add_argument("--load",      help="Load existing results JSON instead of processing")
    ap.add_argument("--query",     action="store_true", help="Launch interactive query mode")
    ap.add_argument("--risk-report", action="store_true", help="Generate risk report")
    ap.add_argument("--questions", nargs="+", help="Batch questions to answer")
    ap.add_argument("--evaluate", action="store_true", help="Run evaluation metrics (Precision/Recall) on results vs ground_truth")
    ap.add_argument("--databricks", action="store_true", help="Sync results to Databricks Unity Catalog")
    args = ap.parse_args()
    
    if args.evaluate:
        try:
            from evaluator import run_evaluation
            gt_path = Path("output/ground_truth.json")
            print(f"\nRunning Evaluator on {args.output}...")
            run_evaluation(args.output, str(gt_path))
        except Exception as e:
            print(f"Error running evaluation: {e}")
        return

    # ── Load or process ───────────────────────────────────────────────────────
    if args.load:
        print(f"Loading results from {args.load}...")
        with open(args.load) as f:
            results = json.load(f)
        print(f"Loaded {len(results)} contracts.")
    else:
        # Resolve input files
        if args.pdf:
            pdf_paths = [Path(p) for p in args.pdf]
        else:
            pdf_dir = Path(args.pdf_dir)
            if not pdf_dir.exists():
                print(f"ERROR: Directory not found: {pdf_dir}")
                sys.exit(1)
            pdf_paths = sorted(pdf_dir.glob("*.pdf"))
            if args.skip < 0:
                print("ERROR: --skip must be >= 0")
                sys.exit(1)
            if args.skip > 0:
                pdf_paths = pdf_paths[args.skip:]
            if args.first_n > 0:
                pdf_paths = pdf_paths[:args.first_n]

        if not pdf_paths:
            print("ERROR: No PDF files found.")
            sys.exit(1)

        results = run_pipeline(pdf_paths, Path(args.output), databricks=args.databricks)

    # ── Output modes ──────────────────────────────────────────────────────────
    if args.risk_report:
        print("\nGenerating risk report...\n")
        report = risk_report(results)
        print(report)
        report_path = Path(args.output).parent / "risk_report.txt"
        report_path.write_text(report)
        print(f"\n✓ Risk report saved to {report_path}")

    elif args.questions:
        print(f"\nAnswering {len(args.questions)} question(s)...\n")
        answers = batch_questions(args.questions, results)
        for a in answers:
            print(f"Q: {a['question']}")
            print(f"A: {a['answer']}")
            print()
        qa_path = Path(args.output).parent / "qa_results.json"
        with open(qa_path, 'w') as f:
            json.dump(answers, f, indent=2)
        print(f"✓ Q&A saved to {qa_path}")

    elif args.query:
        interactive_query_mode(results)

    else:
        # Just print summary
        print("\nEXTRACTION SUMMARY")
        print("-" * 60)
        for r in results:
            ef = r.get("extracted_fields", {})
            print(f"\n{r['file_name']}")
            print(f"  Type:           {ef.get('contract_type', r.get('raw_agreement_label', '?'))}")
            print(f"  Governing law:  {ef.get('governing_law_state', '?')} ({ef.get('governing_law', '?')})")
            print(f"  Indemnification:{ef.get('indemnification', '?')}")
            print(f"  Audit rights:   {ef.get('audit_rights', '?')}")
            print(f"  Non-compete:    {ef.get('non_compete', '?')}")
            print(f"  Liability cap:  {ef.get('liability_cap', '?')} {ef.get('liability_cap_amount', '')}")
            print(f"  Payment terms:  {ef.get('payment_terms', '?')}")
            print(f"  Notice period:  {ef.get('notice_period', '?')}")
            risks = ef.get('key_risks', [])
            if risks:
                print(f"  Key risks:      {risks[0]}")


if __name__ == "__main__":
    main()