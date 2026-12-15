"""Vorsichtige Auflösung explizit gesprochener deutscher Selbstkorrekturen."""

import re


_REPAIR = r"\s*[,–—.]\s*(?i:(?:oder\s+)?(?:nein\b(?:\s*,?\s*ich meine\b)?|ich meine\b|besser gesagt\b|korrektur\b))\s*[,–—:]?\s*"
_DAY = r"(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonnabend|Sonntag)"
_MONTH = r"(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)"
_NUMBER = r"(?:\d+(?:[.,:]\d+)?|null|ein(?:s|e|en)?|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|dreizehn|vierzehn|fünfzehn|sechzehn|siebzehn|achtzehn|neunzehn|zwanzig)"
_NAME = r"[A-ZÄÖÜ][a-zäöüß]+(?:[- ][A-ZÄÖÜ][a-zäöüß]+)?"


def _pair(value, prefix="", *, flags=re.IGNORECASE):
    optional_prefix = rf"(?:(?:{prefix})\s+)?" if prefix else ""
    ending = r"(?![\w-])(?=\s*(?:[,.!?;:]|$)|\s+(?!oder\b|und\b|doch\b|vielleicht\b)[^\W\d_])"
    return re.compile(
        rf"(?<![\w-])(?P<prefix>{optional_prefix})(?:{value}){_REPAIR}"
        rf"(?P<replacement_prefix>{optional_prefix})(?P<value>{value}){ending}", flags,
    )


_RULES = (
    _pair(rf"\d{{1,2}}\.\s+{_MONTH}", r"am|vom|bis zum"),
    _pair(_DAY, r"am|vom|bis"),
    _pair(rf"{_NUMBER}\s+Uhr", "um"),
    _pair(rf"{_NUMBER}\s*(?:Euro|Cent|Prozent|Minuten|Stunden|Tage|Stück)", r"etwa|rund|circa"),
    _pair(_NUMBER, r"um|etwa|rund|circa"),
    _pair(_NAME, r"an|bei|nach|für", flags=0),
)


def resolve_self_corrections(text):
    for rule in _RULES:
        while True:
            resolved = rule.sub(
                lambda match: (match["replacement_prefix"] or match["prefix"]) + match["value"]
                if rule is not _RULES[-1] or match["prefix"] else match[0],
                text,
            )
            if resolved == text:
                break
            text = resolved
    return text


def unparsed_repairs(text):
    """Markiert die Umgebung einer expliziten Korrektur für die Kontextprüfung."""
    for cue in re.finditer(_REPAIR, text):
        prefix = text[:cue.start()]
        suffix = text[cue.end():]
        start = prefix.rfind(" ", max(0, len(prefix) - 65))
        if start > 0:
            for _ in range(3):
                previous = prefix.rfind(" ", max(0, len(prefix) - 65), start)
                if previous < 0:
                    break
                start = previous
        prefix = prefix[max(0, start + 1):]
        suffix = re.split(r"[.!?;]", suffix, maxsplit=1)[0].split()[:5]
        if prefix and suffix:
            yield (prefix + cue.group() + " ".join(suffix)).strip()
