"""Spot checkable details that small models sometimes add to short sources."""
import re

from .schema import Enrichment, EnrichmentInvalid, coerce

SHORT_SOURCE_CHARS = 400
_WEEKDAYS = tuple(
    re.compile(rf"\b{name}s?\b|(?:[周週]|星期|[礼禮]拜){day}", re.I)
    for name, day in zip(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
                         ("一", "二", "三", "四", "五", "六", "[日天]"), strict=True)
)
_NO_CHARGE = r"免[费費]|[无無][偿償]|不收[费費]|[无無][需須]付[费費]|\b(?:complimentary|gratis|no (?:charge|cost))\b"
_PRICE_CLAIM = re.compile(_NO_CHARGE + r"|\b(?:for free|free (?:of charge|admission|access|entry|service|repairs?)|is free)\b", re.I)
_PRICE_SOURCE = re.compile(_NO_CHARGE + r"|\bfree\b|免收|不收费|without (?:charge|payment)", re.I)
_DAILY = re.compile(r"\b(?:daily|every day|each day|per day|times? a day|seven days a week)\b|每[天日]|天天", re.I)
_CLOCK = re.compile(
    r"(?<!\d)(?:\d{1,2}[:：][0-5]\d(?::[0-5]\d)?(?:\s*[ap]\.?m\.?)?"
    r"|(?:\d{1,2}|[零〇一二两三四五六七八九十]+)\s*(?:点(?:钟)?|點(?:鐘)?|时|時)|\d{1,2}\s*[ap]\.?m\.?(?![a-z]))", re.I,
)


def _clock_times(text: str) -> set[str]:
    return {"".join(value.lower().replace("：", ":").split()) for value in _CLOCK.findall(text)}


def needs_fact_review(source: str, *claims: str) -> bool:
    if len(source) > SHORT_SOURCE_CHARS:
        return False
    text = "\n".join(claims)
    if _PRICE_CLAIM.search(text) and not _PRICE_SOURCE.search(source):
        return True
    if ":" in source or "：" in source:
        clocks = _clock_times(source)
        if clocks and not _clock_times(text).issubset(clocks):
            return True
    if any(day.search(source) for day in _WEEKDAYS):
        if _DAILY.search(text) and not _DAILY.search(source):
            return True
        return any(day.search(text) and not day.search(source) for day in _WEEKDAYS)
    return False


def checked_translation(source: str, title: str, response: dict) -> Enrichment:
    sentences = response.get("sentences") if isinstance(response, dict) else None
    if not isinstance(sentences, list):
        raise EnrichmentInvalid("translation review did not return source sentences")
    source = " ".join(source.split())
    accepted = []
    for item in sentences:
        if not isinstance(item, dict):
            continue
        quote, translation = item.get("source"), item.get("translation")
        if not isinstance(quote, str) or not isinstance(translation, str):
            continue
        quote = " ".join(quote.split())
        translation = translation.strip()
        if (quote and quote in source and translation and not needs_fact_review(quote, translation)
                and not needs_fact_review(source, translation)):
            accepted.append(translation)
    if not accepted:
        raise EnrichmentInvalid("translation review returned no usable source-backed sentences")
    return coerce({"title": accepted[0] if needs_fact_review(source, title) else title, "summary": accepted})
