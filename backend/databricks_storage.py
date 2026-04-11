import os
import json
from databricks import sql

def get_connection():
    hostname = os.environ.get("DATABRICKS_SERVER_HOSTNAME")
    http_path = os.environ.get("DATABRICKS_HTTP_PATH")
    token = os.environ.get("DATABRICKS_TOKEN")

    if not all([hostname, http_path, token]):
        return None

    return sql.connect(
        server_hostname=hostname,
        http_path=http_path,
        access_token=token
    )

def init_tables(cursor):
    cursor.execute("CREATE CATALOG IF NOT EXISTS main")
    cursor.execute("CREATE SCHEMA IF NOT EXISTS main.legal")
    
    # BRONZE: Raw Contracts
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS main.legal.bronze_contracts (
            contract_id STRING,
            file_hash STRING,
            file_name STRING,
            total_pages INT,
            section_count INT,
            section_style STRING,
            raw_agreement_label STRING,
            is_amendment BOOLEAN,
            has_redactions BOOLEAN,
            parties_raw STRING,
            raw_text STRING,
            ingestion_time TIMESTAMP
        )
    """)
    
    # SILVER: Parsed + Scored Sections
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS main.legal.silver_contract_sections (
            contract_id STRING,
            section_id STRING,
            section_text STRING,
            section_title STRING,
            importance_score DOUBLE,
            tier STRING
        )
    """)
    
    # GOLD: Extracted Intelligence (Hybrid Relational + JSON)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS main.legal.gold_contract_insights (
            contract_id STRING,
            contract_type_id STRING,
            contract_type STRING,
            is_amendment BOOLEAN,
            parties STRING,
            effective_date STRING,
            
            -- Hackathon explicit clauses
            governing_law STRING,
            jurisdiction STRING,
            indemnification STRING,
            audit_rights STRING,
            non_compete STRING,
            non_solicitation STRING,
            
            -- Hackathon explicit fields
            payment_terms STRING,
            notice_period STRING,
            termination_notice STRING,
            liability_cap STRING,
            
            -- Metadata
            included_fields_count INT,
            
            -- Advanced dynamic schema payload
            custom_fields_json STRING
        )
    """)

def save_bronze(contract_id: str, file_hash: str, file_name: str, total_pages: int, section_count: int, 
                section_style: str, raw_agreement_label: str, is_amendment: bool, has_redactions: bool, 
                parties_raw: str, raw_text: str) -> bool:
    try:
        conn = get_connection()
        if not conn: return False
        
        with conn.cursor() as cursor:
            init_tables(cursor)
            query = """INSERT INTO main.legal.bronze_contracts 
                       (contract_id, file_hash, file_name, total_pages, section_count, section_style, 
                        raw_agreement_label, is_amendment, has_redactions, parties_raw, raw_text, ingestion_time) 
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, current_timestamp())"""
            cursor.execute(query, (contract_id, file_hash, file_name, total_pages, section_count, section_style, 
                                   raw_agreement_label, is_amendment, has_redactions, parties_raw, raw_text))
        conn.close()
        return True
    except Exception as e:
        print(f"  [databricks] Error saving to Bronze: {e}")
        return False

def save_silver(contract_id: str, sections_summary: list) -> bool:
    try:
        conn = get_connection()
        if not conn: return False
        
        with conn.cursor() as cursor:
            init_tables(cursor)
            query = "INSERT INTO main.legal.silver_contract_sections (contract_id, section_id, section_text, section_title, importance_score, tier) VALUES (?, ?, ?, ?, ?, ?)"
            
            # Execute natively in one pass or loop
            for s in sections_summary:
                cursor.execute(query, (
                    contract_id,
                    str(s.get("id", "")),
                    str(s.get("text", "")),
                    str(s.get("title", "")),
                    float(s.get("score", 0.0)),
                    str(s.get("tier", ""))
                ))
                
        conn.close()
        return True
    except Exception as e:
        print(f"  [databricks] Error saving to Silver: {e}")
        return False
        
def save_gold(result: dict) -> bool:
    try:
        conn = get_connection()
        if not conn: return False
            
        with conn.cursor() as cursor:
            init_tables(cursor)
            
            contract_id = str(result.get("file_hash", ""))
            extracted = result.get("extracted_fields", {})
            
            def sql_val(v):
                if v is None or v == "None":
                    return None
                if isinstance(v, list):
                    return json.dumps(v)
                return str(v)
            
            # Base
            contract_type_id = sql_val(result.get("contract_type_id"))
            contract_type = sql_val(extracted.get("contract_type"))
            is_amendment = result.get("is_amendment", False)
            parties = sql_val(extracted.get("parties", []))
            effective_date = sql_val(extracted.get("effective_date"))
            
            # Hackathon Clauses
            governing_law = sql_val(extracted.get("governing_law"))
            jurisdiction = sql_val(extracted.get("jurisdiction", extracted.get("governing_law_state")))
            indemnification = sql_val(extracted.get("indemnification"))
            audit_rights = sql_val(extracted.get("audit_rights"))
            non_compete = sql_val(extracted.get("non_compete"))
            non_solicitation = sql_val(extracted.get("non_solicitation"))
            
            # Hackathon Fields
            payment_terms = sql_val(extracted.get("payment_terms"))
            notice_period = sql_val(extracted.get("notice_period", extracted.get("termination_notice")))
            termination_notice = sql_val(extracted.get("termination_notice"))
            liability_cap = sql_val(extracted.get("liability_cap"))
            
            included_fields_count = result.get("included_fields_count", 0)
            
            # Dynamic fields (everything else)
            schema_keys = {"contract_type", "parties", "effective_date", "governing_law", "governing_law_state", "jurisdiction", 
                           "indemnification", "audit_rights", "non_compete", "non_solicitation", "payment_terms", "notice_period", "termination_notice", "liability_cap"}
            custom_fields = {k: v for k, v in extracted.items() if k not in schema_keys}
            custom_fields_json = json.dumps(custom_fields)
            
            query = """INSERT INTO main.legal.gold_contract_insights 
                       (contract_id, contract_type_id, contract_type, is_amendment, parties, effective_date, governing_law, jurisdiction, indemnification, audit_rights, non_compete, non_solicitation, payment_terms, notice_period, termination_notice, liability_cap, included_fields_count, custom_fields_json) 
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
            cursor.execute(query, (contract_id, contract_type_id, contract_type, is_amendment, parties, effective_date, governing_law, jurisdiction, indemnification, audit_rights, non_compete, non_solicitation, payment_terms, notice_period, termination_notice, liability_cap, included_fields_count, custom_fields_json))
        conn.close()
        return True
    except Exception as e:
        print(f"  [databricks] Error saving to Gold: {e}")
        return False

def get_portfolio_stats() -> dict:
    try:
        conn = get_connection()
        if not conn: return {}
        
        stats = {}
        with conn.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) as total FROM main.legal.gold_contract_insights")
            row = cursor.fetchone()
            if row:
                stats['total_contracts'] = row[0]
        conn.close()
        return stats
    except Exception as e:
        print(f"  [databricks] Error fetching stats from Gold: {e}")
        return {}
