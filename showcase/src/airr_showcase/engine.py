"""Pure, deterministic classification and explicit review precedence. No model prompts."""

from dataclasses import asdict, dataclass

from .contracts import Policy


@dataclass(frozen=True)
class Classification:
    category: str
    priority: str
    score: float
    explanation: str
    mode: str = "rules"

    def to_dict(self):
        return asdict(self)


def classify(subject: str, message: str) -> Classification:
    text = (subject + " " + message).casefold()
    priority = (
        "high" if any(word in text for word in ["urgent", "outage", "security"]) else "normal"
    )
    for category, terms, score in [
        ("billing", ["invoice", "billing", "refund", "chargeback"], 0.97),
        ("support", ["error", "login", "broken", "outage"], 0.93),
        ("sales", ["pricing", "quote", "subscription"], 0.91),
    ]:
        if any(term in text for term in terms):
            return Classification(
                category, priority, score, f"Matched the {category} keyword rule."
            )
    return Classification("other", priority, 0.6, "No specific keyword rule matched.")


def evaluate(policy: Policy, subject: str, message: str, result: Classification) -> dict:
    text = (subject + " " + message).casefold()
    if any(word in text for word in policy.manual_keywords):
        return {"action": "manual", "reason": "A human-review phrase matched; manual review wins."}
    eligible = (
        result.category in policy.categories
        and result.priority in policy.priorities
        and result.score >= policy.minimum_score
    )
    if eligible:
        return {
            "action": "auto_approve",
            "reason": "Category, priority and rule score meet the policy.",
        }
    return {
        "action": "manual",
        "reason": "The automatic approval conditions were not all satisfied.",
    }
