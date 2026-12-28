#
# Copyright (c) 2023-2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import io
import os.path

import pytest

from cgtcalc import Calculator
from report import TextReport
from tax.uk import TaxYear

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    pytest.skip("No Streamlit; skipping.", allow_module_level=True)


data_dir = os.path.join(os.path.dirname(__file__), 'data')

default_timeout = 10


@pytest.fixture(scope="function")
def at():
    at = AppTest.from_file("../Home.py", default_timeout=default_timeout)
    at.switch_page('pages/3_CGT_Calculator.py')
    at.run()
    assert not at.exception
    return at


def test_run(at):
    # Ensure no state corruption
    at.run()
    assert not at.exception
    print(at.main)


def check_text_report(at, filename, rounding, tax_year=None):
    text = None
    for md in at.markdown:
        assert isinstance(md.value, str)
        # Trailing '\n' is striped
        if md.value.startswith('```\n') and md.value.endswith('```'):
            text = md.value[4: -3]
    assert text

    calculator = Calculator(rounding=rounding)
    with open(filename, 'rt') as stream:
        calculator.parse(stream)
    result = calculator.calculate()

    if tax_year is not None:
        result.filter_tax_year(tax_year)

    expected_text = io.StringIO()
    report = TextReport(expected_text)
    result.write(report)

    assert text == expected_text.getvalue()


def test_calculation(at):
    filename = os.path.join(data_dir, 'cgtcalc', 'quilter-qrg1-example.tsv')

    # Input transactions
    transactions = at.text_area(key='transactions')
    with open(filename, 'rt') as stream:
        transactions.set_value(stream.read())
    at.run()
    assert not at.exception

    # Switch to text format
    format_ = at.selectbox(key='format')
    format_.select('Text')
    at.run()
    assert not at.exception
    check_text_report(at, filename, True)

    rounding = at.checkbox(key="rounding")
    assert rounding
    rounding.set_value(not rounding.value)
    at.run()
    assert not at.exception
    check_text_report(at, filename, False)

    # Select a single tax_year
    tax_year = at.selectbox(key='tax_year')
    tax_year.select('2021/2022')
    at.run()
    assert not at.exception
    check_text_report(at, filename, False, TaxYear(2021, 2022))


def test_warning(at):
    assert not at.warning

    filename = os.path.join(data_dir, 'cgtcalc', 'warning-capreturn-holding.tsv')
    with open(filename, 'rt') as stream:
        at.text_area(key='transactions').set_value(stream.read())
    at.run()
    assert not at.exception
    assert [warning.value for warning in at.warning] == [
        'line 5: CAPRETURN 01/09/2023 FOO: expected Group 2 holding of 10 FOO but 9 was specified',
    ]


def test_error(at):
    # The error must not hide the warning
    transactions = at.text_area(key='transactions')
    transactions.set_value('BUY 01/01/2023 FOO 10 100 0\nDIVIDEND 01/02/2023 FOO 9 5\nSELL 01/03/2023 FOO 11 100 0\n')
    at.selectbox(key='format').select('Text')
    at.run()
    assert not at.exception
    assert len(at.warning) == 1
    assert len(at.error) == 1
    code, = at.code
    assert code.value.startswith('line 3: SELL 01/03/2023 FOO: 11 shares sold but only 10 are available')
    assert code.value.endswith('\n    SELL 01/03/2023 FOO 11 100 0')
    assert not any(md.value.startswith('```') for md in at.markdown)

    # Correcting the input brings the report back
    filename = os.path.join(data_dir, 'cgtcalc', 'quilter-qrg1-example.tsv')
    with open(filename, 'rt') as stream:
        at.text_area(key='transactions').set_value(stream.read())
    at.run()
    assert not at.exception
    assert not at.error
    check_text_report(at, filename, True)


def test_pdf(at):
    format_ = at.selectbox(key='format')
    format_.select('PDF')
    at.run()
    assert not at.exception
