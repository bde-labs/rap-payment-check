import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, Tuple


class InvalidInput(ValueError):
    pass


@dataclass(frozen=True)
class Month:
    paid: Decimal
    on_time: bool
    advance_due_date: bool
    stated: Dict[str, Decimal]


@dataclass(frozen=True)
class Borrower:
    agi: Decimal
    dependents: int
    filing: str
    principal: Decimal
    apr: Decimal
    unpaid_fees: Decimal
    qualifying_payments: int
    months: Tuple[Month, ...]


STATED = ('payment_due', 'interest_accrued', 'interest_waived', 'match_credit', 'ending_principal')


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidInput('duplicate key ' + json.dumps(key))
        result[key] = value
    return result


def _integer(value):
    if len(value.lstrip('-')) > 4:
        raise InvalidInput('integer has more than 4 digits')
    return int(value)


def _float(value):
    raise InvalidInput('numbers with a fraction or exponent are not allowed; write money as a string')


def _constant(value):
    raise InvalidInput('NaN and Infinity are not allowed')


def _money(value, name):
    if not isinstance(value, str) or not re.fullmatch(r'(0|[1-9][0-9]{0,8})(\.[0-9]{1,2})?', value):
        raise InvalidInput(name + ': expected a money string like "1234.56"')
    return Decimal(value)


def _keys(obj, allowed, prefix):
    for key in obj:
        if key not in allowed:
            raise InvalidInput(prefix + 'unknown key ' + json.dumps(key))


def parse_borrower(data: bytes) -> Borrower:
    if len(data) > 1000000:
        raise InvalidInput('larger than 1000000 bytes')
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise InvalidInput('not UTF-8')
    try:
        obj = json.loads(text, object_pairs_hook=_object, parse_int=_integer, parse_float=_float, parse_constant=_constant)
    except (json.JSONDecodeError, RecursionError):
        raise InvalidInput('not valid JSON')
    if not isinstance(obj, dict):
        raise InvalidInput('top level must be an object')
    _keys(obj, ('agi', 'dependents', 'filing', 'principal', 'apr', 'unpaid_fees', 'qualifying_payments', 'months'), '')
    for key in ('agi', 'dependents', 'filing', 'principal', 'apr', 'months'):
        if key not in obj:
            raise InvalidInput('missing key ' + json.dumps(key))
    agi = _money(obj['agi'], 'agi')
    dependents = obj['dependents']
    if type(dependents) is not int or not 0 <= dependents <= 99:
        raise InvalidInput('dependents: expected an integer from 0 to 99')
    filing = obj['filing']
    if filing not in ('single', 'joint', 'separate'):
        raise InvalidInput('filing: expected "single", "joint" or "separate"')
    principal = _money(obj['principal'], 'principal')
    if principal == 0:
        raise InvalidInput('principal: must be more than 0')
    rate = obj['apr']
    if not isinstance(rate, str) or not re.fullmatch(r'[01](\.[0-9]{1,6})?', rate) or Decimal(rate) > 1:
        raise InvalidInput('apr: expected a rate string from "0" to "1" like "0.07"')
    fees = _money(obj.get('unpaid_fees', '0'), 'unpaid_fees')
    count = obj.get('qualifying_payments', 0)
    if type(count) is not int or not 0 <= count <= 359:
        raise InvalidInput('qualifying_payments: expected an integer from 0 to 359')
    months = obj['months']
    if not isinstance(months, list) or not 1 <= len(months) <= 600:
        raise InvalidInput('months: expected a list of 1 to 600 rows')
    rows = []
    for n, row in enumerate(months, 1):
        name = 'month {}'.format(n)
        if not isinstance(row, dict):
            raise InvalidInput(name + ': expected an object')
        _keys(row, ('paid', 'on_time', 'advance_due_date', 'stated'), name + ': ')
        if 'paid' not in row:
            raise InvalidInput(name + ': missing key "paid"')
        paid = _money(row['paid'], name + ' paid')
        on_time = row.get('on_time', True)
        advance = row.get('advance_due_date', False)
        for key, value in (('on_time', on_time), ('advance_due_date', advance)):
            if type(value) is not bool:
                raise InvalidInput(name + ' ' + key + ': expected true or false')
        stated = row.get('stated', {})
        if not isinstance(stated, dict):
            raise InvalidInput(name + ' stated: expected an object')
        _keys(stated, STATED, name + ' stated: ')
        stated = {key: _money(stated[key], name + ' stated ' + key) for key in STATED if key in stated}
        rows.append(Month(paid, on_time, advance, stated))
    return Borrower(agi, dependents, filing, principal, Decimal(rate), fees, count, tuple(rows))
