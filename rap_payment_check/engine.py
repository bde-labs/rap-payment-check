from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Tuple
from .records import Borrower, Month

ZERO = Decimal('0.00')
FIFTY = Decimal('50.00')


def cents(x):
    return x.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def band_percent(agi):
    if agi <= 10000:
        return 0
    for p in range(1, 10):
        if agi <= 10000 * (p + 1):
            return p
    return 10


@dataclass(frozen=True)
class Payment:
    percent: int
    base: Decimal
    monthly: Decimal
    dependent_cut: Decimal
    computed: Decimal


def applicable_payment(agi: Decimal, dependents: int) -> Payment:
    percent = band_percent(agi)
    base = Decimal('120.00') if percent == 0 else cents(agi * percent / 100)
    monthly = cents(base / 12)
    cut = FIFTY * dependents
    return Payment(percent, base, monthly, cut, max(monthly - cut, Decimal('10.00')))


@dataclass(frozen=True)
class Row:
    number: int
    month: Month
    due: Decimal
    interest: Decimal
    to_interest: Decimal
    to_fees: Decimal
    to_principal: Decimal
    waived: Decimal
    match: Decimal
    ending_principal: Decimal
    unpaid_interest: Decimal
    unpaid_fees: Decimal
    overpaid: Decimal
    count: int
    qualifying: bool
    eligible: bool
    cancelled: Optional[Decimal]


@dataclass(frozen=True)
class Schedule:
    payment: Payment
    rows: Tuple[Row, ...]
    ignored_from: Optional[int]
    ended_by: str


def build_schedule(borrower: Borrower) -> Schedule:
    payment = applicable_payment(borrower.agi, borrower.dependents)
    principal, fees, carried, count = borrower.principal, borrower.unpaid_fees, ZERO, borrower.qualifying_payments
    rows = []
    ended = ''
    ignored = None
    for n, month in enumerate(borrower.months, 1):
        interest = cents(principal * borrower.apr / 12)
        owed = principal + carried + interest + fees
        due = min(payment.computed, owed)
        applied = min(month.paid, owed)
        overpaid = month.paid - applied
        old_part = min(applied, carried)
        remaining = applied - old_part
        month_part = min(remaining, interest)
        remaining -= month_part
        to_fees = min(remaining, fees)
        to_principal = remaining - to_fees
        qualifying = month.on_time and month.paid >= due
        eligible = qualifying and not month.advance_due_date
        uncovered = interest - month_part
        waived = uncovered if eligible else ZERO
        carried = carried - old_part + uncovered - waived
        principal -= to_principal
        fees -= to_fees
        match = min(min(FIFTY, month.paid) - to_principal, principal) if eligible and to_principal < FIFTY else ZERO
        principal -= match
        if qualifying:
            count += 1
        cancelled = None
        if qualifying and count == 360:
            cancelled = principal + carried + fees
            principal = carried = fees = ZERO
        rows.append(Row(n, month, due, interest, old_part + month_part, to_fees, to_principal, waived, match, principal, carried, fees, overpaid, count, qualifying, eligible, cancelled))
        if cancelled is not None or principal + carried + fees == 0:
            ended = 'cancelled' if cancelled is not None else 'paid off'
            if n < len(borrower.months):
                ignored = n + 1
            break
    return Schedule(payment, tuple(rows), ignored, ended)
