"""Closed test list for rap_payment_check. Every input is built in memory; no file is written."""
import io
import json
import random
import unittest
from decimal import Decimal

from rap_payment_check.checks import check_borrower
from rap_payment_check.cli import FOOTER, USAGE, check_bytes, main, render
from rap_payment_check.engine import applicable_payment, build_schedule
from rap_payment_check.records import InvalidInput, parse_borrower


def doc(agi="30000", principal="50000.00", apr="0.07", months=None, dependents=0, **extra):
    data = {"agi": agi, "dependents": dependents, "filing": "single", "principal": principal, "apr": apr,
            "months": months if months is not None else [{"paid": "50.00"}]}
    data.update(extra)
    return json.dumps(data).encode()


def lines(data):
    """Finding lines (no schedule lines) for one file named x.json."""
    return [line for line in render("x.json", check_bytes(data)).splitlines() if " schedule: " not in line]


def row(data, number=1):
    return check_bytes(data).schedule.rows[number - 1]



class _Raises:
    def __enter__(self):
        return self

    def __exit__(self, kind, exc, tb):
        if kind is None:
            raise AssertionError("InvalidInput was not raised")
        if not issubclass(kind, InvalidInput):
            return False
        self.exception = exc
        return True


def self_raises():
    return _Raises()


class BandTable(unittest.TestCase):
    def due(self, agi, dependents=0):
        pay = applicable_payment(Decimal(agi), dependents)
        return f"{pay.base:.2f} {pay.computed:.2f}"

    def test_band_10000_flat(self):
        self.assertEqual(self.due("10000"), "120.00 10.00")

    def test_band_10000_01_floor(self):
        self.assertEqual(self.due("10000.01"), "100.00 10.00")

    def test_band_20000(self):
        self.assertEqual(self.due("20000"), "200.00 16.67")

    def test_band_20000_01_cliff(self):
        self.assertEqual(self.due("20000.01"), "400.00 33.33")

    def test_band_50000_three_dependents(self):
        self.assertEqual(self.due("50000", 3), "2000.00 16.67")

    def test_band_60000_two_dependents(self):
        self.assertEqual(self.due("60000", 2), "3000.00 150.00")

    def test_band_30000_five_dependents_floor(self):
        self.assertEqual(self.due("30000", 5), "600.00 10.00")

    def test_band_100000(self):
        self.assertEqual(self.due("100000"), "9000.00 750.00")

    def test_band_100000_01(self):
        self.assertEqual(self.due("100000.01"), "10000.00 833.33")

    def test_band_agi_zero(self):
        self.assertEqual(self.due("0"), "120.00 10.00")

    def test_final_payment_cut_to_balance(self):
        data = doc(agi="60000", principal="6.00", apr="0",
                   months=[{"paid": "6.00", "stated": {"payment_due": "10.00"}}])
        self.assertEqual(f"{row(data).due:.2f}", "6.00")
        found = lines(data)
        self.assertIn("x.json payment info: AGI 60,000.00 is in the 5% band: base 3,000.00, 250.00 a month = 250.00 due",
                      found)
        self.assertIn("x.json month 1 payment-due error: AGI 60,000.00 is in the 5% band: base 3,000.00, 250.00 a"
                      " month, cut to the remaining balance 6.00 = 6.00 due; statement says 10.00", found)


class OneMonth(unittest.TestCase):
    def cells(self, data):
        r = row(data)
        return " ".join(f"{v:.2f}" for v in (r.interest, r.to_interest, r.to_principal, r.waived, r.match,
                                             r.ending_principal))

    def test_month_full_payment_no_match(self):
        data = doc(agi="60000", principal="20000.00", apr="0.07", months=[{"paid": "250.00"}])
        self.assertEqual(self.cells(data), "116.67 116.67 133.33 0.00 0.00 19866.67")

    def test_month_interest_waived_and_match(self):
        data = doc(agi="30000", principal="50000.00", apr="0.07", months=[{"paid": "50.00"}])
        self.assertEqual(self.cells(data), "291.67 50.00 0.00 241.67 50.00 49950.00")

    def test_month_flat_band_waiver_and_match(self):
        data = doc(agi="10000", principal="20000.00", apr="0.06", months=[{"paid": "10.00"}])
        self.assertEqual(self.cells(data), "100.00 10.00 0.00 90.00 10.00 19990.00")

    def test_month_partial_principal_match(self):
        data = doc(agi="10000", principal="20000.00", apr="0.036", months=[{"paid": "75.00"}])
        self.assertEqual(self.cells(data), "60.00 60.00 15.00 0.00 35.00 19950.00")

    def test_month_zero_rate_no_match(self):
        data = doc(agi="10000", principal="20000.00", apr="0", months=[{"paid": "75.00"}])
        self.assertEqual(self.cells(data), "0.00 0.00 75.00 0.00 0.00 19925.00")

    def test_twelve_months(self):
        data = doc(agi="30000", principal="50000.00", apr="0.07", months=[{"paid": "50.00"}] * 12)
        rows = check_bytes(data).schedule.rows
        self.assertEqual(f"{rows[-1].ending_principal:.2f}", "49400.00")
        self.assertEqual(f"{sum(r.waived for r in rows):.2f}", "2880.76")
        self.assertEqual(f"{sum(r.match for r in rows):.2f}", "600.00")
        self.assertEqual(rows[-1].count, 12)

    def test_unpaid_interest_carries_after_late_month(self):
        months = [{"paid": "50.00", "on_time": False}, {"paid": "300.00"}]
        data = doc(agi="30000", principal="50000.00", apr="0.07", months=months)
        first, second = check_bytes(data).schedule.rows
        self.assertEqual(f"{first.unpaid_interest:.2f} {first.ending_principal:.2f}", "241.67 50000.00")
        self.assertEqual(f"{second.to_interest:.2f} {second.to_principal:.2f} {second.waived:.2f} {second.match:.2f}",
                         "300.00 0.00 233.34 50.00")
        self.assertEqual(f"{second.unpaid_interest:.2f} {second.ending_principal:.2f}", "0.00 49950.00")

    def test_fees_paid_after_interest_before_principal(self):
        data = doc(agi="60000", principal="20000.00", apr="0.07", unpaid_fees="20.00", months=[{"paid": "250.00"}])
        r = row(data)
        self.assertEqual(f"{r.to_interest:.2f} {r.to_fees:.2f} {r.to_principal:.2f} {r.ending_principal:.2f}",
                         "116.67 20.00 113.33 19886.67")


class StatementChecks(unittest.TestCase):
    def test_payment_due_mismatch_names_band(self):
        data = doc(agi="20000.01", months=[{"paid": "33.33", "stated": {"payment_due": "16.67"}}])
        self.assertIn("x.json month 1 payment-due error: AGI 20,000.01 is in the 2% band: base 400.00, 33.33 a month"
                      " = 33.33 due; statement says 16.67", lines(data))

    def test_payment_due_message_dependents_and_floor(self):
        data = doc(agi="30000", dependents=5, months=[{"paid": "10.00", "stated": {"payment_due": "0.00"}}])
        self.assertIn("x.json month 1 payment-due error: AGI 30,000.00 is in the 2% band: base 600.00, 50.00 a month,"
                      " minus 250.00 for 5 dependents, raised to the 10.00 floor = 10.00 due; statement says 0.00",
                      lines(data))

    def test_one_cent_difference_is_accepted(self):
        data = doc(months=[{"paid": "50.00", "stated": {"payment_due": "50.01", "interest_waived": "241.66"}}])
        self.assertEqual([l for l in lines(data) if " error: " in l], [])

    def test_interest_waived_and_charged(self):
        stated = {"interest_waived": "0.00", "ending_principal": "50191.67"}
        found = lines(doc(months=[{"paid": "50.00", "stated": stated}]))
        self.assertIn("x.json month 1 interest-waived error: an on-time payment of the amount due leaves 241.67 of"
                      " this month's interest uncovered, and it is not charged; statement says 0.00", found)
        self.assertIn("x.json month 1 interest-charged error: ending principal is 49,950.00; statement says"
                      " 50,191.67, 241.67 higher; the 241.67 of waived interest must not be charged", found)

    def test_match_credit_mismatch(self):
        data = doc(agi="10000", principal="20000.00", apr="0.036",
                   months=[{"paid": "75.00", "stated": {"match_credit": "0.00"}}])
        self.assertIn("x.json month 1 match-credit error: the payment took 15.00 off principal, so the match is"
                      " min(50.00, 75.00) - 15.00 = 35.00; statement says 0.00", lines(data))

    def test_match_credit_on_ineligible_month(self):
        stated = {"match_credit": "50.00", "interest_waived": "241.67"}
        found = lines(doc(months=[{"paid": "50.00", "on_time": False, "stated": stated}]))
        self.assertIn("x.json month 1 match-credit error: only an on-time payment of the amount due earns a match,"
                      " so the match is 0.00; statement says 50.00", found)
        self.assertIn("x.json month 1 interest-waived error: only an on-time payment of the amount due earns the"
                      " waiver, so 0.00 is waived; statement says 241.67", found)

    def test_advance_due_date_warnings(self):
        stated = {"interest_waived": "99.00", "match_credit": "50.00"}
        data = doc(months=[{"paid": "300.00", "advance_due_date": True, "stated": stated}])
        found = lines(data)
        self.assertIn("x.json month 1 match-skipped warning: no match when a payment moves the due date forward", found)
        self.assertIn("x.json month 1 interest-advance warning: the rule text does not settle whether interest is"
                      " waived in a month that moves the due date forward; uncovered interest stays owed here and"
                      " the waived figure is not checked", found)
        self.assertIn("x.json month 1 match-credit error: no match when a payment moves the due date forward, so the"
                      " match is 0.00; statement says 50.00", found)
        self.assertFalse(any(" interest-waived " in l for l in found))
        r = row(data)
        self.assertEqual(f"{r.match:.2f} {r.to_principal:.2f} {r.ending_principal:.2f} {r.count}",
                         "0.00 8.33 49991.67 1")

    def test_late_month(self):
        found = lines(doc(months=[{"paid": "50.00", "on_time": False}]))
        self.assertIn("x.json month 1 late info: paid late: no interest waiver, no match and not a qualifying payment;"
                      " late months are not modelled further", found)
        self.assertIn("x.json qualifying-count info: qualifying payments: 0 before, 0 after (360 cancels the balance)",
                      found)

    def test_short_payment(self):
        data = doc(months=[{"paid": "40.00"}])
        self.assertIn("x.json month 1 short info: paid 40.00 is less than the 50.00 due: no interest waiver, no match"
                      " and not a qualifying payment", lines(data))
        r = row(data)
        self.assertEqual(f"{r.waived:.2f} {r.match:.2f} {r.unpaid_interest:.2f} {r.count}", "0.00 0.00 251.67 0")

    def test_interest_accrued_mismatch(self):
        data = doc(months=[{"paid": "50.00", "stated": {"interest_accrued": "290.00"}}])
        self.assertIn("x.json month 1 interest-accrued error: interest for the month is 291.67 (principal x apr / 12,"
                      " cents half up); statement says 290.00", lines(data))

    def test_ending_principal_mismatch(self):
        stated = {"ending_principal": "19900.00", "match_credit": "5.00"}
        found = lines(doc(agi="60000", principal="20000.00", months=[{"paid": "250.00", "stated": stated}]))
        self.assertIn("x.json month 1 ending-principal error: ending principal is 19,866.67; statement says 19,900.00",
                      found)
        self.assertIn("x.json month 1 match-credit error: the payment took 133.33 off principal, so the match is 0.00;"
                      " statement says 5.00", found)

    def test_overpaid_warning(self):
        data = doc(agi="60000", principal="100.00", apr="0", months=[{"paid": "150.00"}])
        self.assertIn("x.json month 1 overpaid warning: paid 150.00 is more than the 100.00 still owed; 50.00 is not"
                      " applied", lines(data))


class Forgiveness(unittest.TestCase):
    def test_cancel_at_360_with_balance_shown(self):
        months = [{"paid": "50.00"}] * 359 + [{"paid": "50.00", "stated": {"ending_principal": "32050.00"}}]
        found = lines(doc(months=months))
        self.assertIn("x.json month 360 cancel error: this is qualifying payment 360, so the remaining balance is"
                      " cancelled and principal is 0.00; statement says 32,050.00", found)
        self.assertIn("x.json month 360 cancelled info: qualifying payment 360: the remaining balance 32,000.00 is"
                      " cancelled", found)

    def test_359_rows_no_cancel(self):
        found = lines(doc(months=[{"paid": "50.00"}] * 359))
        self.assertFalse(any(" cancel error: " in l or " cancelled info: " in l for l in found))
        self.assertIn("x.json qualifying-count info: qualifying payments: 0 before, 359 after (360 cancels the"
                      " balance)", found)

    def test_cancelled_then_ignored_months(self):
        data = doc(qualifying_payments=358, months=[{"paid": "50.00"}] * 4)
        found = lines(data)
        self.assertIn("x.json month 2 cancelled info: qualifying payment 360: the remaining balance 49,900.00 is"
                      " cancelled", found)
        self.assertIn("x.json ignored-months warning: months 3 to 4 not checked: the loan was cancelled in month 2",
                      found)
        self.assertEqual(len(check_bytes(data).schedule.rows), 2)

    def test_paid_off_then_ignored_month(self):
        data = doc(agi="60000", principal="200.00", apr="0", dependents=2,
                   months=[{"paid": "150.00"}, {"paid": "50.00"}, {"paid": "150.00"}])
        found = lines(data)
        self.assertIn("x.json ignored-months warning: month 3 not checked: the loan was paid off in month 2", found)
        self.assertEqual(f"{row(data, 2).due:.2f}", "50.00")


class Parsing(unittest.TestCase):
    def reason(self, data):
        with self_raises() as ctx:
            parse_borrower(data)
        return str(ctx.exception)

    def test_invalid_missing_agi(self):
        data = json.dumps({"dependents": 0, "filing": "single", "principal": "1.00", "apr": "0",
                           "months": [{"paid": "10.00"}]}).encode()
        self.assertEqual(self.reason(data), 'missing key "agi"')

    def test_invalid_negative_dependents(self):
        self.assertEqual(self.reason(doc(dependents=-1)), "dependents: expected an integer from 0 to 99")

    def test_invalid_bool_dependents(self):
        self.assertEqual(self.reason(doc(dependents=True)), "dependents: expected an integer from 0 to 99")

    def test_invalid_float_money(self):
        self.assertEqual(self.reason(b'{"agi": 30000.5}'),
                         "numbers with a fraction or exponent are not allowed; write money as a string")

    def test_invalid_number_money(self):
        self.assertEqual(self.reason(doc(agi=300)), 'agi: expected a money string like "1234.56"')
        self.assertEqual(self.reason(doc(unpaid_fees="5.000")), 'unpaid_fees: expected a money string like "1234.56"')

    def test_invalid_duplicate_key(self):
        self.assertEqual(self.reason(b'{"agi": "1", "agi": "2"}'), 'duplicate key "agi"')

    def test_invalid_unknown_key(self):
        self.assertEqual(self.reason(doc(spouse_agi="1.00")), 'unknown key "spouse_agi"')

    def test_invalid_not_utf8(self):
        self.assertEqual(self.reason(b'{"agi": "\xff"}'), "not UTF-8")

    def test_invalid_not_json(self):
        self.assertEqual(self.reason(b"agi = 30000"), "not valid JSON")

    def test_invalid_money_format(self):
        for bad in ("1,000.00", "01", "1.234", "-5", " 5", "5.", ".5", "1e3", "", "1000000000"):
            with self.subTest(bad=bad):
                self.assertEqual(self.reason(doc(principal=bad)), 'principal: expected a money string like "1234.56"')

    def test_invalid_rate(self):
        for bad in ("1.5", "0.0700001", "7%", "-0.07", "2"):
            with self.subTest(bad=bad):
                self.assertEqual(self.reason(doc(apr=bad)), 'apr: expected a rate string from "0" to "1" like "0.07"')

    def test_invalid_filing(self):
        data = json.loads(doc())
        data["filing"] = "married"
        self.assertEqual(self.reason(json.dumps(data).encode()), 'filing: expected "single", "joint" or "separate"')

    def test_invalid_months_empty(self):
        self.assertEqual(self.reason(doc(months=[])), "months: expected a list of 1 to 600 rows")
        self.assertEqual(self.reason(doc(months=[{"paid": "1.00"}] * 601)), "months: expected a list of 1 to 600 rows")

    def test_invalid_month_not_object(self):
        self.assertEqual(self.reason(doc(months=["50.00"])), "month 1: expected an object")

    def test_invalid_month_paid_missing(self):
        self.assertEqual(self.reason(doc(months=[{"paid": "50.00"}, {"on_time": True}])),
                         'month 2: missing key "paid"')

    def test_invalid_month_unknown_key(self):
        self.assertEqual(self.reason(doc(months=[{"paid": "50.00", "date": "2026-07-01"}])),
                         'month 1: unknown key "date"')

    def test_invalid_stated_unknown_key(self):
        self.assertEqual(self.reason(doc(months=[{"paid": "50.00", "stated": {"fees": "1.00"}}])),
                         'month 1 stated: unknown key "fees"')

    def test_invalid_stated_money(self):
        self.assertEqual(self.reason(doc(months=[{"paid": "50.00", "stated": {"match_credit": 50}}])),
                         'month 1 stated match_credit: expected a money string like "1234.56"')
        self.assertEqual(self.reason(doc(months=[{"paid": "50.00", "stated": []}])),
                         "month 1 stated: expected an object")

    def test_invalid_on_time_not_bool(self):
        self.assertEqual(self.reason(doc(months=[{"paid": "50.00", "on_time": "yes"}])),
                         "month 1 on_time: expected true or false")
        self.assertEqual(self.reason(doc(months=[{"paid": "50.00", "advance_due_date": 1}])),
                         "month 1 advance_due_date: expected true or false")

    def test_invalid_qualifying_payments_360(self):
        self.assertEqual(self.reason(doc(qualifying_payments=360)),
                         "qualifying_payments: expected an integer from 0 to 359")

    def test_invalid_zero_principal(self):
        self.assertEqual(self.reason(doc(principal="0.00")), "principal: must be more than 0")

    def test_invalid_big_integer(self):
        self.assertEqual(self.reason(b'{"dependents": 123456}'), "integer has more than 4 digits")

    def test_invalid_nan(self):
        self.assertEqual(self.reason(b'{"dependents": NaN}'), "NaN and Infinity are not allowed")

    def test_invalid_top_level_list(self):
        self.assertEqual(self.reason(b"[]"), "top level must be an object")

    def test_invalid_too_large(self):
        self.assertEqual(self.reason(b" " * 1_000_001), "larger than 1000000 bytes")

    def test_fuzz_parser_fails_closed(self):
        rng = random.Random(2026)
        alphabet = '{}[]":,0123456789.-eE agiprnthsfmoyl_\\\xff'
        base = doc()
        for _ in range(3000):
            if rng.random() < 0.5:
                data = bytes(rng.choice(alphabet.encode("latin-1")) for _ in range(rng.randint(0, 40)))
            else:
                cut = bytearray(base)
                for _ in range(rng.randint(1, 3)):
                    cut[rng.randrange(len(cut))] = rng.choice(alphabet.encode("latin-1"))
                data = bytes(cut)
            try:
                parse_borrower(data)
            except InvalidInput:
                pass


class Invariants(unittest.TestCase):
    def test_schedule_invariants_random(self):
        rng = random.Random(455)
        for _ in range(300):
            months = [{"paid": f"{rng.randint(0, 40000) / 100:.2f}", "on_time": rng.random() < 0.9,
                       "advance_due_date": rng.random() < 0.1} for _ in range(rng.randint(1, 24))]
            data = doc(agi=str(rng.randint(0, 150000)), principal=f"{rng.randint(1, 8000000) / 100:.2f}",
                       apr=f"{rng.randint(0, 120) / 1000:.3f}", dependents=rng.randint(0, 6), months=months,
                       unpaid_fees=f"{rng.randint(0, 5000) / 100:.2f}")
            for r in check_bytes(data).schedule.rows:
                applied = r.to_interest + r.to_fees + r.to_principal
                self.assertEqual(applied + r.overpaid, r.month.paid)
                self.assertTrue(Decimal("0") <= r.match <= Decimal("50"))
                self.assertGreaterEqual(r.ending_principal, 0)
                self.assertGreaterEqual(r.waived, 0)
                if not r.eligible:
                    self.assertEqual(r.waived + r.match, 0)


class Cli(unittest.TestCase):
    def run_main(self, argv, files=None):
        files = files or {}

        def reader(path):
            if path not in files:
                raise OSError(path)
            return files[path]

        out, err = io.StringIO(), io.StringIO()
        code = main(argv, out, err, reader)
        return code, out.getvalue(), err.getvalue()

    def test_cli_help(self):
        self.assertEqual(self.run_main(["--help"]), (0, USAGE, ""))
        self.assertEqual(self.run_main(["-h", "x.json"]), (0, USAGE, ""))

    def test_cli_unknown_option(self):
        self.assertEqual(self.run_main(["--json", "x.json"]), (2, "", USAGE + "error: unknown option --json\n"))

    def test_cli_no_file(self):
        self.assertEqual(self.run_main([]), (2, "", USAGE + "error: no FILE given\n"))

    def test_cli_unreadable_file(self):
        self.assertEqual(self.run_main(["gone.json"]), (2, "", "gone.json: error: cannot read file\n"))

    def test_cli_invalid_file(self):
        code, out, err = self.run_main(["bad.json"], {"bad.json": doc(dependents=-1)})
        self.assertEqual((code, out, err), (2, "", "bad.json: invalid: dependents: expected an integer from 0 to 99\n"))

    def test_cli_exit_codes(self):
        clean = doc()
        wrong = doc(months=[{"paid": "50.00", "stated": {"match_credit": "0.00"}}])
        self.assertEqual(self.run_main(["a.json"], {"a.json": clean})[0], 0)
        self.assertEqual(self.run_main(["a.json", "b.json"], {"a.json": clean, "b.json": wrong})[0], 1)
        self.assertEqual(self.run_main(["b.json", "c.json"], {"b.json": wrong, "c.json": b"[]"})[0], 2)

    def test_cli_footer_once(self):
        code, out, err = self.run_main(["a.json", "b.json"], {"a.json": doc(), "b.json": doc()})
        self.assertEqual(out.count(FOOTER), 1)
        self.assertTrue(out.endswith(FOOTER))

    def test_render_schedule_columns(self):
        out = render("x.json", check_bytes(doc()))
        self.assertIn("x.json schedule: month due paid interest to_interest to_fees to_principal waived match"
                      " ending_principal unpaid_interest count\n"
                      "x.json schedule: 1 50.00 50.00 291.67 50.00 0.00 0.00 241.67 50.00 49950.00 0.00 1\n", out)


if __name__ == "__main__":
    unittest.main()
