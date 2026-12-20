"""Hindi / Hinglish numeral and unit parser (deterministic). docs/AI_PIPELINE.md §1, §2.4, §2.9.

Finds quantity and time mentions in ``text_original`` without any model:

    >>> [ (m.span, m.amount, m.unit) for m in find_quantities("पहले 500 gram गाजर लो") ]
    [('500 gram', 500.0, 'g')]
    >>> [ (m.span, m.amount, m.unit) for m in find_quantities("थोड़ा सा घी डाल दो") ]
    [('थोड़ा सा', None, 'thoda_sa')]

Number words: ek … nabbe in romanized and Devanagari forms, English one … ten, the fractions
aadha (0.5), paav (×0.25), dedh (1.5), dhai (2.5), the prefixes sawa (+0.25), paune (−0.25),
saadhe (+0.5), the multipliers sau (×100) and hazaar (×1000), digits (also Devanagari digits,
"2.5", "1/2", "½", "1,000") and spoken ranges ("do-teen", "2 se 3").

Units (INTEGRATION_CONTRACT §3):
- standard: g, kg, ml, l, tsp, tbsp, cup, piece. Only for units the cook names explicitly
  ("gram", "tablespoon", "measuring cup").
- vague: spoonful (chammach, any size), handful (mutthi), pinch (chutki), katori, glass,
  cup_unspecified (a cook's "cup"), ladle (kadchi), thoda_sa, as_needed (andaaz se).
- time: minute, second, hour (for ``statedDuration``).

The parser never turns a vague unit into a standard one: "chammach" is a spoonful of unknown size,
and "cup" is ``cup_unspecified`` unless the cook says "measuring cup".

"दो"/"do" is also the verb "give / let" ("डाल दो", "होने दो"). It counts as the number 2 only when a
unit follows it, or when it is not at the end, not after a verb stem or an "-ne" infinitive, and not
followed by a word such as "phir" or "aur".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

UnitKind = Literal["standard", "vague", "time"]


@dataclass(frozen=True)
class QuantityMention:
    span: str  # exact substring of the input text
    start: int  # character offsets into the input text
    end: int
    kind: Literal["quantity", "time"]
    amount: float | None  # None for descriptors ("thoda sa", "andaaz se") and "mutthi bhar"
    amount_max: float | None  # upper bound of a spoken range ("do-teen chammach"), else None
    unit: str | None  # canonical unit, or None for a bare number ("do pyaaz")
    unit_kind: UnitKind | None


def _n(s: str) -> str:
    return unicodedata.normalize("NFC", s).replace("\u200c", "").replace("\u200d", "").lower()


def _nums(entries: dict[str, float]) -> dict[str, float]:
    return {_n(k): float(v) for k, v in entries.items()}


def _units(entries: dict[str, tuple[str, UnitKind]]) -> dict[str, tuple[str, UnitKind]]:
    return {_n(k): v for k, v in entries.items()}


INTEGER_WORDS: dict[str, float] = _nums(
    {
        # romanized
        "ek": 1,
        "do": 2,
        "teen": 3,
        "tin": 3,
        "char": 4,
        "chaar": 4,
        "paanch": 5,
        "panch": 5,
        "paach": 5,
        "chhe": 6,
        "chhah": 6,
        "che": 6,
        "saat": 7,
        "aath": 8,
        "ath": 8,
        "nau": 9,
        "das": 10,
        "dus": 10,
        "gyarah": 11,
        "barah": 12,
        "baarah": 12,
        "terah": 13,
        "chaudah": 14,
        "pandrah": 15,
        "solah": 16,
        "satrah": 17,
        "atharah": 18,
        "unnis": 19,
        "bees": 20,
        "bis": 20,
        "pachchees": 25,
        "pachees": 25,
        "pachis": 25,
        "tees": 30,
        "chalis": 40,
        "chaalis": 40,
        "pachaas": 50,
        "pachas": 50,
        "sattar": 70,
        "assi": 80,
        "nabbe": 90,
        # Devanagari
        "एक": 1,
        "दो": 2,
        "तीन": 3,
        "चार": 4,
        "पांच": 5,
        "पाँच": 5,
        "छह": 6,
        "छः": 6,
        "छे": 6,
        "सात": 7,
        "आठ": 8,
        "नौ": 9,
        "दस": 10,
        "ग्यारह": 11,
        "बारह": 12,
        "तेरह": 13,
        "चौदह": 14,
        "पंद्रह": 15,
        "पन्द्रह": 15,
        "सोलह": 16,
        "सत्रह": 17,
        "अठारह": 18,
        "उन्नीस": 19,
        "बीस": 20,
        "पच्चीस": 25,
        "तीस": 30,
        "चालीस": 40,
        "पचास": 50,
        "साठ": 60,
        "सत्तर": 70,
        "अस्सी": 80,
        "नब्बे": 90,
        # English
        "one": 1,
        "two": 2,
        "three": 3,
        "four": 4,
        "five": 5,
        "six": 6,
        "seven": 7,
        "eight": 8,
        "nine": 9,
        "ten": 10,
        "twenty": 20,
        "fifty": 50,
    }
)
FRACTION_WORDS: dict[str, float] = _nums(
    {
        "aadha": 0.5,
        "adha": 0.5,
        "aadhi": 0.5,
        "adhi": 0.5,
        "aadhe": 0.5,
        "adhe": 0.5,
        "आधा": 0.5,
        "आधी": 0.5,
        "आधे": 0.5,
        "half": 0.5,
        "quarter": 0.25,
        "dedh": 1.5,
        "derh": 1.5,
        "dehd": 1.5,
        "डेढ़": 1.5,
        "डेढ": 1.5,
        "dhai": 2.5,
        "dhaai": 2.5,
        "adhai": 2.5,
        "adhaai": 2.5,
        "ढाई": 2.5,
        "अढ़ाई": 2.5,
        "अढाई": 2.5,
    }
)
PREFIXES: dict[str, float] = _nums(
    {
        "sawa": 0.25,
        "sava": 0.25,
        "savaa": 0.25,
        "sawaa": 0.25,
        "सवा": 0.25,
        "paune": -0.25,
        "pone": -0.25,
        "paun": -0.25,
        "पौने": -0.25,
        "saadhe": 0.5,
        "sadhe": 0.5,
        "saade": 0.5,
        "साढ़े": 0.5,
        "साढे": 0.5,
    }
)
SAADHE = {_n(k) for k in ("saadhe", "sadhe", "saade", "साढ़े", "साढे")}
MULTIPLIERS: dict[str, float] = _nums(
    {
        "sau": 100,
        "सौ": 100,
        "hundred": 100,
        "hazaar": 1000,
        "hazar": 1000,
        "hajaar": 1000,
        "हज़ार": 1000,
        "हजार": 1000,
        "thousand": 1000,
        "paav": 0.25,
        "pav": 0.25,
        "pao": 0.25,
        "paao": 0.25,
        "पाव": 0.25,
    }
)
AMBIGUOUS_DO = {_n("do"), _n("दो")}

UNITS: dict[str, tuple[str, UnitKind]] = _units(
    {
        **{k: ("g", "standard") for k in ("gram", "grams", "gm", "gms", "g", "gr", "ग्राम")},
        **{
            k: ("kg", "standard")
            for k in ("kilo", "kilos", "kg", "kgs", "kilogram", "kilograms", "किलो", "किलोग्राम")
        },
        **{
            k: ("ml", "standard")
            for k in (
                "ml",
                "millilitre",
                "milliliter",
                "millilitres",
                "milliliters",
                "मिली",
                "मिलीलीटर",
                "एमएल",
            )
        },
        **{
            k: ("l", "standard") for k in ("litre", "liter", "litres", "liters", "ltr", "l", "लीटर")
        },
        **{k: ("tsp", "standard") for k in ("tsp", "teaspoon", "teaspoons")},
        **{k: ("tbsp", "standard") for k in ("tbsp", "tablespoon", "tablespoons")},
        **{k: ("piece", "standard") for k in ("piece", "pieces", "pc", "pcs", "पीस")},
        **{
            k: ("spoonful", "vague")
            for k in (
                "chammach",
                "chamach",
                "chammch",
                "chamcha",
                "chamche",
                "chammachen",
                "spoon",
                "spoons",
                "spoonful",
                "चम्मच",
                "चमच",
                "चमचा",
                "चमचे",
            )
        },
        **{
            k: ("handful", "vague")
            for k in ("mutthi", "muthi", "mutthee", "मुट्ठी", "मुठ्ठी", "handful")
        },
        **{k: ("pinch", "vague") for k in ("chutki", "chutkee", "चुटकी", "pinch")},
        **{
            k: ("katori", "vague")
            for k in (
                "katori",
                "katoree",
                "kathori",
                "katoriyan",
                "कटोरी",
                "कटोरियां",
                "bowl",
                "bowls",
            )
        },
        **{k: ("glass", "vague") for k in ("glass", "glasses", "gilaas", "gilas", "गिलास", "ग्लास")},
        **{k: ("cup_unspecified", "vague") for k in ("cup", "cups", "कप")},
        **{
            k: ("ladle", "vague")
            for k in ("kadchi", "karchi", "karchhi", "kalchi", "कड़छी", "करछी", "ladle")
        },
        **{k: ("minute", "time") for k in ("minute", "minutes", "min", "mins", "मिनट")},
        **{k: ("second", "time") for k in ("second", "seconds", "sec", "secs", "सेकंड", "सेकेंड")},
        **{
            k: ("hour", "time")
            for k in ("ghanta", "ghante", "ghanton", "घंटा", "घंटे", "hour", "hours")
        },
    }
)
MULTI_TOKEN_UNITS: dict[tuple[str, str], tuple[str, UnitKind]] = {
    ("tea", "spoon"): ("tsp", "standard"),
    ("table", "spoon"): ("tbsp", "standard"),
    ("measuring", "cup"): ("cup", "standard"),
    ("measuring", "cups"): ("cup", "standard"),
}
SIZE_WORDS = {
    _n(k)
    for k in (
        "chhota",
        "chhoti",
        "chhote",
        "chota",
        "choti",
        "bada",
        "badi",
        "bade",
        "small",
        "big",
        "large",
        "छोटा",
        "छोटी",
        "छोटे",
        "बड़ा",
        "बड़ी",
        "बड़े",
    )
}
CHAI = {_n(k) for k in ("chai", "चाय")}
POSSESSIVE = {
    _n(k)
    for k in ("ka", "ki", "ke", "wala", "wali", "wale", "का", "की", "के", "वाला", "वाली", "वाले")
}
BHAR = {_n(k) for k in ("bhar", "भर")}
RANGE_CONNECTORS = {_n(k) for k in ("-", "–", "se", "से", "ya", "या", "or", "to")}

DESCRIPTORS: list[tuple[tuple[str, ...], str]] = sorted(
    [
        (tuple(_n(w) for w in words), unit)
        for words, unit in [
            (("thoda", "sa"), "thoda_sa"),
            (("thodi", "si"), "thoda_sa"),
            (("thode", "se"), "thoda_sa"),
            (("thoda",), "thoda_sa"),
            (("thodi",), "thoda_sa"),
            (("thode",), "thoda_sa"),
            (("थोड़ा", "सा"), "thoda_sa"),
            (("थोड़ी", "सी"), "thoda_sa"),
            (("थोड़े", "से"), "thoda_sa"),
            (("थोड़ा",), "thoda_sa"),
            (("थोड़ी",), "thoda_sa"),
            (("थोड़े",), "thoda_sa"),
            (("a", "little"), "thoda_sa"),
            (("andaaz", "se"), "as_needed"),
            (("andaz", "se"), "as_needed"),
            (("andaze", "se"), "as_needed"),
            (("अंदाज़", "से"), "as_needed"),
            (("अंदाज", "से"), "as_needed"),
            (("अंदाज़े", "से"), "as_needed"),
            (("अंदाजे", "से"), "as_needed"),
            (("swaad", "anusaar"), "as_needed"),
            (("swad", "anusar"), "as_needed"),
            (("स्वाद", "अनुसार"), "as_needed"),
            (("as", "needed"), "as_needed"),
            (("to", "taste"), "as_needed"),
            (("as", "per", "taste"), "as_needed"),
            (("zarurat", "ke", "hisaab", "se"), "as_needed"),
            (("ज़रूरत", "के", "हिसाब", "से"), "as_needed"),
            (("जरूरत", "के", "हिसाब", "से"), "as_needed"),
        ]
    ],
    key=lambda d: -len(d[0]),
)
# A bare number followed by one of these is not a quantity ("ek baar" = once, "daal do phir" =
# verb).
NOT_QUANTITY_NEXT = {
    _n(k)
    for k in (
        "baar",
        "bar",
        "saath",
        "sath",
        "taraf",
        "dum",
        "dam",
        "jaisa",
        "jaise",
        "बार",
        "साथ",
        "तरफ",
        "दम",
        "जैसा",
        "जैसे",
        "phir",
        "fir",
        "aur",
        "ab",
        "na",
        "bas",
        "toh",
        "to",
        "ji",
        "please",
        "फिर",
        "और",
        "अब",
        "ना",
        "बस",
        "तो",
        "जी",
    )
}
# "do"/"दो" after one of these is the verb "give / let" ("daal do", "kar do").
VERB_STEMS = {
    _n(k)
    for k in (
        "daal",
        "dal",
        "de",
        "kar",
        "rakh",
        "mila",
        "chala",
        "nikal",
        "pak",
        "paka",
        "bhun",
        "ubaal",
        "ubal",
        "kaat",
        "kat",
        "ghis",
        "dhak",
        "dhank",
        "chhod",
        "chod",
        "laga",
        "hata",
        "bana",
        "dikha",
        "utaar",
        "utar",
        "gira",
        "sek",
        "tal",
        "dho",
        "jala",
        "bujha",
        "chhidak",
        "pees",
        "kut",
        "phet",
        "ghol",
        "bhigo",
        "daalke",
        "डाल",
        "दे",
        "कर",
        "रख",
        "मिला",
        "चला",
        "निकाल",
        "पक",
        "पका",
        "भून",
        "उबाल",
        "काट",
        "घिस",
        "ढक",
        "ढँक",
        "छोड़",
        "लगा",
        "हटा",
        "बना",
        "दिखा",
        "उतार",
        "गिरा",
        "सेक",
        "तल",
        "धो",
        "जला",
        "बुझा",
        "छिड़क",
        "पीस",
        "कूट",
        "फेंट",
        "घोल",
        "भिगो",
    )
}

_DIGITS = "0-9\u0966-\u096f"
_TOKEN_RE = re.compile(
    # digits, optional attached unit ("250gm")
    rf"(?:[{_DIGITS}]+(?:[.,/][{_DIGITS}]+)*[½¼¾]?|[½¼¾])[A-Za-z]*"
    r"|[A-Za-z]+"
    r"|[\u0900-\u0963\u0970-\u097F\u200c\u200d]+"  # Devanagari word (no danda, no digits)
    r"|[-–]"
)
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_VULGAR = {"½": 0.5, "¼": 0.25, "¾": 0.75}


@dataclass(frozen=True)
class _Token:
    text: str
    norm: str
    start: int
    end: int


@dataclass(frozen=True)
class _Number:
    value: float
    end: int  # index of the first token after the number
    multiplier: float | None
    from_digits: bool
    integer_word: bool  # a single integer word with no prefix, fraction or multiplier
    attached_unit: str | None  # "gm" in "250gm"
    needs_unit: bool = False  # a lone "sawa" / "paav" / "sau": a quantity only when a unit follows


def _tokenize(text: str) -> list[_Token]:
    return [_Token(m.group(), _n(m.group()), m.start(), m.end()) for m in _TOKEN_RE.finditer(text)]


def _digit_value(s: str) -> tuple[float, str | None] | None:
    m = re.fullmatch(r"([0-9.,/]*)([½¼¾]?)([a-z]*)", s.translate(_DEVANAGARI_DIGITS))
    if not m:
        return None
    num, vulgar, suffix = m.groups()
    value = 0.0
    if num:
        if "/" in num:
            parts = num.split("/")
            if len(parts) != 2 or not all(p.isdigit() for p in parts) or int(parts[1]) == 0:
                return None
            value = int(parts[0]) / int(parts[1])
        elif "," in num:
            if not re.fullmatch(r"\d{1,3}(,\d{2,3})+", num):
                return None
            value = float(num.replace(",", ""))
        else:
            try:
                value = float(num)
            except ValueError:
                return None
    if vulgar:
        value += _VULGAR[vulgar]
    return (value, suffix or None) if value > 0 else None


def _base(tokens: list[_Token], i: int, allow_fraction: bool = True) -> _Number | None:
    if i >= len(tokens):
        return None
    t = tokens[i]
    if t.norm[:1].isdigit() or t.norm[:1] in _VULGAR or "\u0966" <= t.norm[:1] <= "\u096f":
        parsed = _digit_value(t.norm)
        if parsed is None:
            return None
        return _Number(parsed[0], i + 1, None, True, False, parsed[1])
    if t.norm in INTEGER_WORDS:
        return _Number(INTEGER_WORDS[t.norm], i + 1, None, False, True, None)
    if allow_fraction and t.norm in FRACTION_WORDS:
        return _Number(FRACTION_WORDS[t.norm], i + 1, None, False, False, None)
    return None


def _with_multiplier(tokens: list[_Token], n: _Number) -> _Number:
    if n.attached_unit is None and n.end < len(tokens) and tokens[n.end].norm in MULTIPLIERS:
        m = MULTIPLIERS[tokens[n.end].norm]
        return _Number(n.value * m, n.end + 1, m, n.from_digits, False, None)
    return n


def _number_at(tokens: list[_Token], i: int) -> _Number | None:
    t = tokens[i].norm
    if t in PREFIXES:
        delta = PREFIXES[t]
        base = _base(tokens, i + 1, allow_fraction=False)
        if base is not None and base.attached_unit is None:
            n = _Number(base.value + delta, base.end, None, base.from_digits, False, None)
        elif t in SAADHE:
            return None
        else:  # "sawa kilo" = 1.25 kg, "paune sau" = 75
            n = _Number(1 + delta, i + 1, None, False, False, None, needs_unit=True)
        return _with_multiplier(tokens, n)
    base = _base(tokens, i)
    if base is not None:
        return _with_multiplier(tokens, base)
    if t in MULTIPLIERS:  # "sau gram", "paav kilo"; alone ("pav bhaji") it is not a number
        return _Number(MULTIPLIERS[t], i + 1, MULTIPLIERS[t], False, False, None, needs_unit=True)
    return None


def _range(tokens: list[_Token], first: _Number) -> tuple[float, float, int]:
    """Return (amount, amount_max, end). amount_max equals amount when there is no range."""
    j = first.end
    if first.attached_unit is not None or j >= len(tokens):
        return first.value, first.value, j
    k = j + 1 if tokens[j].norm in RANGE_CONNECTORS else j
    if k >= len(tokens):
        return first.value, first.value, j
    second = _number_at(tokens, k)
    if second is None:
        return first.value, first.value, j
    if k == j and not (
        first.integer_word and second.integer_word and second.value == first.value + 1
    ):
        return first.value, first.value, j  # "do teen" is a range; other adjacent numbers are not
    low = first.value
    if second.multiplier and not first.multiplier and second.multiplier >= 100:
        low = first.value * second.multiplier  # "do-teen sau gram" = 200–300 g
    if second.value <= low:
        return first.value, first.value, j
    return low, second.value, second.end


def _unit_at(tokens: list[_Token], k: int, from_digits: bool) -> tuple[str, UnitKind, int] | None:
    p = k
    if p < len(tokens) and tokens[p].norm in SIZE_WORDS:
        p += 1
    elif p + 1 < len(tokens) and tokens[p].norm in CHAI and tokens[p + 1].norm in POSSESSIVE:
        p += 2
    if p + 1 < len(tokens) and (tokens[p].norm, tokens[p + 1].norm) in MULTI_TOKEN_UNITS:
        unit, kind = MULTI_TOKEN_UNITS[(tokens[p].norm, tokens[p + 1].norm)]
        p += 2
    elif p < len(tokens) and tokens[p].norm in UNITS and (len(tokens[p].norm) > 1 or from_digits):
        unit, kind = UNITS[tokens[p].norm]
        p += 1
    else:
        return None
    if p < len(tokens) and tokens[p].norm in BHAR:
        p += 1
    return unit, kind, p


def _descriptor_at(tokens: list[_Token], i: int) -> tuple[str, int] | None:
    for words, unit in DESCRIPTORS:
        if tuple(t.norm for t in tokens[i : i + len(words)]) == words:
            return unit, i + len(words)
    return None


def _bare_number_ok(tokens: list[_Token], i: int, n: _Number, end: int) -> bool:
    nxt = tokens[end].norm if end < len(tokens) else None
    if nxt in NOT_QUANTITY_NEXT or nxt in RANGE_CONNECTORS:
        return False
    if n.from_digits:
        return True
    if tokens[i].norm in AMBIGUOUS_DO and n.end == i + 1:
        if nxt is None:
            return False
        prev = tokens[i - 1].norm if i > 0 else ""
        if prev in VERB_STEMS or prev.endswith(("ne", _n("ने"))):
            return False
    return True


def find_quantities(text: str) -> list[QuantityMention]:
    """All quantity and time mentions in ``text``, in order. Spans are exact substrings of
    ``text``."""
    tokens = _tokenize(text)
    out: list[QuantityMention] = []

    def emit(
        i: int,
        j: int,
        amount: float | None,
        amount_max: float | None,
        unit: str | None,
        kind: UnitKind | None,
    ) -> None:
        start, end = tokens[i].start, tokens[j - 1].end
        out.append(
            QuantityMention(
                text[start:end],
                start,
                end,
                "time" if kind == "time" else "quantity",
                amount,
                amount_max,
                unit,
                kind,
            )
        )

    i = 0
    while i < len(tokens):
        desc = _descriptor_at(tokens, i)
        if desc is not None:
            emit(i, desc[1], None, None, desc[0], "vague")
            i = desc[1]
            continue
        n = _number_at(tokens, i)
        if n is not None:
            low, high, end = _range(tokens, n)
            amount_max = high if high != low else None
            if n.attached_unit is not None:
                key = _n(n.attached_unit)
                if key in UNITS:
                    unit, kind = UNITS[key]
                    emit(i, end, low, amount_max, unit, kind)
                i = end
                continue
            unit_match = _unit_at(tokens, end, n.from_digits)
            if unit_match is not None:
                emit(i, unit_match[2], low, amount_max, unit_match[0], unit_match[1])
                i = unit_match[2]
                continue
            if not n.needs_unit and _bare_number_ok(tokens, i, n, end):
                emit(i, end, low, amount_max, None, None)
                i = end
                continue
            i += 1
            continue
        unit_only = _unit_at(tokens, i, from_digits=False)
        if (
            unit_only is not None and tokens[unit_only[2] - 1].norm in BHAR
        ):  # "mutthi bhar", "chutki bhar"
            emit(i, unit_only[2], None, None, unit_only[0], unit_only[1])
            i = unit_only[2]
            continue
        i += 1
    return out


def parse_number(phrase: str) -> float | None:
    """The value of a phrase that is only a number ("dhai sau" → 250.0, "सवा" → 1.25), else None."""
    tokens = _tokenize(phrase)
    if not tokens:
        return None
    n = _number_at(tokens, 0)
    if n is None or n.end != len(tokens) or n.attached_unit is not None:
        return None
    return n.value
