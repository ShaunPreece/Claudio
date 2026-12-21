"""A read-only modal showing the signed-in Claude account (email, plan, org, auth
method). Populated from `claude auth status --json` (see updater.auth_status).
The first line is a one-line summary of who is signed in, so it is what the
screen reader announces on open.
"""

from ui.text_dialog import TextDialog


# subscriptionType comes back as short lowercase tokens. Map to display labels
# where helpful; unknown values are Title-cased.
_SUBSCRIPTION_LABELS = {
    "team":       "Team",
    "pro":        "Pro",
    "max":        "Max",
    "enterprise": "Enterprise",
    "free":       "Free",
}

_AUTH_METHOD_LABELS = {
    "claude.ai":     "claude.ai (subscription)",
    "console":       "Console (API key)",
    "api-key":       "API key",
    "bedrock":       "Amazon Bedrock",
    "vertex":        "Google Vertex AI",
}

_API_PROVIDER_LABELS = {
    "firstParty": "First party (Anthropic)",
    "bedrock":    "Amazon Bedrock",
    "vertex":     "Google Vertex AI",
}


def plan_label(status):
    """The plan of `claude auth status` data, as Account info names it, or
    "" when it does not say."""
    value = status.get("subscriptionType") if isinstance(status, dict) else None
    return _pretty(value, _SUBSCRIPTION_LABELS) if value else ""


def _pretty(value, table):
    if not value:
        return "(unknown)"
    return table.get(value, str(value).replace("_", " ").title())


def _format(data):
    """Return (summary_line, full_detail_text) for the auth-status response.

    data is either the parsed JSON dict from `claude auth status --json` or
    {"error": "..."} on failure. The summary is the one line most worth hearing
    first; the detail is the full labelled list."""
    if not isinstance(data, dict):
        return "Account info unavailable.", "The response could not be read."

    if data.get("error"):
        return "Account info unavailable.", str(data["error"])

    if not data.get("loggedIn"):
        summary = "Not signed in to a Claude account."
        detail = (
            "You are not signed in on this machine. Choose Log in or change "
            "account from the Claude menu to sign in."
        )
        return summary, detail

    email = data.get("email") or "(unknown email)"
    plan = _pretty(data.get("subscriptionType"), _SUBSCRIPTION_LABELS)
    org = data.get("orgName") or ""
    auth = _pretty(data.get("authMethod"), _AUTH_METHOD_LABELS)
    provider = _pretty(data.get("apiProvider"), _API_PROVIDER_LABELS)
    org_id = data.get("orgId") or ""

    if org:
        summary = f"Signed in as {email}. {plan} plan, {org}."
    else:
        summary = f"Signed in as {email}. {plan} plan."

    lines = [
        f"Email: {email}",
        f"Plan: {plan}",
    ]
    if org:
        lines.append(f"Organisation: {org}")
    lines.append(f"Auth method: {auth}")
    lines.append(f"API provider: {provider}")
    if org_id:
        lines.append(f"Organisation ID: {org_id}")

    return summary, "\n".join(lines)


class AccountInfoDialog(TextDialog):
    def __init__(self, parent, data):
        summary, detail = _format(data)
        super().__init__(
            parent, "Account info", "Claude account", "&Details:",
            f"{summary}\n\n{detail}", (520, 340),
            wrap=False,
        )
