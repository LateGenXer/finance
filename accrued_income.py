#!/usr/bin/env python3
#
# Copyright (c) 2024-2025 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import argparse
import csv
import dataclasses
import datetime
import logging
import operator
import os.path
import sys
import typing
import warnings
from collections.abc import Iterable
from decimal import Decimal
from enum import IntEnum

import ukcalendar
from data.lse import is_isin, is_tidm
from data.rpi import RPI
from gilts import gilts
from report import Report, TextReport
from tax.uk import TaxYear

data_dir = os.path.join(os.path.dirname(__file__), 'data')
tidm_to_isin = {}
with open(os.path.join(data_dir, 'tidm.csv'), 'rt') as stream:
    for isin, tidm in csv.reader(stream):
        tidm_to_isin[tidm] = isin


@dataclasses.dataclass
class GiltState:
    gilt: gilts.Gilt
    security: str
    first_acquisition_date: datetime.date = datetime.date.max
    holding: Decimal = Decimal(0)

    def name(self) -> str:
        return f'{self.gilt.short_name()} ({self.security})'


Kind = IntEnum('Kind', ['TRADE', 'ACCRUED_INTEREST', 'INTEREST', 'REDEMPTION'])


class Event(typing.NamedTuple):
    date: datetime.date
    isin: str
    kind: Kind

    # TRADE
    units: Decimal = Decimal('NaN')
    accrued_interest: Decimal = Decimal('NaN')

    # INTEREST
    interest: Decimal = Decimal('NaN')


footnote_mark = '†'


class Calculator:

    def __init__(self, tax_year_end:datetime.date|None=None, rpi_series:RPI|None=None) -> None:
        if rpi_series is None:
            rpi_series = RPI()
        self.rpi_series = rpi_series
        self.issued = gilts.Issued(csv_filename=os.path.join(data_dir, 'dmo_issued.csv'), rpi_series=rpi_series)

        self.gilt_states: dict[str, GiltState] = {}
        self.events: list[Event] = []

        if tax_year_end is None:
            # Advance to next year a month before
            today = datetime.datetime.now(datetime.UTC).date()
            if today < datetime.date(today.year, 3, 6):
                tax_year_end = datetime.date(today.year    , 4, 5)
            else:
                tax_year_end = datetime.date(today.year + 1, 4, 5)
        assert tax_year_end.month == 4
        assert tax_year_end.day == 5
        self.tax_year_end = tax_year_end

        self.provisional = False

    def parse(self, stream:Iterable[str]) -> None:
        for entry in csv.DictReader(stream):
            settlement_date = datetime.datetime.fromisoformat(entry['SettlementDate']).date()
            if not ukcalendar.is_business_day(settlement_date):
                warnings.warn(f"{settlement_date} is not a business day")

            security = entry['Security'].strip()

            if is_isin(security):
                isin = security
            else:
                assert is_tidm(security)
                isin = tidm_to_isin[security]

            units = Decimal(entry['Units'])

            try:
                gilt_state = self.gilt_states[isin]
            except KeyError:
                gilt = self.issued.isin[isin]
                gilt_state = GiltState(gilt, security)
                self.gilt_states[isin] = gilt_state
            else:
                gilt = gilt_state.gilt

            if units > Decimal(0):
                gilt_state.first_acquisition_date = min(gilt_state.first_acquisition_date, settlement_date)

            assert not isinstance(gilt, gilts.IndexLinkedGilt) or gilt.is_fixed(settlement_date)

            expected_accrued_interest = round(abs(units) * Decimal(gilt.accrued_interest(settlement_date)) * Decimal('.01'), 2)

            _, next_coupon_date = gilt.prev_next_coupon_date(settlement_date)
            xd_date = gilt.ex_dividend_date(next_coupon_date)
            div = 'cum div' if settlement_date <= xd_date else 'ex div'

            accrued_interest_str = entry['AccruedInterest']
            if accrued_interest_str:
                accrued_interest = round(Decimal(accrued_interest_str), 2)
                if abs(accrued_interest - expected_accrued_interest) > Decimal('.01'):
                    warnings.warn(f'{settlement_date}, {units} x {gilt.short_name()}, {div}: expected accrued interest of {expected_accrued_interest}, got {accrued_interest}\n')
            else:
                accrued_interest = round(expected_accrued_interest, 2)
                warnings.warn(f'{settlement_date}, {units} x {gilt.short_name()}, {div}: using calculated accrued_interest of {accrued_interest}\n')

            # Shift holding adjustments by 7 business days to account for ex-dividend period
            cum_div_date = settlement_date
            for i in range(7):
                cum_div_date = ukcalendar.next_business_day(cum_div_date)

            self.events.append(Event(cum_div_date, isin, Kind.TRADE, units=units))
            self.events.append(Event(settlement_date, isin, Kind.ACCRUED_INTEREST, units=units, accrued_interest=accrued_interest))

    def process(self) -> None:
        self.process_gilts()
        self.process_events()

    def process_gilts(self) -> None:
        for isin, gilt_state in self.gilt_states.items():
            settlement_date = gilt_state.first_acquisition_date
            gilt = gilt_state.gilt
            cash_flows = list(gilt.cash_flows(settlement_date))
            for date, cash in cash_flows[:-1]:
                interest = Decimal(cash) * Decimal('.01')
                self.events.append(Event(date, isin, Kind.INTEREST, interest=interest))

            self.events.append(Event(gilt.maturity, gilt.isin, Kind.REDEMPTION))

        self.events.sort(key=operator.attrgetter('date', 'isin', 'kind'))

    def process_events(self) -> None:
        accrued_incomes = []
        for ev in self.events:
            if ev.date > self.tax_year_end:
                continue

            gilt_state = self.gilt_states[ev.isin]
            gilt = gilt_state.gilt
            if ev.kind == Kind.TRADE:
                gilt_state.holding += ev.units
                assert gilt_state.holding >= Decimal(0)
            elif ev.kind == Kind.ACCRUED_INTEREST:
                if ev.units >= Decimal(0):
                    # Buy
                    accrued_income = -ev.accrued_interest
                    verb = 'Bought'
                else:
                    # Sell
                    accrued_income = ev.accrued_interest
                    verb = 'Sold'
                description = f'{verb} nominal £{abs(ev.units)}'

                _, next_coupon_date = gilt.prev_next_coupon_date(ev.date)
                if next_coupon_date > self.tax_year_end:
                    continue

                accrued_incomes.append((next_coupon_date, ev.date, gilt_state, description, accrued_income))
            elif ev.kind == Kind.INTEREST:
                if gilt_state.holding > Decimal(0):
                    interest = round(gilt_state.holding * Decimal(ev.interest), 2)
                    description = f'Interest of nominal £{gilt_state.holding}'
                    if isinstance(gilt, gilts.IndexLinkedGilt) and not gilt.is_fixed(ev.date):
                        self.provisional = True
                        description += footnote_mark
                    accrued_incomes.append((ev.date, ev.date, gilt_state, description, interest))
            else:
                assert ev.kind == Kind.REDEMPTION
                gilt_state.holding = Decimal(0)

        accrued_incomes.sort(key=operator.itemgetter(0, 1))

        self.yearly_acrued_income: dict[TaxYear, list[tuple[datetime.date, datetime.date, GiltState, str, Decimal]]] = {}
        for interest_date, date, gilt_state, description, income in accrued_incomes:
            tax_year = TaxYear.from_date(interest_date)
            year_acrued_income = self.yearly_acrued_income.setdefault(tax_year, [])
            year_acrued_income.append((interest_date, date, gilt_state, description, income))

    def report(self, report:Report) -> None:
        tax_years = list(self.yearly_acrued_income.keys())
        tax_years.sort()

        for tax_year in tax_years:
            report.write_heading(f'Tax year {tax_year}')

            header = ['Interest date', 'Gilt', 'Transaction date', 'Description', 'Income']
            rows: list[tuple[typing.Any, ...]] = []
            total = Decimal(0)
            for interest_date, date, gilt_state, description, income in self.yearly_acrued_income[tax_year]:
                rows.append((interest_date, gilt_state.name(), date, description, income))
                total += income
            footer = ['Total', '', '', ' '*32, total]
            report.write_table(rows, header=header, footer=footer, just='llllr', indent='  ')

        # Holdings
        report.write_heading('Final holdings')
        header = ['Gilt', 'Holding']
        rows = []
        for gilt_state in self.gilt_states.values():
            gilt = gilt_state.gilt
            if gilt.maturity <= self.tax_year_end:
                assert not gilt_state.holding
            else:
                rows.append((gilt_state.name(), gilt_state.holding))
        if not rows:
            rows.append(('None', Decimal('NaN')))
        report.write_table(rows, header=header, just='lr', indent='  ')

        # https://www.gov.uk/hmrc-internal-manuals/self-assessment-manual/sam121190
        if self.provisional:
            last_rpi_date = self.rpi_series.last_date()
            report.write_heading('Footnotes')
            report.write_paragraph(f'{footnote_mark} Provisional figures, assuming a RPI inflation rate of {gilts.IndexLinkedGilt.inflation_rate:.1%} from {last_rpi_date.day} {last_rpi_date:%B} {last_rpi_date.year}.')


def showwarning(message:Warning|str, category:type[Warning], filename:str, lineno:int, file:typing.TextIO|None=None, line:str|None=None) -> None:
    if file is None:
        file = sys.stderr
    file.write(f'warning: {category.__name__}: {message}\n')


def main() -> None:
    logging.basicConfig(format='%(asctime)s %(name)s %(levelname)s %(message)s', level=logging.INFO)

    argparser = argparse.ArgumentParser()
    argparser.add_argument('-y', '--tax-year', metavar='TAX_YEAR', default=None, help='tax year in XXXX/YYYY, XX/YY, YYYY, or YY format')
    argparser.add_argument('filename', nargs='+', metavar='FILENAME', help='CSV file with input trades')
    args = argparser.parse_args()

    tax_year_end = None
    if args.tax_year is not None:
        try:
            tax_year = TaxYear.from_string(args.tax_year)
        except ValueError as e:
            argparser.error(f'invalid tax year {args.tax_year!r}: {e}')
        tax_year_end = tax_year.end_date()

    calculator = Calculator(tax_year_end=tax_year_end)
    for arg in args.filename:
        with open(arg, 'rt') as stream:
            calculator.parse(stream)
    calculator.process()
    report = TextReport(sys.stdout)
    calculator.report(report)


if __name__ == '__main__':
    warnings.showwarning = showwarning
    main()
