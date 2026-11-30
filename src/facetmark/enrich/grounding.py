"""Spot checkable details that small models sometimes add to short sources."""
import re

from .schema import Enrichment

SHORT_SOURCE_CHARS = 400
_WEEKDAYS = tuple(
    re.compile(rf"\b{name}s?\b|(?:[周週]|星期|[礼禮]拜){day}", re.I)
    for name, day in zip(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
                         ("一", "二", "三", "四", "五", "六", "[日天]"), strict=True)
)
_NO_CHARGE = r"免[费費]|[无無][偿償]|不收[费費]|[无無][需須]付[费費]|\b(?:complimentary|gratis|no (?:charge|cost))\b"
_PRICE_CLAIM = re.compile(_NO_CHARGE + r"|\b(?:for free|free (?:of charge|admission|access|entry|service|repairs?)|is free)\b", re.I)
_PRICE_SOURCE = re.compile(_NO_CHARGE + r"|\bfree\b|免收|不收费|without (?:charge|payment)", re.I)


def review_hint(source: str, draft: Enrichment) -> str:
    if len(source) > SHORT_SOURCE_CHARS:
        return ""
    text = "\n".join([draft.ai_title, draft.summary, *draft.key_points])
    checks = []
    if _PRICE_CLAIM.search(text) and not _PRICE_SOURCE.search(source):
        checks.append("Check the claim about the service being free. Remove it unless the source explicitly states the price.")
    if any(day.search(source) for day in _WEEKDAYS) and any(
        day.search(text) and not day.search(source) for day in _WEEKDAYS
    ):
        checks.append("Remove weekdays absent from the source. Keep the original durations and each action's own date.")
    return " ".join(checks)
