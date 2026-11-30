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
_HOUR = r"(?:\d{1,2}|[零〇一二两三四五六七八九十]+)"
_CLOCK = re.compile(
    r"(?<!\d)(?:(?:凌晨|清晨|早上|上午|中午|下午|傍晚|晚上)\s*)?"
    r"(?:\d{1,2}[:：][0-5]\d(?::[0-5]\d)?(?:\s*[ap]\.?m\.?)?"
    rf"|{_HOUR}\s*(?:点钟?|點鐘?|时|時)(?:\s*(?:半|一刻|三刻|{_HOUR}\s*分))?"
    r"|\d{1,2}\s*[ap]\.?m\.?(?![a-z]))", re.I,
)
_SENTENCE_BREAK = re.compile(r"(?<=[。！？；])|(?<=[.!?;])\s+|\n+")


def _clock_times(text: str) -> set[str]:
    return {"".join(value.lower().replace("：", ":").split()) for value in _CLOCK.findall(text)}


def numbered_source(source: str) -> dict[str, str]:
    parts = (part.strip() for part in _SENTENCE_BREAK.split(source))
    return {str(i): part for i, part in enumerate(filter(None, parts), 1)}


def _added_weekday(source: str, claims: tuple[str, ...]) -> bool:
    for day in _WEEKDAYS:
        mentions = len(day.findall(source))
        if any(len(day.findall(claim)) > mentions for claim in claims):
            return True
    return False


def needs_fact_review(source: str, *claims: str, has_weekdays: bool = False) -> bool:
    if len(source) > SHORT_SOURCE_CHARS:
        return False
    text = "\n".join(claims)
    if _PRICE_CLAIM.search(text) and not _PRICE_SOURCE.search(source):
        return True
    if ":" in source or "：" in source:
        clocks = _clock_times(source)
        if clocks and not _clock_times(text).issubset(clocks):
            return True
    if has_weekdays or any(day.search(source) for day in _WEEKDAYS):
        if _DAILY.search(text) and not _DAILY.search(source):
            return True
        return _added_weekday(source, claims)
    return False


def checked_translation(source: str, title: str | None, response: dict,
                        passages: dict[str, str] | None = None) -> Enrichment:
    sentences = response.get("sentences") if isinstance(response, dict) else None
    if passages and isinstance(response, dict) and not isinstance(sentences, list):
        sentences = [{"source": phrase, "translation": response.get(key)} for key, phrase in passages.items()]
    if not isinstance(sentences, list):
        raise EnrichmentInvalid("translation review did not return source sentences")
    source = " ".join(source.split())
    has_weekdays = any(day.search(source) for day in _WEEKDAYS)
    accepted = []
    offset = 0
    for item in sentences:
        if not isinstance(item, dict):
            continue
        quote, translation = item.get("source"), item.get("translation")
        if not isinstance(quote, str) or not isinstance(translation, str):
            continue
        quote = " ".join(quote.split())
        translation = translation.strip()
        position = source.find(quote, offset)
        # A single clock in this matched passage has only one source value.
        if ":" in quote or "：" in quote:
            times = _CLOCK.findall(quote)
            if len(times) == 1 and len(_CLOCK.findall(translation)) == 1:
                translation = _CLOCK.sub(times[0], translation, count=1)
        if (quote and position >= 0 and translation
                and not needs_fact_review(quote, translation, has_weekdays=has_weekdays)
                and not needs_fact_review(source, translation)):
            accepted.append(translation)
            offset = position + len(quote)
    if not accepted:
        raise EnrichmentInvalid("translation review returned no usable source-backed sentences")
    if not isinstance(title, str) or not title.strip() or needs_fact_review(source, title):
        title = accepted[0]
    return coerce({"title": title, "summary": accepted})
