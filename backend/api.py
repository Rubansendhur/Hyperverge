import os
import json
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import sys
import threading
import queue

from main import run_pipeline
from databricks_storage import get_portfolio_stats
from query_engine import query

class ThreadSafeStdout:
    def __init__(self, old_stdout):
        self.old_stdout = old_stdout
        self.callbacks = {}
        
    def write(self, data):
        tid = threading.get_ident()
        cb = self.callbacks.get(tid)
        if cb and data.strip():
            cb(data)
        self.old_stdout.write(data)
        
    def flush(self):
        self.old_stdout.flush()

ts_stdout = ThreadSafeStdout(sys.stdout)
sys.stdout = ts_stdout

app = FastAPI(title="Contract Intelligence Suite API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)
UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

class QueryRequest(BaseModel):
    question: str
    
# Cache the full portfolio results for querying
PORTFOLIO_RESULTS_CACHE = None

def _load_portfolio():
    global PORTFOLIO_RESULTS_CACHE
    output_path = OUTPUT_DIR / "500_results.json"
    if output_path.exists():
        with open(output_path, "r") as f:
            try:
                PORTFOLIO_RESULTS_CACHE = json.load(f)
            except json.JSONDecodeError:
                PORTFOLIO_RESULTS_CACHE = []
    else:
        PORTFOLIO_RESULTS_CACHE = []
    return PORTFOLIO_RESULTS_CACHE

@app.on_event("startup")
def startup_event():
    _load_portfolio()

@app.get("/api/portfolio")
def get_portfolio():
    # Attempt to fetch stats from Databricks Unity Catalog
    db_stats = get_portfolio_stats()
    
    _load_portfolio()
    local_count = len(PORTFOLIO_RESULTS_CACHE) if PORTFOLIO_RESULTS_CACHE else 0
    
    # Merge stats
    stats = {
        "databricks_active": bool(os.environ.get("DATABRICKS_SERVER_HOSTNAME")),
        "local_contracts_count": local_count,
        "databricks_contracts_count": db_stats.get("total_contracts", 0),
        "risk_breakdown": db_stats.get("risk_breakdown", {})
    }
    
    # If databricks query failed or returned 0 but we have local files, infer risk breakdown from local
    if not stats["risk_breakdown"] and local_count > 0:
        local_risks = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
        for r in PORTFOLIO_RESULTS_CACHE:
            risks = r.get("extracted_fields", {}).get("key_risks", [])
            level = "HIGH" if len(risks) > 2 else ("MEDIUM" if len(risks) > 0 else "LOW")
            local_risks[level] += 1
        stats["risk_breakdown"] = local_risks
        
    return stats

@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not file.filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")
        
    file_path = UPLOAD_DIR / file.filename
    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)
        
    # Run the pipeline (this also syncs to databricks if configured in main.py)
    try:
        results = run_pipeline([file_path], OUTPUT_DIR / "results.json")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
        
    # Reload local cache
    _load_portfolio()
    
    # Find specific result
    target_result = next((r for r in results if r["file_name"] == file.filename), None)
    return {"status": "success", "extracted": target_result}

@app.post("/api/upload_stream")
async def upload_pdf_stream(file: UploadFile = File(...)):
    if not file.filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")
        
    file_path = UPLOAD_DIR / file.filename
    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)

    q = queue.Queue()
    
    def log_callback(msg: str):
        # We only really care about lines with semantic tags like [parser], [done], or agent logs
        # But we'll stream everything non-empty
        chunks = msg.split('\n')
        for c in chunks:
            c = c.strip()
            if c:
                q.put({"type": "log", "data": c})
    
    def worker():
        tid = threading.get_ident()
        ts_stdout.callbacks[tid] = log_callback
        try:
            results = run_pipeline([file_path], OUTPUT_DIR / "results.json")
            _load_portfolio()
            target_result = next((r for r in results if r["file_name"] == file.filename), None)
            q.put({"type": "result", "data": target_result})
        except Exception as e:
            q.put({"type": "error", "data": str(e)})
        finally:
            if tid in ts_stdout.callbacks:
                del ts_stdout.callbacks[tid]
            q.put(None) # EOF
            
    threading.Thread(target=worker).start()
    
    def event_stream():
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"
            
    return StreamingResponse(event_stream(), media_type="text/event-stream")

@app.post("/api/query")
def chat_query(req: QueryRequest):
    results = _load_portfolio()
    if not results:
        raise HTTPException(status_code=400, detail="No contracts processed yet. Upload a PDF first.")
        
    answer, _ = query(req.question, results, [])
    return {"answer": answer}
