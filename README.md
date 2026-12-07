# rap-payment-check

Recompute a made-up month-by-month Repayment Assistance Plan (RAP) statement and name every line that does not match the rule.

[![Checks](https://github.com/bde-labs/rap-payment-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/rap-payment-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/rap-payment-check rap-payment-check borrower.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/rap-payment-check
rap-payment-check borrower.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/rap-payment-check.git && cd rap-payment-check
python3 -B -m rap_payment_check samples/statement-errors.json
python3 -B -m rap_payment_check samples/clean.json
bash check
```

Output of `python3 -B -m rap_payment_check samples/statement-errors.json` (exit code 1):

```text
samples/statement-errors.json payment info: AGI 10,000.00 is in the flat $120 band: base 120.00, 10.00 a month, minus 50.00 for 1 dependent, raised to the 10.00 floor = 10.00 due
samples/statement-errors.json month 1 match-credit error: the payment took 15.00 off principal, so the match is min(50.00, 75.00) - 15.00 = 35.00; statement says 0.00
samples/statement-errors.json month 1 ending-principal error: ending principal is 19,950.00; statement says 19,985.00
samples/statement-errors.json month 2 interest-waived error: an on-time payment of the amount due leaves 49.85 of this month's interest uncovered, and it is not charged; statement says 0.00
samples/statement-errors.json month 2 interest-charged error: ending principal is 19,940.00; statement says 20,000.00, 60.00 higher; the 49.85 of waived interest must not be charged
samples/statement-errors.json qualifying-count info: qualifying payments: 0 before, 2 after (360 cancels the balance)
samples/statement-errors.json schedule: month due paid interest to_interest to_fees to_principal waived match ending_principal unpaid_interest count
samples/statement-errors.json schedule: 1 10.00 75.00 60.00 60.00 0.00 15.00 0.00 35.00 19950.00 0.00 1
samples/statement-errors.json schedule: 2 10.00 10.00 59.85 10.00 0.00 0.00 49.85 10.00 19940.00 0.00 2
rounding: cents, half up (the statute and the rule text set no rounding rule)
not checked: real servicer rules, daily interest, capitalization events, FFEL or excepted loans, spouse loan debt, standard-plan comparisons, tax effects
```

**Engineering demo on made-up numbers. Not financial or legal advice.** The tool recomputes a month of the federal
student loan Repayment Assistance Plan (RAP) from made-up numbers and names each line of a made-up statement that
does not match. It never recommends or compares plans. It only reads the files you give it: no network, no real
account, no servicer site. Use made-up numbers only; never enter a real name, loan number, income or tax return.
The Department of Education's own figures always win.

## Run

```
python3 -B -m rap_payment_check FILE.json...
bash check
```

Python 3.9 or newer, standard library only. Exit 0: no error. Exit 1: at least one `error` finding. Exit 2: a usage
error, or a file that cannot be read or is not a valid borrower file (the reason goes to standard error).

## Input

One made-up borrower per JSON file. Money is a string with up to 2 decimals, such as `"50000.00"`.

| Key | Required | Meaning |
|---|---|---|
| `agi` | yes | Adjusted gross income for the year. |
| `dependents` | yes | Integer, 0 to 99. |
| `filing` | yes | `single`, `joint` or `separate`. Give only the income and dependents the rule counts; no spouse field is read. |
| `principal` | yes | Outstanding principal at the start, more than 0. |
| `apr` | yes | Annual interest rate as a string from `"0"` to `"1"`, such as `"0.07"`. |
| `unpaid_fees` | no | Fees owed at the start. Default `"0"`. |
| `qualifying_payments` | no | Qualifying payments made before the first month, 0 to 359. Default 0. |
| `months` | yes | 1 to 600 rows, one per monthly payment. |

Each month row: `paid` (required), `on_time` (default `true`), `advance_due_date` (default `false`: `true` means the
payment moved the next due date forward), and `stated` (optional): the statement's `payment_due`,
`interest_accrued`, `interest_waived`, `match_credit` and `ending_principal`. Any other key makes the file invalid.

## Rules used

- Base payment by AGI: $120 for AGI up to and including $10,000; then 1% of the whole AGI for more than $10,000 up
  to $20,000, 2% up to $30,000, and so on by 1 point for each $10,000 band to 9% up to $100,000; 10% above
  $100,000. The percent applies to the whole income, so one cent can move the payment to the next band.
- Monthly payment: base / 12, minus $50 for each dependent. Below $10 it is $10. When the balance owed is below
  that, the payment is the balance.
- A payment goes first to interest, then to fees, then to principal. Interest for a month is
  principal x apr / 12, on principal only.
- When an on-time payment of the amount due does not cover the month's interest, the rest of that month's interest
  is waived (not charged).
- When an on-time payment of the amount due takes less than $50 off principal, principal is cut by an extra
  min($50, payment) minus the part of the payment that went to principal.
- A month that moves the due date forward gets no match. The rule text does not settle whether its interest is
  waived, so the tool keeps uncovered interest owed for that month and does not check the stated waived figure.
- A late or short month gets no waiver and no match and does not count. Its uncovered interest stays owed and is
  paid first next month.
- At 360 qualifying payments, the remaining balance is cancelled.

Unpaid fees count in the balance owed for the final payment and are cancelled with the rest at 360. The statute
names only principal and interest there; no sample uses fees.

The statute and the rule text set no rounding rule. The tool rounds every amount to cents, half up, and says so in
its output. A stated figure within 0.01 of the tool's figure is accepted.

## Output

One line per finding, `<file> month <n> <check-id> <severity>: <message>` (file-level findings have no month),
then the schedule as `<file> schedule:` lines with the columns `month due paid interest to_interest to_fees
to_principal waived match ending_principal unpaid_interest count`. After all files, once, the rounding rule and
the list of what is not checked.

| Check id | Severity | When |
|---|---|---|
| `payment` | info | Always: how the monthly payment was found. |
| `payment-due` | error | The stated payment due differs. |
| `interest-accrued` | error | The stated interest differs. |
| `interest-waived` | error | The stated waived interest differs. |
| `interest-charged` | error | A month with waived interest shows a higher principal than the tool. |
| `ending-principal` | error | The stated ending principal differs. |
| `match-credit` | error | The stated matching principal credit differs. |
| `cancel` | error | The month of payment 360 still shows a principal balance. |
| `match-skipped` | warning | A month that moves the due date forward. |
| `interest-advance` | warning | The same month: its interest waiver is not modelled. |
| `overpaid` | warning | The payment is more than everything still owed. |
| `ignored-months` | warning | Rows after the loan was paid off or cancelled. |
| `late` | info | A late month. |
| `short` | info | An on-time month that paid less than the amount due. |
| `cancelled` | info | Payment 360: the amount cancelled. |
| `qualifying-count` | info | Qualifying payments before and after the file. |

## Not covered

Real servicer rules, daily interest, capitalization events, FFEL or excepted loans, spouse loan debt,
standard-plan comparisons, tax effects, deferment and forbearance, months with no payment, the
missing-income payment, and qualifying credit for months skipped by an advanced due date.

## Sources

- Higher Education Act section 455(q), added by Public Law 119-21, section 82001(d) (139 Stat. 342 to 345).
- 34 CFR 685.209, version dated 2026-07-01: (b)(2), (b)(3), (f)(5), (g)(3)(ii), (h)(4), (k)(7), (k)(8), (o)(2)
  and (o)(3).

## Contributing

Bug reports and rule corrections are welcome. Open an issue at https://github.com/bde-labs/rap-payment-check/issues, or start a
thread at https://github.com/bde-labs/rap-payment-check/discussions. Run `bash check` before you send a change; it must exit 0.
