import json
import argparse
from pathlib import Path
from collections import defaultdict

def compute_metrics(y_true, y_pred, labels=None):
    if labels is None:
        labels = list(set(y_true) | set(y_pred))
    
    metrics = {}
    for label in labels:
        tp = sum(1 for yt, yp in zip(y_true, y_pred) if yt == label and yp == label)
        fp = sum(1 for yt, yp in zip(y_true, y_pred) if yt != label and yp == label)
        fn = sum(1 for yt, yp in zip(y_true, y_pred) if yt == label and yp != label)
        
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
        
        metrics[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": sum(1 for yt in y_true if yt == label)
        }
    
    # Macro avg
    if len(labels) == 0:
        macro_p = macro_r = macro_f1 = 0.0
    else:
        macro_p = sum(m["precision"] for m in metrics.values()) / len(labels)
        macro_r = sum(m["recall"] for m in metrics.values()) / len(labels)
        macro_f1 = sum(m["f1"] for m in metrics.values()) / len(labels)

    accuracy = sum(1 for yt, yp in zip(y_true, y_pred) if yt == yp) / len(y_true) if y_true else 0.0
    
    metrics["macro_avg"] = {"precision": macro_p, "recall": macro_r, "f1": macro_f1}
    metrics["accuracy"] = accuracy
    return metrics

def generate_scaffold(results_path, gt_path):
    print(f"No ground truth found. Generating scaffold ground truth at {gt_path} using {results_path}...")
    with open(results_path) as f:
        results = json.load(f)
    gt = {}
    for r in results:
        fname = r["file_name"]
        ef = r.get("extracted_fields", {})
        gt[fname] = {
            "contract_type": ef.get("contract_type", "Unknown"),
            "governing_law_state": ef.get("governing_law_state", "Unknown"),
            "indemnification": ef.get("indemnification", "ABSENT"),
            "audit_rights": ef.get("audit_rights", "ABSENT"),
            "non_compete": ef.get("non_compete", "ABSENT"),
            "liability_cap": ef.get("liability_cap", "ABSENT"),
            "payment_terms": ef.get("payment_terms", "Unknown"),
        }
    with open(gt_path, 'w') as f:
        json.dump(gt, f, indent=2)
    print(f"✓ Created {gt_path}. Please review/edit it, then run --evaluate again.")

def run_evaluation(results_path: str, gt_path: str):
    if not Path(gt_path).exists():
        generate_scaffold(results_path, gt_path)
        return
        
    with open(results_path) as f:
        results = {r["file_name"]: r for r in json.load(f)}
    with open(gt_path) as f:
        gt_raw = json.load(f)
        
    if isinstance(gt_raw, list):
        # Treating another results.json as ground truth
        gt = {r["file_name"]: r.get("extracted_fields", {}) for r in gt_raw}
    else:
        gt = gt_raw
        
    fields = ["contract_type", "indemnification", "audit_rights", "non_compete", "liability_cap"]
    
    print("\n" + "="*60)
    print(f"CLASSIFICATION EVALUATION METRICS (N={len(gt)} ground truth records)")
    print("="*60)
    
    for field in fields:
        y_true = []
        y_pred = []
        for fname, gt_data in gt.items():
            if fname in results:
                y_true.append(str(gt_data.get(field, "Unknown")).upper())
                pred_val = results[fname].get("extracted_fields", {}).get(field, "Unknown")
                y_pred.append(str(pred_val).upper())
                
        metrics = compute_metrics(y_true, y_pred)
        print(f"\n--- {field.upper()} ---")
        print(f"Accuracy: {metrics['accuracy']:.2%}")
        
        target_labels = ['PRESENT', 'ABSENT'] if field != 'contract_type' else None
        
        for p, k in metrics.items():
            if p in ["macro_avg", "accuracy"]: continue
            if target_labels and p not in target_labels: continue
            # Only print labels that actually have support or were predicted
            if k['support'] == 0 and k['precision'] == 0: continue
            
            print(f"  [{p[:20]:>10}] Precision: {k['precision']*100:>6.2f}% | Recall: {k['recall']*100:>6.2f}% | F1: {k['f1']*100:>6.2f}% | Support: {k['support']}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="output/results.json", help="Path to results.json")
    ap.add_argument("--gt", default="output/ground_truth.json", help="Path to ground truth JSON")
    args = ap.parse_args()
    
    run_evaluation(args.results, args.gt)
