"""Price grounding: the ONE parser used to check money amounts against the knowledge base.

Used by `revenue_ai` (proposal / follow-up drafts) and `agent` (customer chat replies).

Only amounts with an explicit currency marker are treated as prices — `₹25,000`, `₹25k`,
`Rs 45 thousand`, `₹1 lakh`, `25,000 rupees`, `$300`, `USD 750`, `INR 60,000` — so ordinary
numbers ("2,000 tickets"), durations ("7 days"), dates, times and percentages ("99.9% uptime",
"50% advance") are never flagged. Discount claims ("20% off", "a 15% discount") are detected
separately, because the knowledge base publishes no discounts.

`qualify_unsupported_prices()` (chat replies) REPLACES each sentence — or, in a sentence that
also states a valid KB price, each clause — that makes an unsupported price or discount claim
with a neutral "please confirm with the NexiaFlow team" message, so customers never see an
unsupported amount. Everything else is returned verbatim. A difference or saving worked out from
published prices is not a published figure either: it is removed the same way, but replaced by
a note that says so (instead of the generic price message), keeping the sentence grammatical.
"""

from __future__ import annotations

import re

_MULTIPLIERS: dict[str, int] = {
    "k": 1_000, "thousand": 1_000, "lakh": 100_000, "lakhs": 100_000, "lac": 100_000,
    "lacs": 100_000, "crore": 10_000_000, "crores": 10_000_000, "million": 1_000_000,
    "mn": 1_000_000,
}
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_MULT = r"(?:k|thousand|lakhs?|lacs?|crores?|million|mn)\b"
_PREFIXED = re.compile(
    rf"(?P<cur>₹|Rs\.?|INR|\$|USD)\s?(?P<num>{_NUMBER})(?:\s?(?P<mult>{_MULT}))?", re.IGNORECASE)
_SUFFIXED = re.compile(
    rf"(?<![₹$\w.,])(?P<num>{_NUMBER})(?:\s?(?P<mult>{_MULT}))?\s?(?P<cur>rupees|INR|dollars|USD)\b",
    re.IGNORECASE)
_DISCOUNT = re.compile(
    r"\b\d{1,3}(?:\.\d+)?\s?%\s*(?:off|discount)\b|\bdiscount(?:ed)?\s+(?:of\s+)?\d{1,3}(?:\.\d+)?\s?%",
    re.IGNORECASE)

# Neutral replacements for unsupported claims. They deliberately contain no numbers or currency
# symbols, so re-applying grounding can never flag them again (idempotent).
PRICE_CONFIRMATION_SENTENCE = (
    "For an accurate price on this, please confirm with the NexiaFlow team — request a quote "
    "and we'll confirm the exact pricing."
)
DISCOUNT_CONFIRMATION_SENTENCE = (
    "Any discount or special pricing must be confirmed by the NexiaFlow team."
)
# Derived amounts (a difference or saving worked out from published prices) are not published
# figures, so they are removed like any unsupported amount — but the published prices around
# them stay, and the replacement explains why instead of casting doubt on those prices.
DERIVED_AMOUNT_CLAUSE = (
    "the difference is not a published figure, so please confirm it with the NexiaFlow team"
)
DERIVED_AMOUNT_SENTENCE = (
    "Price differences are not published figures, so please confirm any difference with the "
    "NexiaFlow team."
)
# Backward-compatible names (previously appended notes; now the replacement sentences).
PRICE_CONFIRMATION_NOTE = PRICE_CONFIRMATION_SENTENCE
DISCOUNT_CONFIRMATION_NOTE = DISCOUNT_CONFIRMATION_SENTENCE

# Sentence boundary: . ! ? followed by whitespace — but not after "Rs." or common abbreviations,
# and never inside numbers like "₹1.5 lakh" (no whitespace follows that dot).
_SENTENCE_BOUNDARY = re.compile(
    r"(?<=[.!?])(?<![Rr][Ss]\.)(?<!e\.g\.)(?<!i\.e\.)(?<![Aa]pprox\.)(?<![Vv]s\.)\s+")
# Clause boundary inside a sentence: after , ; : or around a dash.
_CLAUSE_BOUNDARY = re.compile(r"(?<=[,;:])\s+|\s+[—–]\s+|\s+-\s+")
# Markdown line prefix kept as-is: bullets, numbered items, headings, quotes.
_LINE_PREFIX = re.compile(r"^(\s*(?:[-*+]\s+|\d+[.)]\s+|#{1,6}\s+|>\s*)?)")
# Wording that marks an amount as derived from other prices (difference / saving / comparison).
_DERIVED = re.compile(
    r"\b(?:difference|differs?|savings?|save[sd]?|saving|cheaper|costlier|"
    r"(?:more|less)\s+expensive|(?:more|less|higher|lower)\s+than)\b", re.IGNORECASE)
# A kept clause that only introduces a comparison ("Compared to the Growth tier (₹60,000)") and
# needs a main clause to stay a sentence.
_COMPARISON_LEAD = re.compile(
    r"^\s*(?:compared\s+(?:to|with)|in\s+comparison\s+(?:to|with)|relative\s+to|versus|vs\.?)\b",
    re.IGNORECASE)


def _currency(marker: str) -> str:
    return "USD" if marker.strip().upper() in ("$", "USD", "DOLLARS") else "INR"


def _value(number: str, multiplier: str | None) -> str:
    amount = float(number.replace(",", "")) * _MULTIPLIERS.get((multiplier or "").lower(), 1)
    return str(int(round(amount)))


def find_amounts(text: str) -> set[tuple[str, str]]:
    """All currency amounts in `text`, normalised to (currency, whole-number value)."""
    text = text or ""
    found = {(_currency(m["cur"]), _value(m["num"], m["mult"])) for m in _PREFIXED.finditer(text)}
    found |= {(_currency(m["cur"]), _value(m["num"], m["mult"])) for m in _SUFFIXED.finditer(text)}
    return found


def ungrounded_amounts(text: str, knowledge_base: str) -> set[tuple[str, str]]:
    """Amounts in `text` that do not appear anywhere in the knowledge base."""
    return find_amounts(text) - find_amounts(knowledge_base)


def has_discount_claim(text: str) -> bool:
    """True if `text` claims a percentage discount."""
    return bool(_DISCOUNT.search(text or ""))


def format_amount(currency: str, value: str) -> str:
    """('INR', '19999') -> '₹19,999'; ('USD', '299') -> '$299'."""
    return ("$" if currency == "USD" else "₹") + f"{int(value):,}"


class _Checker:
    """Decides which text fragments make unsupported price or discount claims."""

    def __init__(self, knowledge_base: str) -> None:
        self.kb_amounts = find_amounts(knowledge_base)
        self.kb_has_discounts = has_discount_claim(knowledge_base)

    def bad_price(self, text: str) -> bool:
        return bool(find_amounts(text) - self.kb_amounts)

    def bad_discount(self, text: str) -> bool:
        return has_discount_claim(text) and not self.kb_has_discounts

    def is_bad(self, text: str) -> bool:
        return self.bad_price(text) or self.bad_discount(text)

    def has_valid_price(self, text: str) -> bool:
        return bool(find_amounts(text) & self.kb_amounts)

    def replacements(self, text: str) -> list[str]:
        out = []
        if self.bad_price(text):
            out.append(PRICE_CONFIRMATION_SENTENCE)
        if self.bad_discount(text):
            out.append(DISCOUNT_CONFIRMATION_SENTENCE)
        return out


def _finish(fragment: str, ending: str) -> str:
    """Tidy a kept clause into a sentence: drop trailing separators, restore end punctuation."""
    fragment = fragment.rstrip().rstrip(",;:—–-").rstrip()
    return fragment if fragment[-1:] in ".!?" else fragment + ending


def _ground_sentence(sentence: str, check: _Checker) -> list[str]:
    """Return the sentence(s) that replace one sentence containing an unsupported claim."""
    ending = sentence.rstrip()[-1:] if sentence.rstrip()[-1:] in ".!?" else "."
    clauses = [c for c in _CLAUSE_BOUNDARY.split(sentence) if c.strip()]
    kept: list[str] = []
    if check.has_valid_price(sentence):
        # Mixed sentence: keep the clauses with supported prices / no claims, drop the rest.
        kept = [c for c in clauses if not check.is_bad(c)]
    replacements = check.replacements(sentence)
    # Every unsupported amount is a derived one (difference / saving): explain that instead of
    # the generic "confirm the price" message, and keep the remaining wording a full sentence.
    if check.bad_price(sentence) and all(not check.bad_price(c) or _DERIVED.search(c)
                                         for c in clauses):
        replacements.remove(PRICE_CONFIRMATION_SENTENCE)
        text = _finish(" ".join(kept), "") if kept else ""
        if text and _COMPARISON_LEAD.match(text) and text[-1:] not in ".!?":
            return [f"{text}, {DERIVED_AMOUNT_CLAUSE}{ending}"] + replacements
        return ([_finish(text, ending)] if text else []) + [DERIVED_AMOUNT_SENTENCE] + replacements
    result = [_finish(" ".join(kept), ending)] if kept else []
    return result + replacements


def qualify_unsupported_prices(reply: str, knowledge_base: str) -> str:
    """Replace unsupported price/discount claims in a reply with a neutral confirmation message.

    * A sentence stating a price that is not in the knowledge base (or a discount, which the
      KB does not publish) is replaced by a neutral sentence asking the customer to confirm
      pricing with the NexiaFlow team — the unsupported amount is no longer shown.
    * In a sentence that also contains a valid KB price, only the offending clause is removed.
    * Lines without unsupported claims are returned exactly as written (valid KB prices,
      dates, durations, percentages, quantities and phone numbers are never touched).
    * Repeated neutral sentences are shown once. Idempotent: grounding a grounded reply
      returns it unchanged.
    """
    if not reply:
        return reply or ""
    check = _Checker(knowledge_base)
    if not check.is_bad(reply):
        return reply
    emitted: set[str] = set()
    out_lines: list[str] = []
    for line in reply.split("\n"):
        if not check.is_bad(line):
            out_lines.append(line)
            continue
        prefix = _LINE_PREFIX.match(line).group(1)
        sentences: list[str] = []
        for sentence in _SENTENCE_BOUNDARY.split(line[len(prefix):]):
            if not check.is_bad(sentence):
                sentences.append(sentence)
                continue
            for piece in _ground_sentence(sentence, check):
                is_neutral = piece in (PRICE_CONFIRMATION_SENTENCE, DISCOUNT_CONFIRMATION_SENTENCE,
                                       DERIVED_AMOUNT_SENTENCE)
                if is_neutral and piece in emitted:
                    continue                      # say each neutral message only once
                if is_neutral:
                    emitted.add(piece)
                sentences.append(piece)
        content = " ".join(s for s in sentences if s.strip())
        if content:
            out_lines.append(prefix + content)
    return "\n".join(out_lines)
