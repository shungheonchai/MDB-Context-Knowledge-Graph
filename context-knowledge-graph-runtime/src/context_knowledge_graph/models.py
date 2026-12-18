from datetime import UTC, datetime

DOMAINS = {
    "claim": ("claims", "claims_context", "claimRef"),
    "member": ("members", "members_context", "memberRef"),
    "drug": ("drugs", "drugs_context", "drugRef"),
    "plan": ("plans", "plans_context", "planRef"),
    "pa": ("prior_authorizations", "prior_authorizations_context", "priorAuthorizationRef"),
}


def now() -> str:
    return datetime.now(UTC).isoformat()
