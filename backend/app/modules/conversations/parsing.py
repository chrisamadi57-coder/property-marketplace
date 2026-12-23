"""Reading what people type."""

import re
from decimal import Decimal

_AMOUNT = re.compile(
    r"^(?:ngn|n|₦)?\s*(?P<number>\d{1,3}(?:,\d{3})+|\d+)(?P<fraction>\.\d+)?\s*"
    r"(?P<unit>k|thousand|m|mil|million|b|bn|billion)?\s*(?:naira)?\s*"
    r"(?P<period>(?:per|a|/)\s*(?:month|year|annum)|/?\s*(?:monthly|yearly|annually|pm|pa))?$"
)
_UNITS = {"k": 3, "thousand": 3, "m": 6, "mil": 6, "million": 6, "b": 9, "bn": 9, "billion": 9}
SMALLEST_BUDGET = Decimal(1000)
LARGEST_BUDGET = Decimal("999999999999")


def parse_budget(value: str) -> Decimal | None:
    """ "2.5m", "800k", "₦2,500,000" or "300k per month" (returned as a yearly amount)."""
    match = _AMOUNT.match(value.strip().lower())
    if not match:
        return None
    number = Decimal(match["number"].replace(",", "") + (match["fraction"] or ""))
    amount = number.scaleb(_UNITS.get(match["unit"] or "", 0))
    period = match["period"] or ""
    if "month" in period or period.strip(" /") == "pm":
        amount *= 12
    if not SMALLEST_BUDGET <= amount <= LARGEST_BUDGET:
        return None
    return amount.quantize(Decimal("0.01"))
