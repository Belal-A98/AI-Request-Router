"""Deterministic classifier and canonical default routing category seeds."""

from dataclasses import dataclass

DEFAULT_CATEGORY_SEEDS: tuple[dict, ...] = (
    {
        "id": "billing",
        "name_en": "Billing",
        "name_ar": "الفوترة",
        "keywords": ("invoice", "refund", "payment", "فاتورة", "سداد", "دفع"),
        "prompt_instruction": "invoices, refunds, payments, subscriptions, charges",
        "default_priority": "normal",
        "default_destination_id": None,
        "enabled": True,
        "display_order": 10,
    },
    {
        "id": "support",
        "name_en": "Support",
        "name_ar": "الدعم",
        "keywords": ("broken", "error", "issue", "bug", "help", "خطأ", "مشكلة"),
        "prompt_instruction": "bugs, technical issues, errors, malfunctions, help with product",
        "default_priority": "normal",
        "default_destination_id": None,
        "enabled": True,
        "display_order": 20,
    },
    {
        "id": "sales",
        "name_en": "Sales",
        "name_ar": "المبيعات",
        "keywords": ("quote", "pricing", "buy", "purchase", "price", "سعر", "شراء"),
        "prompt_instruction": "pricing inquiries, quotes, purchasing, enterprise contracts",
        "default_priority": "normal",
        "default_destination_id": None,
        "enabled": True,
        "display_order": 30,
    },
    {
        "id": "other",
        "name_en": "Other",
        "name_ar": "أخرى",
        "keywords": (),
        "prompt_instruction": "anything else not fitting the specific routing categories",
        "default_priority": "normal",
        "default_destination_id": None,
        "enabled": True,
        "display_order": 999,
    },
)

URGENT_TERMS = ("urgent", "asap", "critical", "عاجل")


@dataclass(frozen=True)
class Classification:
    category: str
    priority: str
    reason: str
    mode: str = "rules"
    confidence: float = 1.0


def classify(subject: str, message: str, categories: list[dict] | None = None) -> Classification:
    text = f"{subject} {message}".casefold()
    pool = [
        c
        for c in (categories if categories is not None else DEFAULT_CATEGORY_SEEDS)
        if c.get("enabled", True)
    ]
    fallback = next(
        (c["id"] for c in pool if c["id"] == "other"), pool[-1]["id"] if pool else "other"
    )

    matched = None
    for cat in pool:
        if cat["id"] == "other":
            continue
        words = cat.get("keywords") or ()
        if any(str(word).casefold() in text for word in words if str(word).strip()):
            matched = cat
            break

    category = matched["id"] if matched else fallback
    default_priority = (matched or {}).get("default_priority", "normal")
    priority = (
        "high"
        if default_priority == "high" or any(word in text for word in URGENT_TERMS)
        else default_priority
    )
    if priority not in {"low", "normal", "high"}:
        priority = "normal"
    return Classification(
        category,
        priority,
        "Matched deterministic rule" if matched is not None else "No rule matched",
    )
