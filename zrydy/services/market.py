"""Validation rules for Zrydy Market listings and customer enquiries."""
from decimal import Decimal, InvalidOperation

_LISTING_TYPES = frozenset({"product", "service"})
_PRICE_TYPES = frozenset({"fixed", "starting_at", "quote", "negotiable"})
_CURRENCIES = frozenset({"USD", "EUR", "GBP", "NGN", "CAD", "AUD", "INR", "ZAR", "KES", "GHS"})


def validate_market_listing(data):
    if not isinstance(data, dict):
        raise ValueError("Listing details must be provided.")

    title = " ".join(str(data.get("title") or "").split())
    description = str(data.get("description") or "").strip()
    listing_type = str(data.get("listing_type") or "product").strip().casefold()
    category = " ".join(str(data.get("category") or "").split())
    price_type = str(data.get("price_type") or "quote").strip().casefold()
    currency_code = str(data.get("currency_code") or "").strip().upper() or None
    raw_amount = str(data.get("price_amount") or "").strip()

    if not 3 <= len(title) <= 120:
        raise ValueError("Listing title must be between 3 and 120 characters.")
    if len(description) > 3000:
        raise ValueError("Description must be 3,000 characters or fewer.")
    if listing_type not in _LISTING_TYPES:
        raise ValueError("Choose Product or Service.")
    if not 2 <= len(category) <= 60:
        raise ValueError("Category must be between 2 and 60 characters.")
    if price_type not in _PRICE_TYPES:
        raise ValueError("Choose a valid pricing option.")

    amount = None
    if raw_amount:
        try:
            amount_decimal = Decimal(raw_amount)
        except InvalidOperation as exc:
            raise ValueError("Enter a valid price amount.") from exc
        if not amount_decimal.is_finite() or amount_decimal < 0 or amount_decimal > Decimal("9999999999.99"):
            raise ValueError("Price must be a non-negative amount within the supported limit.")
        amount = format(amount_decimal.quantize(Decimal("0.01")), "f")

    if price_type in {"fixed", "starting_at"}:
        if amount is None or currency_code is None:
            raise ValueError("A price amount and currency are required for this pricing option.")
    elif amount is not None or currency_code is not None:
        raise ValueError("Use Quote or Negotiable when no fixed amount is being shown.")

    if currency_code and (len(currency_code) != 3 or not currency_code.isascii() or not currency_code.isalpha()):
        raise ValueError("Currency must be a three-letter code.")
    # The code is syntax-checked only. Currency support and country rules must
    # be checked against maintained registries before checkout or tax use.

    return {
        "title": title,
        "description": description,
        "listing_type": listing_type,
        "category": category,
        "price_type": price_type,
        "price_amount": amount,
        "currency_code": currency_code,
    }


def validate_market_enquiry(message):
    message = str(message or "").strip()
    if not 10 <= len(message) <= 2000:
        raise ValueError("Your enquiry must be between 10 and 2,000 characters.")
    return message
