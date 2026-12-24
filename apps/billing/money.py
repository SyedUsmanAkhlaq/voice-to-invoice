from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
# Currencies without a minor unit: 500 JPY is sent to a payment provider as 500.
ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "VND", "XAF"}


def to_cents(value: Decimal) -> Decimal:
    """Round like an accountant. Money is always Decimal, never float."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def minor_units(amount: Decimal, currency: str) -> int:
    factor = 1 if currency.upper() in ZERO_DECIMAL else 100
    return int((amount * factor).to_integral_value(rounding=ROUND_HALF_UP))
