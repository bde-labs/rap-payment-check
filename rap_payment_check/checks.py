from dataclasses import dataclass
from decimal import Decimal
from typing import List, Optional
from .engine import build_schedule, Schedule
from .records import Borrower


@dataclass(frozen=True)
class Finding:
    month: Optional[int]
    check_id: str
    severity: str
    message: str


@dataclass
class Report:
    schedule: Schedule
    findings: List[Finding]

    @property
    def has_error(self):
        return any(f.severity == 'error' for f in self.findings)


def money(value):
    return f'{value:,.2f}'


def check_borrower(borrower: Borrower) -> Report:
    schedule = build_schedule(borrower)
    payment = schedule.payment
    findings = []

    def add(n, check_id, severity, message):
        findings.append(Finding(n, check_id, severity, message))

    def explain(due):
        band = 'flat $120 band' if payment.percent == 0 else f'{payment.percent}% band'
        result = f'AGI {money(borrower.agi)} is in the {band}: base {money(payment.base)}, {money(payment.monthly)} a month'
        if borrower.dependents:
            suffix = 'dependent' if borrower.dependents == 1 else 'dependents'
            result += f', minus {money(payment.dependent_cut)} for {borrower.dependents} {suffix}'
        if payment.monthly - payment.dependent_cut < Decimal('10.00'):
            result += ', raised to the 10.00 floor'
        if due < payment.computed:
            result += f', cut to the remaining balance {money(due)}'
        return result + f' = {money(due)} due'

    add(None, 'payment', 'info', explain(payment.computed))
    for row in schedule.rows:
        n, month, stated = row.number, row.month, row.month.stated
        def differs(key, value):
            return key in stated and abs(stated[key] - value) > Decimal('0.01')
        def says(key):
            return f'statement says {money(stated[key])}'
        if not month.on_time:
            add(n, 'late', 'info', 'paid late: no interest waiver, no match and not a qualifying payment; late months are not modelled further')
        elif month.paid < row.due:
            add(n, 'short', 'info', f'paid {money(month.paid)} is less than the {money(row.due)} due: no interest waiver, no match and not a qualifying payment')
        if row.overpaid > 0:
            add(n, 'overpaid', 'warning', f'paid {money(month.paid)} is more than the {money(month.paid - row.overpaid)} still owed; {money(row.overpaid)} is not applied')
        if month.advance_due_date:
            add(n, 'match-skipped', 'warning', 'no match when a payment moves the due date forward')
            add(n, 'interest-advance', 'warning', 'the rule text does not settle whether interest is waived in a month that moves the due date forward; uncovered interest stays owed here and the waived figure is not checked')
        if differs('payment_due', row.due):
            add(n, 'payment-due', 'error', explain(row.due) + '; ' + says('payment_due'))
        if differs('interest_accrued', row.interest):
            add(n, 'interest-accrued', 'error', f'interest for the month is {money(row.interest)} (principal x apr / 12, cents half up); ' + says('interest_accrued'))
        if not month.advance_due_date and differs('interest_waived', row.waived):
            if row.eligible:
                message = f"an on-time payment of the amount due leaves {money(row.waived)} of this month's interest uncovered, and it is not charged"
            else:
                message = 'only an on-time payment of the amount due earns the waiver, so 0.00 is waived'
            add(n, 'interest-waived', 'error', message + '; ' + says('interest_waived'))
        if differs('match_credit', row.match):
            if row.match > 0:
                message = f'the payment took {money(row.to_principal)} off principal, so the match is min(50.00, {money(month.paid)}) - {money(row.to_principal)} = {money(row.match)}'
            elif month.advance_due_date:
                message = 'no match when a payment moves the due date forward, so the match is 0.00'
            elif not row.eligible:
                message = 'only an on-time payment of the amount due earns a match, so the match is 0.00'
            else:
                message = f'the payment took {money(row.to_principal)} off principal, so the match is 0.00'
            add(n, 'match-credit', 'error', message + '; ' + says('match_credit'))
        if differs('ending_principal', row.ending_principal):
            if row.cancelled is not None:
                check_id = 'cancel'
                message = 'this is qualifying payment 360, so the remaining balance is cancelled and principal is 0.00; ' + says('ending_principal')
            elif row.waived > 0 and stated['ending_principal'] > row.ending_principal:
                check_id = 'interest-charged'
                message = f'ending principal is {money(row.ending_principal)}; {says("ending_principal")}, {money(stated["ending_principal"] - row.ending_principal)} higher; the {money(row.waived)} of waived interest must not be charged'
            else:
                check_id = 'ending-principal'
                message = f'ending principal is {money(row.ending_principal)}; ' + says('ending_principal')
            add(n, check_id, 'error', message)
        if row.cancelled is not None:
            add(n, 'cancelled', 'info', f'qualifying payment 360: the remaining balance {money(row.cancelled)} is cancelled')
    if schedule.ignored_from is not None:
        first, last = schedule.ignored_from, len(borrower.months)
        span = f'month {first}' if first == last else f'months {first} to {last}'
        add(None, 'ignored-months', 'warning', f'{span} not checked: the loan was {schedule.ended_by} in month {first - 1}')
    add(None, 'qualifying-count', 'info', f'qualifying payments: {borrower.qualifying_payments} before, {schedule.rows[-1].count} after (360 cancels the balance)')
    return Report(schedule, findings)
