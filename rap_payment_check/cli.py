import sys
from .records import parse_borrower, InvalidInput
from .checks import check_borrower

USAGE = 'usage: python3 -B -m rap_payment_check FILE...\nChecks made-up Repayment Assistance Plan months. Engineering demo on made-up numbers; not advice.\n'
FOOTER = 'rounding: cents, half up (the statute and the rule text set no rounding rule)\nnot checked: real servicer rules, daily interest, capitalization events, FFEL or excepted loans, spouse loan debt, standard-plan comparisons, tax effects\n'


def read_file(path):
    with open(path, 'rb') as f:
        return f.read(1000001)


def check_bytes(data):
    return check_borrower(parse_borrower(data))


def render(name, report):
    lines = []
    for finding in report.findings:
        month = f' month {finding.month}' if finding.month is not None else ''
        lines.append(f'{name}{month} {finding.check_id} {finding.severity}: {finding.message}\n')
    lines.append(f'{name} schedule: month due paid interest to_interest to_fees to_principal waived match ending_principal unpaid_interest count\n')
    for r in report.schedule.rows:
        values = (r.due, r.month.paid, r.interest, r.to_interest, r.to_fees, r.to_principal, r.waived, r.match, r.ending_principal, r.unpaid_interest)
        cells = ' '.join(f'{v:.2f}' for v in values)
        lines.append(f'{name} schedule: {r.number} {cells} {r.count}\n')
    return ''.join(lines)


def main(argv, stdout, stderr, reader=read_file):
    for arg in argv:
        if arg in ('-h', '--help'):
            stdout.write(USAGE)
            return 0
        if arg.startswith('-'):
            stderr.write(USAGE + f'error: unknown option {arg}\n')
            return 2
    if not argv:
        stderr.write(USAGE + 'error: no FILE given\n')
        return 2
    result = 0
    rendered = False
    for path in argv:
        try:
            report = check_bytes(reader(path))
        except OSError:
            stderr.write(f'{path}: error: cannot read file\n')
            result = 2
        except InvalidInput as exc:
            stderr.write(f'{path}: invalid: {exc}\n')
            result = 2
        else:
            stdout.write(render(path, report))
            rendered = True
            if report.has_error and result == 0:
                result = 1
    if rendered:
        stdout.write(FOOTER)
    return result


def main_cli() -> int:
    """Console-script entry point: run main() on the process arguments."""
    return main(sys.argv[1:], sys.stdout, sys.stderr)
