"""Order exports: file names, CSV rows and one-line headlines."""

from .durations import format_duration
from .money import format_cents
from .textutil import csv_field, slugify, truncate


def order_filename(customer: str, order_id: int) -> str:
    """('Zoë Smith', 7) -> 'zoe-smith-000007.csv'."""
    return f"{slugify(customer)}-{order_id:06d}.csv"


def order_row(order: dict) -> str:
    """CSV row: id, customer, number of units, total, delivery window."""
    units = sum(order["items"].values())
    fields = [str(order["id"]), order["customer"], str(units),
              format_cents(order["total_cents"]), format_duration(order["delivery_s"])]
    return ",".join(csv_field(f) for f in fields)


def headline(order: dict, width: int = 30) -> str:
    """'#7 Zoë Smith: 3 items', cut to `width`."""
    units = sum(order["items"].values())
    noun = "item" if units == 1 else "items"
    return truncate(f"#{order['id']} {order['customer']}: {units} {noun}", width)
