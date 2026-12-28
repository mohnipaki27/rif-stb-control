"""Billing & rental subscription helpers for RIF STB Control."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from .config import StbDevice


@dataclass
class BillingEvaluation:
    status: str  # "overdue" | "due_soon" | "active" | "unconfigured"
    days_remaining: Optional[int]
    badge_text: str
    detail_text: str
    due_date_str: str
    is_overdue: bool = False
    is_due_soon: bool = False


def parse_iso_date(value: str) -> Optional[date]:
    txt = (value or "").strip()
    if not txt:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def format_rupiah(amount: int) -> str:
    try:
        val = max(0, int(amount))
    except (TypeError, ValueError):
        val = 0
    if val <= 0:
        return "—"
    return "Rp " + f"{val:,}".replace(",", ".")


def format_date_id(d: Optional[date]) -> str:
    if not d:
        return "Belum diatur"
    months = (
        "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
        "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
    )
    return f"{d.day:02d} {months[d.month - 1]} {d.year}"


def evaluate_billing(dev: StbDevice, today: Optional[date] = None) -> BillingEvaluation:
    ref = today or date.today()
    due = parse_iso_date(dev.rental_due_date)
    if not due:
        return BillingEvaluation(
            status="unconfigured",
            days_remaining=None,
            badge_text="Tanpa Sewa",
            detail_text="Tanggal jatuh tempo belum diatur",
            due_date_str="—",
            is_overdue=False,
            is_due_soon=False,
        )

    diff = (due - ref).days
    due_str = format_date_id(due)
    if diff < 0:
        late = abs(diff)
        return BillingEvaluation(
            status="overdue",
            days_remaining=diff,
            badge_text=f"Telat {late} Hari",
            detail_text=f"Lewat jatuh tempo {late} hari (sejak {due_str})",
            due_date_str=due_str,
            is_overdue=True,
            is_due_soon=False,
        )
    if diff == 0:
        return BillingEvaluation(
            status="due_soon",
            days_remaining=0,
            badge_text="Jatuh Tempo Hari Ini",
            detail_text=f"Jatuh tempo hari ini ({due_str})",
            due_date_str=due_str,
            is_overdue=False,
            is_due_soon=True,
        )
    if diff <= 3:
        return BillingEvaluation(
            status="due_soon",
            days_remaining=diff,
            badge_text=f"H-{diff}",
            detail_text=f"Jatuh tempo {diff} hari lagi ({due_str})",
            due_date_str=due_str,
            is_overdue=False,
            is_due_soon=True,
        )
    return BillingEvaluation(
        status="active",
        days_remaining=diff,
        badge_text=f"Lunas ({diff}h)",
        detail_text=f"Aktif hingga {due_str} ({diff} hari lagi)",
        due_date_str=due_str,
        is_overdue=False,
        is_due_soon=False,
    )


def mark_device_paid(dev: StbDevice, extra_days: Optional[int] = None, today: Optional[date] = None) -> str:
    """Marks a device paid and advances rental_due_date cleanly. Returns new YYYY-MM-DD."""
    ref = today or date.today()
    cycle = extra_days if (extra_days is not None and extra_days > 0) else (dev.rental_cycle_days or 30)
    cur_due = parse_iso_date(dev.rental_due_date)
    base = cur_due if (cur_due and cur_due > ref) else ref
    new_due = base + timedelta(days=cycle)
    dev.last_paid_date = ref.isoformat()
    dev.rental_due_date = new_due.isoformat()
    return dev.rental_due_date


@dataclass
class FleetBillingSummary:
    overdue_count: int = 0
    overdue_amount: int = 0
    due_soon_count: int = 0
    active_count: int = 0
    active_revenue: int = 0
    unconfigured_count: int = 0
    private_count: int = 0
    locked_banner_count: int = 0
    locked_total_count: int = 0


def summarize_fleet_billing(devices: list[StbDevice], today: Optional[date] = None) -> FleetBillingSummary:
    summary = FleetBillingSummary()
    for dev in devices:
        if getattr(dev, "exclude_from_billing", False):
            summary.private_count += 1
            continue
        ev = evaluate_billing(dev, today=today)
        price = max(0, int(dev.rental_price or 0))
        if ev.status == "overdue":
            summary.overdue_count += 1
            summary.overdue_amount += price
        elif ev.status == "due_soon":
            summary.due_soon_count += 1
            summary.active_revenue += price
        elif ev.status == "active":
            summary.active_count += 1
            summary.active_revenue += price
        else:
            summary.unconfigured_count += 1
        if dev.is_locked:
            summary.locked_total_count += 1
            if dev.lock_mode == "banner":
                summary.locked_banner_count += 1
    return summary
