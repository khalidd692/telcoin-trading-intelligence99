"""Generate the invoice and quote HTML from strict numeric amounts."""
import math


def _amount(data, field):
    if not isinstance(data, dict):
        raise ValueError("Input must be a dict")
    value = data.get(field, 0)
    if type(value) not in (int, float):
        raise ValueError(f"{field} must be a number")
    try:
        amount = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field} must be finite") from exc
    if not math.isfinite(amount) or amount < 0:
        raise ValueError(f"{field} must be finite and non-negative")
    return amount


def generate_invoice(data):
    amount = _amount(data, "amount")
    return f"<html><body><h1>Invoice</h1><p>Amount: {amount:.2f}</p></body></html>".encode("utf-8")


def generate_quote(data):
    value = _amount(data, "value")
    return f"<html><body><h1>Quote</h1><p>Value: {value:.2f}</p></body></html>".encode("utf-8")
