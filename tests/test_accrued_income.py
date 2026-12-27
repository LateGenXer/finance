#
# Copyright (c) 2024-2025 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import datetime
import io
import json
import os.path
import sys
import types
import typing
import warnings
from decimal import Decimal
from glob import glob

import pytest

import accrued_income
from accrued_income import Calculator, footnote_mark, main, showwarning
from environ import ci
from report import TextReport
from tax.uk import TaxYear

data_dir = os.path.join(os.path.dirname(__file__), 'data')


def collect_filenames() -> list:
    filenames = []
    for filename in glob(os.path.join(data_dir, 'accrued_income', '*.csv')):
        if not os.path.islink(filename) or os.path.exists(filename):
            name, _ = os.path.splitext(os.path.basename(filename))
            filenames.append(pytest.param(filename, id=name))
    return filenames


class JSONEncoder(json.JSONEncoder):
    def default(self, obj: typing.Any) -> typing.Any:
        if isinstance(obj, datetime.date):
            return str(obj)
        if isinstance(obj, Decimal):
            _, _, exponent = obj.as_tuple()
            if isinstance(exponent, str) or exponent < 0:
                return float(obj)
            else:
                assert Decimal(int(obj)) == obj
                return int(obj)
        return super().default(obj)


def encode_json_result(calculator: Calculator, filename: str) -> None:
    obj = []
    for tax_year, entries in sorted(calculator.yearly_acrued_income.items()):
        total = sum(income for _, _, _, _, income in entries)
        obj.append({
            'tax_year': str(tax_year),
            'entries': [
                {
                    'interest_date': interest_date,
                    'transaction_date': date,
                    'gilt': gilt_state.name(),
                    'description': description,
                    'income': income,
                }
                for interest_date, date, gilt_state, description, income in entries
            ],
            'total': total,
        })
    with open(filename, 'wt') as stream:
        json.dump(obj, stream, indent=2, cls=JSONEncoder)
        stream.write('\n')


def parse_json_result(filename: str) -> dict:
    result = {}
    with open(filename, 'rt') as stream:
        for tyr in json.load(stream, parse_float=Decimal):
            tax_year = TaxYear.from_string(tyr['tax_year'])
            for entry in tyr['entries']:
                entry['interest_date'] = datetime.date.fromisoformat(entry['interest_date'])
                entry['transaction_date'] = datetime.date.fromisoformat(entry['transaction_date'])
                entry['income'] = Decimal(str(entry['income']))
            tyr['total'] = Decimal(str(tyr['total']))
            result[tax_year] = tyr
    return result


@pytest.mark.parametrize('filename', collect_filenames())
def test_calculate(filename: str) -> None:
    name, _ = os.path.splitext(filename)
    json_filename = name + '.json'

    if os.path.isfile(json_filename):
        expected_result = parse_json_result(json_filename)
        last_tax_year = max(expected_result.keys())
        tax_year_end = last_tax_year.end_date()
    else:
        tax_year_end = None

    calculator = Calculator(tax_year_end=tax_year_end)
    with warnings.catch_warnings(record=True):
        with open(filename, 'rt') as istream:
            calculator.parse(istream)
        calculator.process()

    report = TextReport(io.StringIO())
    calculator.report(report)

    if tax_year_end is None:
        assert not ci, 'expected result missing'
        encode_json_result(calculator, json_filename)
        return

    assert set(calculator.yearly_acrued_income.keys()) == set(expected_result.keys())

    abs_tol = Decimal('0.02')

    provisional = False
    for tax_year, entries in calculator.yearly_acrued_income.items():
        expected_tyr = expected_result[tax_year]
        expected_entries = expected_tyr['entries']

        assert len(entries) == len(expected_entries)

        for (interest_date, date, gilt_state, description, income), expected_entry in zip(entries, expected_entries):
            assert interest_date == expected_entry['interest_date']
            assert date == expected_entry['transaction_date']
            assert gilt_state.name() == expected_entry['gilt']
            assert description == expected_entry['description'] or description + footnote_mark == expected_entry['description']
            if not expected_entry['description'].endswith(footnote_mark):
                provisional = True
                assert income == pytest.approx(expected_entry['income'], abs=abs_tol)

        total = sum(income for _, _, _, _, income in entries)
        if not provisional:
            assert total == pytest.approx(expected_tyr['total'], abs=abs_tol)


@pytest.mark.parametrize('args', [[], ['--tax-year', '2023/24'], ['--tax-year', '2024/25']], ids=repr)
def test_main(monkeypatch, capsys, args:list[str]) -> None:
    filename = os.path.join(data_dir, 'accrued_income', 'example.csv')
    monkeypatch.setattr(sys, 'argv', ['accrued_income.py', *args, filename])
    main()
    output = capsys.readouterr().out
    assert output


def test_default_tax_year_end() -> None:
    calculator = Calculator()
    today = datetime.datetime.now(datetime.UTC).date()
    assert calculator.tax_year_end.month == 4
    assert calculator.tax_year_end.day == 5
    assert 0 < (calculator.tax_year_end - today).days <= 366 + 31


# The default moves on to the next tax year a month before the current one ends
@pytest.mark.parametrize('today,expected', [
    (datetime.date(2026,  1,  1), datetime.date(2026, 4, 5)),
    (datetime.date(2026,  3,  5), datetime.date(2026, 4, 5)),
    (datetime.date(2026,  3,  6), datetime.date(2027, 4, 5)),
    (datetime.date(2026, 12, 31), datetime.date(2027, 4, 5)),
])
def test_default_tax_year_end_cutover(monkeypatch, today:datetime.date, expected:datetime.date) -> None:
    class FakeDatetime(datetime.datetime):
        @classmethod
        def now(cls, tz:datetime.tzinfo|None=None) -> typing.Self:
            return cls(today.year, today.month, today.day, 12, tzinfo=tz)

    # Only fake the clock of the module under test
    fake = types.SimpleNamespace(date=datetime.date, datetime=FakeDatetime, UTC=datetime.UTC)
    monkeypatch.setattr(accrued_income, 'datetime', fake)

    assert Calculator().tax_year_end == expected


def test_showwarning(capsys) -> None:
    stream = io.StringIO()
    showwarning('Something odd', UserWarning, __file__, 1, file=stream)
    assert stream.getvalue() == 'warning: UserWarning: Something odd\n'

    showwarning('Something odd', UserWarning, __file__, 1)
    assert capsys.readouterr().err == 'warning: UserWarning: Something odd\n'
