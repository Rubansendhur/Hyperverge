"""
contract_intelligence/schema_registry.py

Dynamically maps contract types to specific schema extraction definitions.
"""

import re
import json

CONTRACT_TYPE_REGISTRY = {
    # ── 1. AFFILIATE / MARKETING ──────────────────────────────────────────
    "affiliate_agreement": {
        "label_patterns": [
            r'aff?ili?at|affliat', r'marketing\s+affiliate', r'business\s+affiliate',
            r'chase\s+affiliate', r'charter\s+affiliate',
        ],
        "key_fields": [
            "commission_rate", "payment_terms", "audit_rights",
            "non_compete", "non_solicitation", "termination_notice",
            "governing_law", "jurisdiction", "indemnification", 
            "liability_cap", "confidentiality",
        ],
        "extra_schema": """
  "commission_rate":     "string — commission % or flat fee, or null",
  "cookie_duration":     "string — tracking cookie lifespan if mentioned, or null",
  "exclusivity":         "PRESENT | ABSENT",
"""
    },

    # ── 2. AGENCY ─────────────────────────────────────────────────────────
    "agency_agreement": {
        "label_patterns": [
            r'agency\s+agreement', r'exclusive\s+agency',
            r'biopure.*agency', r'el\s+banco.*agency', r'micoa\s+agency',
        ],
        "key_fields": [
            "agency_scope", "compensation", "termination_notice",
            "governing_law", "indemnification",
        ],
        "extra_schema": """
  "agency_scope":        "string — scope of agent's authority, or null",
  "compensation":        "string — agent compensation structure, or null",
  "exclusivity":         "PRESENT | ABSENT",
"""
    },

    # ── 3. DISTRIBUTION / RESELLER ────────────────────────────────────────
    "distribution_agreement": {
        "label_patterns": [
            r'distribut', r'reseller', r'remarketing',
            r'selling\s+agreement', r'non.exclusive\s+distribut',
            r'automotive.*distribut',
            r'sales.*marketing.*distribution',
            r'joint\s+supply.*marketing',
        ],
        "key_fields": [
            "territory", "exclusivity", "minimum_purchase",
            "pricing_terms", "competing_products", "payment_terms",
            "governing_law", "termination_notice",
        ],
        "extra_schema": """
  "territory":           "string — distribution territory, or null",
  "exclusivity":         "PRESENT | ABSENT",
  "minimum_purchase":    "string — minimum purchase commitment, or null",
  "pricing_terms":       "string — pricing or discount structure, or null",
  "competing_products":  "PRESENT | ABSENT — restriction on competing products",
  "sell_through_rights": "string — post-termination sell-through rights, or null",
"""
    },

    # ── 4. LICENSE ────────────────────────────────────────────────────────
    "license_agreement": {
        "label_patterns": [
            r'license\s+agreement', r'licensing\s+agreement',
            r'exclusive\s+license', r'end.user\s+license',
            r'software\s+license', r'product\s+license',
            r'media\s+license', r'trademark\s+license',
            r'content\s+license', r'development\s+license',
            r'subscription\s+license', r'outsourcing\s+license',
            r'kubient\s+license', r'program\s+content\s+license',
            r'video.on.demand.*license',
            r'consulting\s+and\s+licensing',
            r'license.*development.*commercializ',
            r'license.*development',
        ],
        "key_fields": [
            "license_scope", "exclusivity", "royalty_rate",
            "sublicensing_rights", "ip_ownership", "payment_terms",
            "governing_law", "audit_rights",
        ],
        "extra_schema": """
  "license_scope":       "string — what is being licensed, or null",
  "exclusivity":         "PRESENT | ABSENT",
  "royalty_rate":        "string — royalty % or flat fee, or null",
  "sublicensing_rights": "PRESENT | ABSENT — right to sublicense",
  "ip_ownership":        "string — who owns improvements/derivatives, or null",
  "field_of_use":        "string — field of use restrictions, or null",
"""
    },

    # ── 5. CONSULTING / SERVICES ──────────────────────────────────────────
    "services_agreement": {
        "label_patterns": [
            r'consulting\s+agreement', r'service\s+agreement',
            r'services\s+agreement', r'master\s+services',
            r'servicing\s+agreement', r'advisory',
            r'brett\s+haumann', r'transition\s+services',
            r'customization.*maintenance', r'global\s+maintenance',
            r'master\s+operation.*maintenance',
            r'operation.*maintenance',
            r'network.*outsourcing', r'outsourcing',
            r'software\s+development',
        ],
        "key_fields": [
            "deliverables", "payment_terms", "ip_ownership",
            "non_compete", "non_solicitation", "audit_rights",
            "governing_law", "indemnification", "liability_cap",
        ],
        "extra_schema": """
  "deliverables":        "string — key deliverables or work product, or null",
  "ip_ownership":        "string — who owns work product created, or null",
  "milestone_payments":  "PRESENT | ABSENT",
  "acceptance_criteria": "PRESENT | ABSENT — defined acceptance criteria",
"""
    },

    # ── 6. DEVELOPMENT ────────────────────────────────────────────────────
    "development_agreement": {
        "label_patterns": [
            r'develop\w+\s+agreement', r'co.development',
            r'joint\s+development', r'development\s+and\s+option',
            r'product\s+development',
            r'sponsorship\s+and\s+development',
        ],
        "key_fields": [
            "development_scope", "ip_ownership", "milestone_payments",
            "payment_terms", "exclusivity", "governing_law",
            "indemnification", "audit_rights",
        ],
        "extra_schema": """
  "development_scope":   "string — what is being developed, or null",
  "ip_ownership":        "string — ownership of developed IP, or null",
  "milestone_payments":  "PRESENT | ABSENT",
  "option_rights":       "string — any option to acquire/license results, or null",
  "exclusivity":         "PRESENT | ABSENT",
"""
    },

    # ── 7. FRANCHISE ─────────────────────────────────────────────────────
    "franchise_agreement": {
        "label_patterns": [
            r'franchise\s+agreement', r'master\s+franchise',
            r'gas\s+franchise',
        ],
        "key_fields": [
            "territory", "royalty_rate", "franchise_fee",
            "renewal_terms", "brand_standards", "training_obligation",
            "minimum_performance", "governing_law", "indemnification",
        ],
        "extra_schema": """
  "territory":           "string — geographic territory granted, or null",
  "royalty_rate":        "string — ongoing royalty rate, or null",
  "franchise_fee":       "string — initial franchise fee, or null",
  "renewal_terms":       "string — renewal conditions and fees, or null",
  "brand_standards":     "PRESENT | ABSENT",
  "training_obligation": "PRESENT | ABSENT",
  "minimum_performance": "string — minimum sales or performance requirements, or null",
  "operations_manual":   "PRESENT | ABSENT",
"""
    },

    # ── 8. CO-BRANDING / MARKETING ────────────────────────────────────────
    "co_branding_agreement": {
        "label_patterns": [
            r'co.brand', r'co.promotion', r'co.hosting',
            r'promotion\s+agreement', r'marketing\s+agreement',
            r'joint.*marketing', r'endorsement',
            r'sponsorship', r'beverage\s+agreement',
            r'manifest.*co.brand',
            r'home\s+co.brand',
            r'product.*co.brand',
            r'advertising',
        ],
        "key_fields": [
            "brand_license_scope", "revenue_share", "approval_rights",
            "exclusivity", "marketing_obligations", "ip_ownership",
            "governing_law", "indemnification",
        ],
        "extra_schema": """
  "brand_license_scope": "string — brand elements licensed, or null",
  "revenue_share":       "string — revenue sharing arrangement, or null",
  "approval_rights":     "PRESENT | ABSENT — approval required for brand usage",
  "exclusivity":         "PRESENT | ABSENT",
  "marketing_obligations":"string — joint marketing commitments, or null",
  "morality_clause":     "PRESENT | ABSENT",
"""
    },

    # ── 9. SUPPLY / MANUFACTURING ─────────────────────────────────────────
    "supply_agreement": {
        "label_patterns": [
            r'supply\s+agreement', r'supply\s+contract',
            r'master\s+supply', r'manufacturing\s+agreement',
            r'manufacturing.*supply', r'manufacturing\s+outsourcing',
            r'joint\s+supply', r'quality\s+agreement',
        ],
        "key_fields": [
            "product_scope", "pricing_terms", "minimum_order",
            "delivery_terms", "quality_standards", "payment_terms",
            "governing_law", "indemnification", "liability_cap",
        ],
        "extra_schema": """
  "product_scope":       "string — products or materials covered, or null",
  "pricing_terms":       "string — pricing structure or formula, or null",
  "minimum_order":       "string — minimum order quantities, or null",
  "delivery_terms":      "string — delivery obligations and timelines, or null",
  "quality_standards":   "PRESENT | ABSENT",
  "price_adjustment":    "PRESENT | ABSENT — price adjustment mechanism",
"""
    },

    # ── 10. IP AGREEMENTS ─────────────────────────────────────────────────
    "ip_agreement": {
        "label_patterns": [
            r'intellectual\s+property', r'ip\s+rights',
            r'non.disclosure.*non.competition',
            r'collaboration\s+agreement',
            r'cooperation\s+agreement',
            r'strategic\s+alliance',
        ],
        "key_fields": [
            "ip_ownership", "license_scope", "confidentiality",
            "non_compete", "non_solicitation", "governing_law",
            "audit_rights",
        ],
        "extra_schema": """
  "ip_ownership":        "string — ownership allocation of IP, or null",
  "license_back":        "PRESENT | ABSENT — license back to originating party",
  "disclosure_obligations":"string — IP disclosure requirements, or null",
  "prosecution_rights":  "string — who controls patent prosecution, or null",
"""
    },

    # ── 11. FINANCIAL / LOAN ──────────────────────────────────────────────
    "financial_agreement": {
        "label_patterns": [
            r'loan\s+agreement', r'credit\s+agreement',
            r'financing\s+agreement', r'stock\s+purchase',
            r'asset\s+purchase', r'acquisition\s+agreement',
            r'subscription\s+agreement',
            r'transfer.*servicing',
            r'unconditional.*capital',
            r'separation\s+agreement',
        ],
        "key_fields": [
            "loan_amount", "interest_rate", "repayment_terms",
            "security_interest", "default_triggers", "governing_law",
            "indemnification",
        ],
        "extra_schema": """
  "loan_amount":         "string — principal amount, or null",
  "interest_rate":       "string — interest rate and type, or null",
  "repayment_terms":     "string — repayment schedule, or null",
  "security_interest":   "PRESENT | ABSENT",
  "default_triggers":    "string — events of default, or null",
  "prepayment_penalty":  "PRESENT | ABSENT",
"""
    },

    # ── 12. HOSTING / TECHNOLOGY ──────────────────────────────────────────
    "hosting_agreement": {
        "label_patterns": [
            r'hosting\s+agreement', r'web\s+hosting',
            r'online\s+hosting', r'visp.*hosting',
            r'electronic\s+commerce', r'end\s+user\s+agreement',
            r'content\s+distribution',
        ],
        "key_fields": [
            "service_levels", "uptime_guarantee", "data_ownership",
            "payment_terms", "governing_law", "liability_cap",
            "termination_notice",
        ],
        "extra_schema": """
  "uptime_guarantee":    "string — SLA uptime commitment, or null",
  "data_ownership":      "string — who owns hosted data, or null",
  "service_levels":      "PRESENT | ABSENT — defined SLA metrics",
  "disaster_recovery":   "PRESENT | ABSENT",
"""
    },

    # ── 13. TRANSPORTATION / GAS ──────────────────────────────────────────
    "transportation_agreement": {
        "label_patterns": [
            r'transportation\s+agreement', r'road\s+transportation',
            r'gas\s+transportation', r'telkom',
            r'vgsl',
        ],
        "key_fields": [
            "service_scope", "pricing_terms", "payment_terms",
            "governing_law", "liability_cap", "termination_notice",
        ],
        "extra_schema": """
  "service_scope":       "string — transportation scope or routes, or null",
  "rate_structure":      "string — pricing or tariff structure, or null",
  "capacity_commitment": "string — volume or capacity commitments, or null",
"""
    },

    # ── 14. JOINT VENTURE ─────────────────────────────────────────────────
    "joint_venture_agreement": {
        "label_patterns": [
            r'joint\s+venture',
            r'joint\s+filing',
        ],
        "key_fields": [
            "venture_scope", "ownership_split", "governance",
            "capital_contributions", "profit_sharing",
            "governing_law", "exit_rights",
        ],
        "extra_schema": """
  "venture_scope":       "string — purpose and scope of JV, or null",
  "ownership_split":     "string — equity split between parties, or null",
  "capital_contributions":"string — required capital contributions, or null",
  "profit_sharing":      "string — profit and loss allocation, or null",
  "exit_rights":         "string — buyout or exit provisions, or null",
  "governance":          "string — decision-making structure, or null",
"""
    },
}

COMMON_CLAUSE_SCHEMA = {
    "governing_law":         '"PRESENT | ABSENT | REDACTED"',
    "governing_law_state":   '"string — e.g. \'Delaware\', \'Maryland\', or null"',
    "jurisdiction":          '"string — city/state/country for disputes, or null"',
    "payment_terms":         '"string — summary of payment terms, or null"',
    "notice_period":         '"string — e.g. \'30 days written notice\', or null"',
    "termination_notice":    '"string — notice required to terminate, or null"',
    "indemnification":       '"PRESENT | ABSENT | REDACTED"',
    "audit_rights":          '"PRESENT | ABSENT | REDACTED"',
    "non_compete":           '"PRESENT | ABSENT | REDACTED"',
    "non_solicitation":      '"PRESENT | ABSENT | REDACTED"',
    "confidentiality":       '"PRESENT | ABSENT | REDACTED"',
    "liability_cap":         '"PRESENT | ABSENT | REDACTED"',
    "liability_cap_amount":  '"string — e.g. \'$1,000,000\', \'2x fees paid\', or null"',
}

BASE_FIELDS_SCHEMA = """
  "contract_type":         "string — e.g. Service Agreement, License Agreement, Affiliate Agreement",
  "parties":               ["Party A name", "Party B name"],
  "effective_date":        "string or null",
  "contract_term":         "string — e.g. '1 year, auto-renews', 'perpetual', or null",
  "key_risks":             ["list of up to 3 notable risk clauses or unusual terms"],
  "extraction_warnings":   ["any fields where confidence is LOW or text was ambiguous"]
"""

BASE_FIELDS = [
    "contract_type",
    "parties",
    "effective_date",
    "contract_term",
    "key_risks",
    "extraction_warnings"
]

def detect_contract_type(label: str) -> str:
    """Return the ID of the contract type by matching regex patterns against raw_label."""
    if not label:
        return "generic_agreement"

    label_lower = label.lower()
    for type_id, config in CONTRACT_TYPE_REGISTRY.items():
        for pattern in config.get("label_patterns", []):
            if re.search(pattern, label_lower):
                return type_id

    return "generic_agreement"

def get_dynamic_schema(type_id: str) -> tuple[str, list[str]]:
    """
    Given a type_id, returns:
      1. schema_str (JSON string representation of extraction schema)
      2. canonical_fields (List of all field names included in this schema)
    """
    schema_parts = ["{", BASE_FIELDS_SCHEMA.strip()]
    
    canonical_fields = list(BASE_FIELDS)
    
    config = CONTRACT_TYPE_REGISTRY.get(type_id, {})
    
    # Generic agreement fallback if not found
    if not config:
        # Just use generic typical clauses
        config = {
            "key_fields": [
                "governing_law", "jurisdiction", "payment_terms",
                "notice_period", "termination_notice", "indemnification",
                "audit_rights", "non_compete", "non_solicitation", "confidentiality",
                "liability_cap"
            ],
            "extra_schema": ""
        }

    key_fields = config.get("key_fields", [])

    # ── UNIVERSAL FIELDS ────────────────────────────────────────────────────────
    # ALL COMMON_CLAUSE_SCHEMA fields are injected into EVERY contract type's
    # schema regardless of what the per-type key_fields list says.
    # Type-specific key_fields then add the extra type-specific fields on top.
    # This matches pre-refactoring behaviour where every contract always produced
    # governing_law, indemnification, audit_rights, non_compete, payment_terms etc.
    universal_fields = list(COMMON_CLAUSE_SCHEMA.keys())
    # Always include paired helpers
    if "liability_cap" in universal_fields and "liability_cap_amount" not in universal_fields:
        universal_fields.append("liability_cap_amount")
    if "governing_law" in universal_fields and "governing_law_state" not in universal_fields:
        universal_fields.append("governing_law_state")
    if "notice_period" not in universal_fields:
        universal_fields.append("notice_period")

    for field in universal_fields:
        schema_parts.append(f'  "{field}": {COMMON_CLAUSE_SCHEMA.get(field, chr(34) + "string or null" + chr(34))},')

    # ── TYPE-SPECIFIC ADDITIONAL FIELDS ─────────────────────────────────────────
    # These are fields unique to the detected contract type (e.g. commission_rate
    # for affiliate agreements, royalty_rate for license agreements).
    for field in key_fields:
        if field not in universal_fields and field in COMMON_CLAUSE_SCHEMA:
            schema_parts.append(f'  "{field}": {COMMON_CLAUSE_SCHEMA[field]},')
        
    # Remove trailing comma on last item before extra fields (if no extra fields, wait - 
    # it's JSON schema block, extra fields might not have commas correctly aligned so 
    # let's be careful. The model's json responses handles mild trailing commas usually but we should try.)

    extra_schema = config.get("extra_schema", "").strip()
    if extra_schema:
        schema_parts.append(extra_schema)
        # Parse extra schema lines to find canonical fields
        # This regex matches lines like: "commission_rate": "string..."
        parser_regex = r'"([^"]+)":'
        for match in re.finditer(parser_regex, extra_schema):
            field_name = match.group(1)
            if field_name not in canonical_fields and field_name not in key_fields:
                canonical_fields.append(field_name)

    schema_parts.append("}")
    schema_str = "\n".join(schema_parts)
    
    # Cleanup trailing commas before closing braces if possible
    schema_str = re.sub(r',\s*\}', '\n}', schema_str)

    canonical_fields.extend(key_fields)
    # Deduplicate while preserving order
    unique_fields = []
    seen = set()
    for field in canonical_fields:
        if field not in seen:
            unique_fields.append(field)
            seen.add(field)

    return schema_str, unique_fields

