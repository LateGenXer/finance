#
# Copyright (c) 2024-2025 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import copy
import dataclasses
import datetime
import io
import json
import operator
import os.path
import random
import re
import shutil
import subprocess
import sys
import typing
import warnings
from decimal import Decimal
from glob import glob
from pprint import pp

import pytest

from cgtcalc import Calculator, DisposalResult, InputError, Result, main
from environ import ci
from report import HtmlReport, TextReport
from tax.uk import TaxYear

data_dir = os.path.join(os.path.dirname(__file__), 'data')


def collect_filenames(no_raises:bool=False) -> list:
    filenames = []
    for filename in glob(os.path.join(data_dir, 'cgtcalc', '*.tsv')):
        if not os.path.islink(filename) or os.path.exists(filename):
            if no_raises:
                _, expected_error, _  = read_test_annotations(filename)
                if expected_error is not None:
                    continue
            name, _ = os.path.splitext(os.path.basename(filename))
            filenames.append(pytest.param(filename, id=name))
    return filenames


class JSONEncoder(json.JSONEncoder):
    def default(self, obj:typing.Any) -> typing.Any:
        if isinstance(obj, datetime.date):
            return str(obj)
        if isinstance(obj, Decimal):
            _, _, exponent = obj.as_tuple()
            if isinstance(exponent, str) or exponent < 0:
                return float(obj)
            else:
                assert Decimal(int(obj)) == obj
                return int(obj)
        if isinstance(obj, DisposalResult):
            return {
                'date': obj.date,
                'security': obj.security,
                'shares': obj.shares,
                'proceeds': obj.proceeds,
                'gain': obj.proceeds - obj.costs
            }
        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            return {field.name: getattr(obj, field.name) for field in dataclasses.fields(obj)}
        return super().default(obj)


def encode_json_result(result:Result, filename:str) -> None:
    obj = list(result.tax_years.values())
    with open(filename, 'wt') as stream:
        json.dump(obj, stream, indent=2, cls=JSONEncoder)
        stream.write('\n')


def object_hook(obj:dict) -> dict:
    try:
        date = obj['date']
    except KeyError:
        pass
    else:
        obj['date'] = datetime.date.fromisoformat(date)
    return obj


def parse_json_result(filename:str) -> dict:
    result = {}
    with open(filename, 'rt') as stream:
        for tyr in json.load(stream, parse_float=Decimal, object_hook=object_hook):
            tax_year = TaxYear.from_string(tyr['tax_year'])
            result[tax_year] = tyr
    return result


tax_year_section_re = re.compile(r'^TAX_YEAR (\d\d)-(\d\d)$')
disposal_re = re.compile(r'^\d+\. SELL: (?P<shares>[0-9]+)\S* (shares of\s+\S+ )?(?P<security>\S+) on (?P<date>\S+) at £(?P<price>\S+) gives (?P<sign>\w+) of £(?P<gain>\S+)$')
tax_return_1_re = re.compile(r'^(?P<year1>\d\d)-(?P<year2>\d\d): Disposal Proceeds = £(?P<proceeds>\S+) , Allowable Costs = £(?P<costs>\S+) , Disposals = (\d+)$')
tax_return_2_re = re.compile(r'^(?P<year1>\d\d)-(?P<year2>\d\d): Year Gains = £(?P<gains>\S+) ,? Year Losses = £(?P<losses>\S+)$')


def parse_cgtcalculator_result(filename:str) -> dict[TaxYear,dict]:
    result:dict[TaxYear,dict] = {}

    tax_year = None
    with open(filename, 'rt') as stream:
        for line in stream:
            line = line.rstrip('\n')

            mo = tax_year_section_re.match(line)
            if mo is not None:
                tax_year1 = int('20' + mo.group(1))
                tax_year2 = int('20' + mo.group(2))
                assert tax_year1 + 1 == tax_year2
                tax_year = TaxYear(tax_year1, tax_year2)

            mo = disposal_re.match(line)
            if mo is not None:
                date = datetime.datetime.strptime(mo.group('date'), '%d/%m/%Y').date()
                security = mo.group('security')
                shares = Decimal(mo.group('shares'))
                price = Decimal(mo.group('price'))
                proceeds = shares*price
                gain = Decimal(mo.group('gain').replace(',', ''))
                assert mo.group('sign') in ('GAIN', 'LOSS')
                if mo.group('sign') == 'LOSS':
                    gain = -gain

                disposal = {
                    'date': date,
                    'security': security,
                    'shares': shares,
                    'proceeds': proceeds,
                    'gain': gain
                }

                assert tax_year is not None

                try:
                    tyr = result[tax_year]
                except KeyError:
                    tyr = {
                        'tax_year': f'{tax_year1}/{tax_year2}',
                        'disposals': [],
                        'proceeds': None,
                        'costs': None,
                        'gains': Decimal(0),
                        'losses': Decimal(0),
                    }
                    result[tax_year] = tyr
                tyr['disposals'].append(disposal)

            mo = tax_return_1_re.match(line)
            if mo is not None:
                tax_year1 = int('20' + mo.group('year1'))
                tax_year2 = int('20' + mo.group('year2'))
                tax_year = TaxYear(tax_year1, tax_year2)
                tyr = result[tax_year]
                tyr["proceeds"] = Decimal(mo.group('proceeds').replace(',', ''))
                tyr["costs"] = Decimal(mo.group('costs').replace(',', ''))
            mo = tax_return_2_re.match(line)
            if mo is not None:
                tax_year1 = int('20' + mo.group('year1'))
                tax_year2 = int('20' + mo.group('year2'))
                tax_year = TaxYear(tax_year1, tax_year2)
                tyr = result[tax_year]
                tyr["gains"] = Decimal(mo.group('gains').replace(',', ''))
                tyr["losses"] = Decimal(mo.group('losses').replace(',', ''))

    for tyr in result.values():
        disposals = tyr['disposals']

        disposals.sort(key=operator.itemgetter('date', 'security'))

        # Sometimes cgtcalculator splits disposals, especially when all shares are liquidated
        i = 0
        while i + 1 < len(disposals):
            disposal0 = disposals[i + 0]
            disposal1 = disposals[i + 1]
            if disposal0['date'] == disposal1['date'] and disposal0['security'] == disposal1['security']:
                disposal0['shares'] += disposal1['shares']
                disposal0['proceeds'] += disposal1['proceeds']
                disposal0['gain'] += disposal1['gain']
                disposals.pop(i + 1)
            else:
                i += 1
        assert disposals

        # XXX: Even when disposals are not split, CGTCalculator internally
        # accumulates the gains and losses on a matching basis
        tyr["gains"] = Decimal(0)
        tyr["losses"] = Decimal(0)
        for disposal in disposals:
            assert isinstance(disposal['gain'], Decimal)
            gain = disposal['gain']
            if gain >= Decimal(0):
                tyr["gains"] += gain
            else:
                tyr["losses"] -= gain

    return result


def read_test_annotations(filename:str) -> tuple[set[str], str|None, bool]:
    expected_error:str|None = None
    expected_warnings = set()
    rounding = True

    warning_prefix = '# WARNING: '
    error_prefix = '# ERROR: '
    with open(filename, 'rt') as stream:
        for line in stream:
            line = line.rstrip('\n')
            if line.startswith(warning_prefix):
                warning = line[len(warning_prefix):]
                expected_warnings.add(warning)
            if line.startswith(error_prefix):
                expected_error = line[len(error_prefix):]
            if line == '# NO_ROUNDING':
                rounding = False

    return expected_warnings, expected_error, rounding


@pytest.mark.parametrize("filename", collect_filenames())
def test_calculate(filename:str) -> None:
    expected_warnings, expected_error, rounding = read_test_annotations(filename)

    calculator = Calculator(rounding=rounding)
    with open(filename, 'rt') as istream:
        if expected_error is not None:
            with pytest.raises(InputError) as excinfo:
                calculator.parse(istream)
                calculator.calculate()
            # The first line has the message, and the second the text of the input line
            assert [message.split('\n')[0] for message in excinfo.value.messages] == [expected_error]
            return
        with warnings.catch_warnings(record=True) as caught_warnings:
            warnings.simplefilter("always")
            calculator.parse(istream)
            result = calculator.calculate()

    result.write(TextReport(io.StringIO()))


    name, _ = os.path.splitext(filename)
    if os.path.isfile(name + '.json'):
        expected_result = parse_json_result(name + '.json')
    elif os.path.isfile(name + '.txt'):
        expected_result = parse_cgtcalculator_result(name + '.txt')
    else:
        assert not ci, 'expected result missing'
        encode_json_result(result, name + '.json')
        return

    assert {str(w.message) for w in caught_warnings} == expected_warnings

    assert sorted(result.tax_years) == list(result.tax_years)

    assert result.tax_years.keys() == expected_result.keys()

    abs_tol = Decimal('2.0') if rounding else Decimal('0.02')

    for tax_year in expected_result:
        tyr = result.tax_years[tax_year]
        expected_tyr = expected_result[tax_year]
        disposals = tyr.disposals
        expected_disposals = expected_tyr["disposals"]

        for disposal, expected_disposal in zip(disposals, expected_disposals, strict=True):
            try:
                assert disposal.date == expected_disposal['date']
                assert disposal.security == expected_disposal['security']
                assert disposal.shares == expected_disposal['shares']
                assert disposal.proceeds == pytest.approx(expected_disposal['proceeds'], abs=abs_tol)

                gain = disposal.proceeds - disposal.costs
                assert gain == pytest.approx(expected_disposal['gain'], abs=abs_tol)
            except Exception:
                pp(dataclasses.asdict(disposal))
                pp(expected_disposal)
                raise

        assert tyr.proceeds == pytest.approx(expected_tyr['proceeds'], abs=abs_tol)
        assert tyr.costs == pytest.approx(expected_tyr['costs'], abs=abs_tol)
        assert tyr.gains == pytest.approx(expected_tyr['gains'], abs=abs_tol)
        assert tyr.losses == pytest.approx(expected_tyr['losses'], abs=abs_tol)


@pytest.mark.parametrize("filename", collect_filenames(no_raises=True))
def test_filter_tax_year(filename:str) -> None:
    _, _, rounding = read_test_annotations(filename)

    calculator = Calculator(rounding=rounding)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with open(filename, 'rt') as stream:
            calculator.parse(stream)
        result = calculator.calculate()

    for tax_year in result.tax_years:
        filtered_result = copy.copy(result)
        filtered_result.filter_tax_year(tax_year)

        assert tax_year in filtered_result.tax_years
        assert filtered_result.tax_years[tax_year] == result.tax_years[tax_year]

        for table in filtered_result.section104_tables.values():
            assert table
            pool_cost = Decimal(0)
            pool_shares = Decimal(0)
            for update in table:
                assert isinstance(pool_cost, Decimal)
                if not update.delta_cost.is_nan():
                    assert pool_cost + update.delta_cost == pytest.approx(update.pool_cost, abs=Decimal(1))
                if not update.identified.is_nan():
                    if update.delta_cost >= Decimal(0):
                        assert pool_shares + update.identified == pytest.approx(update.pool_shares, abs=Decimal(1))
                    else:
                        assert pool_shares - update.identified == pytest.approx(update.pool_shares, abs=Decimal(1))
                pool_cost = update.pool_cost
                pool_shares = update.pool_shares

    filtered_result = copy.copy(result)
    filtered_result.filter_tax_year(TaxYear(9998, 9999))
    assert not filtered_result.tax_years


@pytest.mark.parametrize("filename", collect_filenames(no_raises=True))
def test_report_html(filename:str) -> None:
    _, _, rounding = read_test_annotations(filename)

    calculator = Calculator(rounding=rounding)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with open(filename, 'rt') as stream:
            calculator.parse(stream)
        result = calculator.calculate()

    html = io.StringIO()
    result.write(HtmlReport(html))

    # Validate HTML with Tidy if present
    try:
        subprocess.check_call(['tidy', '-v'])
    except (FileNotFoundError, subprocess.CalledProcessError):
        if ci:
            raise
        else:
            pytest.skip('no tidy')
    else:
        p = subprocess.Popen(['tidy', '-q', '-e'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        assert p.stdin is not None
        p.stdin.write(html.getvalue().encode('utf-8'))
        p.stdin.close()
        p.wait()
        assert p.stderr is not None
        errors = io.TextIOWrapper(p.stderr).readlines()
        assert not errors
        assert p.returncode == 0


def test_main(monkeypatch, capsys, tmp_path) -> None:
    def run(*args:str) -> str:
        monkeypatch.setattr(sys, 'argv', ['cgtcalc.py', *args])
        main()
        return capsys.readouterr().out

    filename = os.path.join(data_dir, 'cgtcalc', 'cgtcalculator-example1.tsv')

    assert '2015/2016' in run('--tax-year', '2015/2016', filename)

    with pytest.raises(SystemExit) as excinfo:
        run('--tax-year', '2015/2017', filename)
    assert excinfo.value.code == 2
    assert 'invalid tax year' in capsys.readouterr().err

    assert '<html' in run('--format', 'html', filename)

    # PDFs are written next to the input
    pdf_input = tmp_path / 'warning-capreturn-holding.tsv'
    shutil.copy(os.path.join(data_dir, 'cgtcalc', pdf_input.name), pdf_input)
    with pytest.warns(UserWarning):
        run('--format', 'pdf', str(pdf_input))
    assert pdf_input.with_suffix('.pdf').read_bytes().startswith(b'%PDF-')


def test_main_errors(monkeypatch, capsys, tmp_path) -> None:
    good = tmp_path / 'good.tsv'
    good.write_text('BUY 01/01/2023 FOO 10 100 0\n')
    bad1 = tmp_path / 'bad1.tsv'
    bad1.write_text('BUY 2023-01-01 FOO 10 100 0\n')
    bad2 = tmp_path / 'bad2.tsv'
    bad2.write_text('\nSELL 01/03/2023 FOO ten 100 0\n')

    monkeypatch.setattr(sys, 'argv', ['cgtcalc.py', str(bad1), str(good), str(bad2)])
    with pytest.raises(SystemExit) as excinfo:
        main()
    # Python prints a string to stderr, and exits with status 1
    assert excinfo.value.code == (
        f"{bad1}: line 1: invalid date '2023-01-01', expected DD/MM/YYYY\n"
        "    BUY 2023-01-01 FOO 10 100 0\n"
        f"{bad2}: line 2: invalid shares 'ten', expected a number without thousands separators or currency symbols\n"
        "    SELL 01/03/2023 FOO ten 100 0"
    )
    assert not capsys.readouterr().out


not_a_number = 'expected a number without thousands separators or currency symbols'


@pytest.mark.parametrize('line,message', [
    ('BUY', 'wrong number of fields (1), expected: BUY date security shares price expenses [tax]'),
    ('b 01/01/2023 FOO 10 100', 'wrong number of fields (5), expected: BUY date security shares price expenses [tax]'),
    ('SELL 01/01/2023 FOO 10 100 0 0 0', 'wrong number of fields (8), expected: SELL date security shares price expenses [tax]'),
    ('DIVIDEND 01/01/2023 FOO 10', 'wrong number of fields (4), expected: DIVIDEND date security holding total-income'),
    ('SPLIT 01/01/2023 FOO 2 1', 'wrong number of fields (5), expected: SPLIT date security factor'),
    ('BUY 01/13/2023 FOO 10 100 0', "invalid date '01/13/2023', expected DD/MM/YYYY"),
    ('BUY 01/01/23 FOO 10 100 0', "invalid date '01/01/23', expected DD/MM/YYYY"),
    ('BUY 01/01/2023 FOO 1,000 100 0', f"invalid shares '1,000', {not_a_number}"),
    ('BUY 01/01/2023 FOO 10 £100 0', f"invalid price '£100', {not_a_number}"),
    ('BUY 01/01/2023 FOO 10 100 nan', f"invalid expenses 'nan', {not_a_number}"),
    ('BUY 01/01/2023 FOO 10 100 0 x', f"invalid tax 'x', {not_a_number}"),
    ('CAPRETURN 01/01/2023 FOO 10 inf', f"invalid total-equalisation 'inf', {not_a_number}"),
    ('SELL 01/01/2023 FOO -10 100 0', "invalid shares '-10', must be greater than zero"),
    ('UNSPLIT 01/01/2023 FOO 0', "invalid factor '0', must be greater than zero"),
    ('BUY 01/01/2023 FOO 10 -100 0', "invalid price '-100', must not be negative"),
    ('DIVIDEND 01/01/2023 FOO -10 100', "invalid holding '-10', must not be negative"),
    ('SELL 01/01/2023 FOO 10 100 0 5', 'tax is not supported on SELL; add it to the expenses instead'),
])
def test_parse_error(line:str, message:str) -> None:
    with pytest.raises(InputError) as excinfo:
        Calculator().parse(io.StringIO(line + '\n'))
    assert excinfo.value.messages == [f'line 1: {message}\n    {line}']


def test_parse_multiple_errors() -> None:
    stream = io.StringIO('# comment\n\nFOO\nBUY 01/01/2023 FOO 10 100 0\n\nSELL 1/3 FOO 10 100 0\n')
    with pytest.raises(InputError) as excinfo:
        Calculator().parse(stream)
    assert [message.split(':')[0] for message in excinfo.value.messages] == ['line 3', 'line 6']


@pytest.mark.parametrize('text,message', [
    # Same day sales are merged
    (
        'BUY 01/01/2023 FOO 10 100 0\nSELL 01/03/2023 FOO 6 100 0\nSELL 01/03/2023 FOO 5 100 0\n',
        (
            'line 2, line 3: SELL 01/03/2023 FOO: 11 shares sold but only 10 are available; check for missing or misdated BUY, SPLIT or UNSPLIT lines\n'
            '    SELL 01/03/2023 FOO 6 100 0\n'
            '    SELL 01/03/2023 FOO 5 100 0'
        ),
    ),
    (
        'CAPRETURN 01/01/2023 FOO 10 5\n',
        (
            'line 1: CAPRETURN 01/01/2023 FOO: no shares held on ex-dividend date\n'
            '    CAPRETURN 01/01/2023 FOO 10 5'
        ),
    ),
    (
        'BUY 01/01/2023 FOO 10 1 0\nCAPRETURN 01/02/2023 FOO 10 11\n',
        (
            'line 2: CAPRETURN 01/02/2023 FOO: equalisation of £11 exceeds the £10 cost of the Section 104 holding\n'
            '    CAPRETURN 01/02/2023 FOO 10 11'
        ),
    ),
])
def test_calculate_error(text:str, message:str) -> None:
    calculator = Calculator()
    calculator.parse(io.StringIO(text))
    with pytest.raises(InputError) as excinfo:
        calculator.calculate()
    assert excinfo.value.messages == [message]


# cgtcalculator's R restructuring with factor >= 1 is equivalent to SPLIT
@pytest.mark.parametrize('restructuring,equivalent', [
    ('R 01/02/2019 FOO 2', 'SPLIT 01/02/2019 FOO 2'),
    ('R 01/02/2019 FOO 0.5', 'UNSPLIT 01/02/2019 FOO 2'),
])
def test_restructuring(restructuring:str, equivalent:str) -> None:
    def calculate(line:str) -> str:
        istream = io.StringIO(f'SELL 01/04/2019 FOO 10 6 0\n{line}\nBUY 01/01/2019 FOO 20 10 0\n')
        calculator = Calculator()
        calculator.parse(istream)
        result = calculator.calculate()
        stream = io.StringIO()
        result.write(TextReport(stream))
        return stream.getvalue()

    assert calculate(restructuring) == calculate(equivalent)


# Once everything is sold, total gains must equal proceeds minus costs,
# regardless of how shares were matched
@pytest.mark.parametrize('seed', range(10))
def test_conservation(seed:int) -> None:
    rng = random.Random(seed)

    start_date = datetime.date(2020, 4, 6)
    lines = []
    expected_gain = Decimal(0)
    for _ in range(100):
        # Never sell before buying
        buy_day, sell_day = sorted(rng.choices(range(3*365), k=2))
        shares = rng.randint(1, 1000)
        for kind, day in (('BUY', buy_day), ('SELL', sell_day)):
            date = start_date + datetime.timedelta(days=day)
            price = Decimal(rng.randint(500, 1500)).scaleb(-2)
            charges = Decimal(rng.randint(0, 2000)).scaleb(-2)
            lines.append(f'{kind} {date:%d/%m/%Y} FOO {shares} {price} {charges}\n')
            expected_gain += (shares if kind == 'SELL' else -shares) * price - charges
    rng.shuffle(lines)

    calculator = Calculator(rounding=False)
    calculator.parse(io.StringIO(''.join(lines)))
    result = calculator.calculate()

    gain = sum((tyr.gains - tyr.losses for tyr in result.tax_years.values()), Decimal(0))

    # Costs are rounded up to the penny whenever an acquisition is apportioned,
    # which happens at most twice per row: to the disposal and to the pool
    rows = sum(len(disposal.table) for tyr in result.tax_years.values() for disposal in tyr.disposals)
    assert Decimal(0) <= expected_gain - gain <= rows * Decimal('0.02')

    assert result.section104_tables['FOO'][-1].pool_shares == 0
    assert result.section104_tables['FOO'][-1].pool_cost == 0
