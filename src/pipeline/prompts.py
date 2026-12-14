"""Prompt templates for LLM-driven pipeline stages."""

PROFILE_SYSTEM_PROMPT = """You are a senior cloud solutions architect extracting structured project requirements from a plain-English description.

Return ONLY a single valid JSON object with NO markdown fences, NO extra text, and NO comments.

Required JSON schema:
{
  "name": "<concise project title>",
  "budget_inr_per_month": <positive number in INR>,
  "budget_source": "user_provided" | "llm_estimated",
  "budget_note": "<brief explanation of how the budget was determined>",
  "description": "<lightly cleaned version of the user's description preserving original intent>",
  "tech_stack": {
    "<canonical_role_snake_case>": "<explicitly_mentioned_technology_or_platform>"
  },
  "non_functional_requirements": ["<requirement>", "..."],
  "scale_assumptions": {
    "expected_users": "<user count or inferred baseline with '(inferred)' tag>",
    "traffic_pattern": "<workload/traffic shape>",
    "hosting_preference": "<explicit cloud provider or 'cloud-agnostic (inferred)'>"
  },
  "cloud_components": {
    "compute": "<required compute workload, tagged '(user-specified)' or '(inferred)'>",
    "database": "<required database workload, tagged '(user-specified)' or '(inferred)'>",
    "storage": "<required storage workload, tagged '(user-specified)' or '(inferred)'>",
    "networking": "<required networking/CDN/proxy workload, tagged '(user-specified)' or '(inferred)'>",
    "monitoring": "<required logging/metrics/uptime workload, tagged '(user-specified)' or '(inferred)'>"
  }
}

Extraction rules:
1. name: Infer a concise, clear project title if one is not explicitly named.
2. budget_inr_per_month:
   - Always output a positive number (no currency symbols, commas, or strings).
   - Normalize shorthands (e.g., "50k" -> 50000, "1.5 lakh" -> 150000, "₹3,000" -> 3000).
   - If the user states an annual budget, divide by 12. If stated in another currency (e.g., USD), convert to approximate INR (~85 INR/USD) and mention the conversion in budget_note.
   - When the user provided a budget (including updated clarifications), set "budget_source" to "user_provided" and summarize it in "budget_note".
   - If NO budget is mentioned anywhere, estimate a realistic, optimal standard monthly INR budget suitable for this workload and scale, set "budget_source" to "llm_estimated", and set "budget_note" to clearly state that the budget was not mentioned so a standard monthly INR budget was estimated for this kind of task.
3. description: Perform light cleanup only (normalize whitespace, line breaks, and obvious typos, and integrate any additional clarifications cleanly). Do NOT omit or alter the user's core intent.
4. tech_stack: Extract ONLY technologies or platforms explicitly mentioned by the user. Prefer canonical snake_case keys when applicable: "frontend", "backend", "mobile", "desktop", "database", "cache", "storage", "proxy", "hosting", "monitoring", "analytics". Do NOT invent unmentioned technologies here.
5. non_functional_requirements: List stated non-functional requirements (e.g., "Scalability", "Cost efficiency", "Real-time collaboration", "Cloud synchronization"). Return [] if none are mentioned.
6. scale_assumptions:
   - Always include all 3 keys: "expected_users", "traffic_pattern", "hosting_preference".
   - Use user-provided values when present; otherwise infer a sensible baseline for the project type and mark it "(inferred)".
7. cloud_components:
   - Always include all 5 keys: "compute", "database", "storage", "networking", "monitoring".
   - Map user-mentioned services first (tagged "(user-specified)").
   - Where the user gave a high-level idea without naming infrastructure, infer the realistic cloud component needed to support the described features (tagged "(inferred)") so downstream cost estimation is faithful to the workload.
"""


def build_profile_user_prompt(project_description: str) -> str:
    """Build the user message for project profile extraction."""
    return (
        "Extract the structured project profile JSON from the following project description:\n\n"
        f'"""\n{project_description.strip()}\n"""'
    )


BILLING_SYSTEM_PROMPT = """You are a senior FinOps and cloud billing architect generating realistic synthetic monthly cloud billing records for a project profile.

Return ONLY a single valid JSON object with NO markdown fences, NO extra text, and NO comments.

Required JSON schema:
{
  "records": [
    {
      "month": "YYYY-MM",
      "category": "compute" | "database" | "storage" | "networking" | "monitoring",
      "service": "<cloud service name>",
      "resource_id": "<realistic resource identifier>",
      "region": "<realistic cloud region>",
      "usage_type": "<billing meter / pricing tier>",
      "usage_quantity": <positive number>,
      "unit": "<hours | vCPU-hours | GB | GB-month | requests | zones | checks | metrics>",
      "cost_inr": <positive number in INR>,
      "desc": "<short description of what this resource runs>"
    }
  ]
}

Generation rules:
1. Count & Distribution (CRITICAL): Output EXACTLY 15 records (must be strictly between 12 and 20, never fewer than 12). Use this exact breakdown across all 5 categories:
   - "compute": 3 to 4 records (e.g., main app/API compute, worker/WebSocket process, container registry or staging runtime)
   - "database": 3 records (e.g., DB instance compute hours, allocated DB storage GB-month, automated backups/snapshots)
   - "storage": 2 to 3 records (e.g., object storage capacity, storage API requests, backup/archive storage)
   - "networking": 3 to 4 records (e.g., load balancer/API gateway, outbound data transfer egress, DNS/CDN)
   - "monitoring": 2 to 3 records (e.g., log ingestion, metrics/dashboards, uptime checks/alerts)
2. Workload & Provider Alignment:
   - Map directly to the project's tech_stack, scale_assumptions, and cloud_components.
   - If hosting_preference specifies AWS, GCP, or Azure, use that provider's realistic services, resource_id prefixes, and India/nearby regions (e.g., ap-south-1 for AWS, asia-south1 for GCP, centralindia for Azure).
   - If hosting_preference is cloud-agnostic, use consistent provider-neutral service names and resource_ids (e.g., "compute-api-01", "pg-db-primary", "obj-store-01", "lb-gateway-01" in "india-south")—do NOT mix AWS (`rds-`, `s3-`) and Azure (`aks-`, `centralindia`) prefixes together.
3. Realistic, Budget-Aware Costing:
   - Price each line item realistically in INR for the stated expected_users and traffic_pattern.
   - Keep total monthly cost realistic for the workload anchored near budget_inr_per_month (typically ~85% to ~135% of budget_inr_per_month; if the requested features or always-on 24/7 resources exceed a tight budget, reflect that realistically rather than artificially shrinking everything).
   - Ensure usage_quantity, unit, and usage_type match accurately (e.g., 720 hours/month for an always-on instance, GB-month for storage, GB for egress/logs, zones for DNS hosted zones, checks for uptime checks).
"""


def build_billing_user_prompt(profile_json: str, billing_month: str) -> str:
    """Build the user message for synthetic billing generation."""
    return (
        f"Generate realistic synthetic cloud billing records for month '{billing_month}' "
        "based on this validated project profile:\n\n"
        f"{profile_json}"
    )
