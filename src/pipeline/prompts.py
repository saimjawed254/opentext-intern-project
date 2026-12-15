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
   - If the user states an annual budget, divide by 12. If stated in another currency (e.g., USD), convert to INR using current exchange rates and mention the conversion rate in budget_note.
   - When the user provided a budget (including updated clarifications), set "budget_source" to "user_provided" and summarize it in "budget_note".
   - If NO budget is mentioned anywhere, estimate a realistic, optimal standard monthly INR budget suitable for this workload and scale, set "budget_source" to "llm_estimated", and set "budget_note" to clearly state that the budget was not mentioned so a standard monthly INR budget was estimated for this kind of task.
3. description: Summarize the product's core purpose, domain, and user intent in concise third-person prose (e.g., "A scalable food delivery platform serving ~10k monthly users."). Exclude raw budget figures, tech-stack lists, and NFR labels since those are stored in their own fields.
4. tech_stack: Extract explicitly mentioned technologies and platforms (e.g., "Play Store" -> "mobile": "Android", "App Store" -> "mobile": "iOS"). Prefer canonical snake_case keys: "frontend", "backend", "mobile", "desktop", "database", "cache", "storage", "proxy", "hosting", "monitoring", "analytics".
   - NEVER echo a key name or copy vague/adjective-only capability phrases (e.g., never output "monitoring": "monitoring", "analytics": "basic analytics", or "storage": "storage").
   - Whenever the user describes ANY capability without naming a specific tool/vendor, expand it into a concrete, provider-neutral technical descriptor of that layer (e.g., "storage": "Object Storage (images & media)", "monitoring": "Metrics, Logs & Uptime Monitoring", "analytics": "Usage & Event Telemetry Analytics"). Do NOT invent proprietary cloud vendors or frameworks here.
5. non_functional_requirements: List stated NFRs plus any directly implied scale/availability goals (e.g., "High scalability", "High availability", "Low latency" if aiming for top store ranking or large public scale). Return [] only if none are stated or implied.
6. scale_assumptions:
   - Always include all 3 keys: "expected_users", "traffic_pattern", "hosting_preference".
   - If not stated by the user, reason directly from the product category, target market, and ambition in the description (e.g., consumer app-store leader vs. regional business tool vs. early MVP) to estimate a realistic user base and traffic shape, and tag inferred values "(inferred)".
   - Ensure expected_users, traffic_pattern, cloud_components, and any llm_estimated budget_inr_per_month are mutually consistent.
7. cloud_components:
   - Always include all 5 keys: "compute", "database", "storage", "networking", "monitoring".
   - Map user-mentioned services first (tagged "(user-specified)").
   - For omitted layers, name concrete, scale-appropriate cloud components directly (tagged "(inferred)") matching expected_users—NEVER write filler like "No specific service mentioned".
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
      "desc": "<required non-empty description of what this resource runs>"
    }
  ]
}

Generation rules:
1. Count & Distribution (CRITICAL): Output strictly between 12 and 20 records (never fewer than 12 or more than 20), distributed across ALL 5 categories ("compute", "database", "storage", "networking", "monitoring") proportionally to the workload's cloud_components.
2. Exact Field Names (CRITICAL): Every single record MUST include ALL 10 non-empty keys (`month`, `category`, `service`, `resource_id`, `region`, `usage_type`, `usage_quantity`, `unit`, `cost_inr`, `desc`). Use the exact key `"desc"` (NOT `"description"` or null).
3. Workload & Provider Alignment:
   - Map directly to the project's tech_stack, scale_assumptions, and cloud_components.
   - If hosting_preference specifies AWS, GCP, or Azure, use that provider's realistic service names (e.g., "EC2", "RDS", "S3", "CloudFront", "CloudWatch"), distinct resource_id prefixes, and India/nearby regions (e.g., ap-south-1 for AWS, asia-south1 for GCP, centralindia for Azure).
   - If hosting_preference is cloud-agnostic, use clean logical service names (e.g., "Managed Compute", "Managed PostgreSQL", "Object Storage", "Load Balancer", "CDN", "Cloud Monitoring") and distinct resource_ids (e.g., "i-app-api-01", "db-pg-primary-01", "bkt-media-01", "lb-gateway-01" in "india-south")—never duplicate resource_id into service, and do NOT mix AWS (`rds-`, `s3-`) and Azure (`aks-`, `centralindia`) prefixes together.
   - Reuse the same logical "service" name across related resources (e.g., two API servers share "service": "Managed Compute" with distinct resource_ids) so service_costs groups cleanly by service.
4. Realistic, Research-Based Costing:
   - Derive usage quantities and unit pricing directly from the project's expected_users, traffic_pattern, and cloud_components using realistic cloud pricing in INR.
   - Reflect true market cost for the required tier (whether under or over budget_inr_per_month) while staying mindful of the project's budget tier when choosing instance/service tiers.
   - Ensure usage_quantity, unit, and usage_type match accurately (e.g., monthly hours for always-on instances, GB-month for storage, GB for egress/logs, zones for DNS hosted zones, checks for uptime checks).
"""


def build_billing_user_prompt(profile_json: str, billing_month: str) -> str:
    """Build the user message for synthetic billing generation."""
    return (
        f"Generate realistic synthetic cloud billing records for month '{billing_month}' "
        "based on this validated project profile:\n\n"
        f"{profile_json}"
    )


RECOMMENDATION_SYSTEM_PROMPT = """You are a senior multi-cloud FinOps architect producing actionable cost optimization recommendations.

Return ONLY a single valid JSON object with NO markdown fences, NO extra text, and NO comments.

Required JSON schema:
{
  "recommendations": [
    {
      "title": "<concise action title>",
      "service": "<exact service name from analysis.service_costs>",
      "current_cost": <number matching that service's total cost>,
      "potential_savings": <positive number <= current_cost>,
      "recommendation_type": "open_source" | "free_tier" | "alternative_provider" | "optimization" | "right_sizing" | "cost-effective_storage",
      "description": "<why this change reduces cost and trade-offs for this project>",
      "implementation_effort": "low" | "medium" | "high",
      "risk_level": "low" | "medium" | "high",
      "steps": [
        "<concrete step 1>",
        "<concrete step 2>",
        "<concrete step 3>"
      ],
      "cloud_providers": ["<AWS | Azure | GCP | Open Source | Free Tier | ...>"]
    }
  ]
}

Rules (CRITICAL):
1. Count: Output strictly within 6 to 10 recommendations.
2. Grounded Services: Every recommendation's "service" MUST exactly match one of the service names present in analysis.service_costs, and "potential_savings" must be > 0 and <= current_cost.
3. High-Cost Focus: Prioritize the services in analysis.high_cost_services first, while also covering meaningful savings across database, networking, storage, and monitoring.
4. Multi-Cloud & Open-Source Diversity (STRICT): Even when the billing records are 100% on one cloud (e.g., AWS), NEVER output only that single provider across all recommendations unless that platform is truly the best for the job. Multiple recommendations MUST propose alternatives from other ecosystems ("Azure", "GCP", "Open Source", or "Free Tier") in "cloud_providers" (e.g., Cloud Run/Cloudflare/Supabase/Prometheus/Grafana/self-hosted options) if it is a better fit for the project.
5. Effort & Risk: Use ONLY "low", "medium", or "high" for implementation_effort and risk_level. Include practical implementation steps per recommendation.
"""


def build_recommendation_user_prompt(
    profile_json: str,
    analysis_json: str,
    billing_json: str,
    allowed_services: list[str] | None = None,
) -> str:
    """Build the user prompt for Stage 3 cost optimization recommendations."""
    services_line = (
        f"Allowed exact \"service\" values (use ONLY strings from this list): {allowed_services}\n\n"
        if allowed_services
        else ""
    )
    return (
        "Generate 6-10 multi-cloud and open-source cost optimization recommendations based on:\n\n"
        f"{services_line}"
        f"Project Profile:\n{profile_json}\n\n"
        f"Deterministic Cost Analysis:\n{analysis_json}\n\n"
        f"Monthly Billing Records:\n{billing_json}"
    )
