#!/usr/bin/env python3
#
# Copyright (c) 2024-2025 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#

#
# Python capital gains calculator, inspired by https://www.cgtcalculator.com/ and
# https://github.com/mattjgalloway/cgtcalc
#
# See cgtcalc.md for usage instructions.
#


import argparse
import contextlib
import dataclasses
import datetime
import math
import operator
import os
import sys
import typing
import warnings
from collections.abc import Iterable, Sequence
from decimal import (
    ROUND_CEILING,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    Decimal,
    InvalidOperation,
)
from enum import Enum, IntEnum

from environ import get_version
from report import HtmlReport, PdfReport, Report, TextReport
from tax.uk import TaxYear

Kind = IntEnum('Kind', ['DIVIDEND', 'CAPRETURN', 'BUY', 'SELL', 'RESTRUCTURING'])


# Holding and matching relies upon this ordering
assert Kind.DIVIDEND < Kind.BUY
assert Kind.CAPRETURN < Kind.BUY
assert Kind.BUY < Kind.SELL


class InputError(ValueError):
    """Mistakes in the input trades, with a message for each."""

    def __init__(self, messages:list[str]):
        super().__init__('\n'.join(messages))
        self.messages = messages


# Location and text of the input lines
Sources = list[tuple[str, str]]


def format_location(sources:Sources) -> str:
    return ', '.join(location for location, _ in sources)


def format_error(sources:Sources, message:str) -> str:
    return '\n'.join([f'{format_location(sources)}: {message}'] + [f'    {text}' for _, text in sources])


@dataclasses.dataclass
class Trade:
    date: datetime.date
    kind: Kind
    params: list[typing.Any]

    # More than one when same-day trades are merged
    sources: Sources

    def error(self, security:str, message:str) -> InputError:
        return InputError([format_error(self.sources, f'{self.kind.name} {self.date:%d/%m/%Y} {security}: {message}')])


# https://www.gov.uk/hmrc-internal-manuals/capital-gains-manual/cg51560
Identification = Enum('Identification', ['SAME_DAY', 'BED_AND_BREAKFAST', 'POOL'])


@dataclasses.dataclass
class Acquisition:
    cost: Decimal
    shares: Decimal

    # How many shares are yet to to be identified
    unidentified: Decimal


@dataclasses.dataclass
class Disposal:
    proceeds: Decimal
    cost: Decimal
    shares: Decimal
    unidentified: Decimal
    identifications: list[tuple[Decimal, Identification, datetime.date, Decimal, Decimal]] = dataclasses.field(default_factory=list)


def identify(disposal:Disposal, acquisition:Acquisition, kind:Identification, acquisition_date:datetime.date, numerator:Decimal=Decimal(1), denominator:Decimal=Decimal(1)) -> None:
    assert disposal.unidentified > Decimal(0)
    assert acquisition.unidentified > Decimal(0)
    if disposal.unidentified*numerator >= acquisition.unidentified*denominator:
        identified = acquisition.unidentified
        acquisition.unidentified = Decimal(0)
        disposal.unidentified -= identified*denominator/numerator
    else:
        identified = disposal.unidentified*numerator/denominator
        acquisition.unidentified -= identified
        disposal.unidentified = Decimal(0)
    assert identified > Decimal(0)
    assert acquisition.unidentified >= Decimal(0)
    assert disposal.unidentified >= Decimal(0)
    identification = (identified, kind, acquisition_date, numerator, denominator)
    disposal.identifications.append(identification)


@dataclasses.dataclass
class PoolUpdate:
    date: datetime.date
    description: str
    identified: Decimal
    delta_cost: Decimal
    pool_shares: Decimal
    pool_cost: Decimal


@dataclasses.dataclass
class DisposalResult:
    date: datetime.date
    security: str
    shares: Decimal
    proceeds: Decimal
    costs: Decimal
    table: list[tuple[str, Decimal, str]]


# https://www.gov.uk/guidance/capital-gains-tax-rates-and-allowances
# https://www.rossmartin.co.uk/capital-gains-tax/110-capital-gains-tax-rates-a-allowances
allowances = {
    (2008, 2009):  9600,
    (2009, 2010): 10100,
    (2010, 2011): 10100,
    (2011, 2012): 10600,
    (2012, 2013): 10600,
    (2013, 2014): 10900,
    (2014, 2015): 11000,
    (2015, 2016): 11100,
    (2016, 2017): 11100,
    (2017, 2018): 11300,
    (2018, 2019): 11700,
    (2019, 2020): 12000,
    (2020, 2021): 12300,
    (2021, 2022): 12300,
    (2022, 2023): 12300,
    (2023, 2024):  6000,
    (2024, 2025):  3000,
    (2025, 2026):  3000,
    (2026, 2027):  3000,
}


# Round if necessary, but don't quantitize if not
def dround(d:Decimal, places:int=0, rounding:str|None=None) -> Decimal:
    assert isinstance(d, Decimal)
    _, _, exponent = d.as_tuple()
    assert isinstance(exponent, (int, str))
    if isinstance(exponent, str):
        return d
    elif exponent > 0:
        # Avoid exponential notation for integers
        q = Decimal((0, (1,), 0))
        return d.quantize(q, rounding=rounding)
    elif exponent >= -places:
        return d
    else:
        q = Decimal((0, (1,), -places))
        return d.quantize(q, rounding=rounding)


@dataclasses.dataclass
class TaxYearResult:
    tax_year: str
    disposals: list[DisposalResult] = dataclasses.field(default_factory=list)
    proceeds: Decimal = Decimal(0)
    costs: Decimal = Decimal(0)
    gains: Decimal = Decimal(0)
    losses: Decimal = Decimal(0)
    allowance: Decimal = Decimal(0)
    taxable_gain: Decimal = Decimal(0)
    carried_losses: Decimal = Decimal(0)


version = get_version()


@dataclasses.dataclass
class Result:
    section104_tables: dict[str, list[PoolUpdate]] = dataclasses.field(default_factory=dict)
    tax_years: dict[TaxYear, TaxYearResult] = dataclasses.field(default_factory=dict)

    def add_disposal(self, disposal:DisposalResult) -> None:

        tax_year = TaxYear.from_date(disposal.date)

        try:
            tax_year_result = self.tax_years[tax_year]
        except KeyError:

            tax_year_result = TaxYearResult(str(tax_year))
            self.tax_years[tax_year] = tax_year_result

        tax_year_result.disposals.append(disposal)
        tax_year_result.proceeds += disposal.proceeds
        tax_year_result.costs += disposal.costs
        gain = disposal.proceeds - disposal.costs
        if gain >= Decimal(0):
            tax_year_result.gains += gain
        else:
            tax_year_result.losses -= gain

        assert tax_year_result.proceeds - tax_year_result.costs == tax_year_result.gains - tax_year_result.losses

    def finalize(self) -> None:

        # https://realpython.com/sort-python-dictionary/
        self.tax_years = dict(sorted(self.tax_years.items(), key=operator.itemgetter(0)))
        assert sorted(self.tax_years) == list(self.tax_years)

        for tax_year, tyr in self.tax_years.items():
            tyr.disposals.sort(key=operator.attrgetter('date'))

            try:
                tyr.allowance = Decimal(allowances[tax_year])
            except KeyError:
                tyr.allowance = Decimal(0)
                warnings.warn(f'capital gains allowance for {tax_year} tax year unknown')

            tyr.taxable_gain = max(tyr.proceeds - tyr.costs - tyr.allowance, Decimal(0))
            tyr.carried_losses = max(tyr.costs - tyr.proceeds, Decimal(0))

    def write(self, report:Report) -> None:
        report.start('Capital Gains Calculation')

        report.write_heading('Summary')

        if self.tax_years:
            header = self.dataclass_to_header(TaxYearResult)
            just = self.dataclass_to_just(TaxYearResult)
            just[1] = 'r' # disposals
            rows = []
            for tyr in self.tax_years.values():
                row = dataclasses.astuple(tyr, tuple_factory=list)
                row[1] = len(row[1]) # disposals
                rows.append(row)
            report.write_table(rows, header=header, just=just)
        else:
            report.write_paragraph('No disposals in range.')

        for tax_year, tyr in self.tax_years.items():
            assert tyr.disposals

            report.write_heading(f'Tax year {tax_year}')

            pre_budget_gains:Decimal = Decimal(0)
            post_budget_gains:Decimal = Decimal(0)

            for no, disposal in enumerate(tyr.disposals, start=1):
                gain = disposal.proceeds - disposal.costs
                if gain < Decimal(0):
                    sign = 'LOSS'
                    gain = -gain
                else:
                    sign = 'GAIN'
                    if tax_year == (2024, 2025):
                        if disposal.date >= datetime.date(2024, 10, 30):
                            post_budget_gains += gain
                        else:
                            pre_budget_gains += gain

                report.write_heading(f'{no}. SOLD {disposal.shares} {disposal.security} on {disposal.date} for £{disposal.proceeds} giving {sign} of £{gain}', level=3)

                footer = ('Gain', str(disposal.proceeds - disposal.costs), '')
                report.write_table(disposal.table, footer=footer, just='lrl', indent='  ')

            # https://www.gov.uk/guidance/work-out-your-capital-gains-tax-adjustment-for-the-2024-to-2025-tax-year
            if tax_year == (2024, 2025):
                report.write_heading(f'Capital Gains Tax adjustment for {tax_year}', level=2)
                assert pre_budget_gains + post_budget_gains == tyr.gains
                rows = [
                    ['Total gains on or after 30 October 2024:', post_budget_gains],
                    ['Total gains before 30 October 2024:',  pre_budget_gains],
                    ['Total losses:', tyr.losses],
                ]
                report.write_table(rows, just='lr', indent='  ')

        if self.section104_tables:
            report.write_heading('Section 104 Holdings')

            securities = list(self.section104_tables.keys())
            securities.sort()

            for security in securities:
                data = self.section104_tables[security]

                report.write_heading(security, level=2)

                self.write_table(report, data, indent='  ')

        report.write_heading('About')

        report.write_paragraph(f'Generated by cgtcalc.py version {version}.')

        report.end()

    def filter_tax_year(self, tax_year:TaxYear) -> None:
        self.tax_years = {ty:tyr for ty, tyr in self.tax_years.items() if ty == tax_year}

        assert tax_year.year1 + 1 == tax_year.year2
        start_date = tax_year.start_date()
        end_date = tax_year.end_date()

        for security, table in list(self.section104_tables.items()):
            filtered = []
            for update in table:
                if update.date <= end_date:
                    filtered.append(update)
                if update.date < start_date and not update.pool_shares and not update.pool_cost:
                    filtered = []
            if filtered:
                self.section104_tables[security] = filtered
            else:
                del self.section104_tables[security]

    @staticmethod
    def dataclass_to_header(class_or_instance:typing.Any) -> list[str]:
        header = [field.name.replace('_', ' ').title().replace('Delta ', 'Δ') for field in dataclasses.fields(class_or_instance)]
        return header

    @staticmethod
    def dataclass_to_just(class_or_instance:typing.Any) -> list[str]:
        just = []
        for field in dataclasses.fields(class_or_instance):
            j = 'l'
            t = field.type
            assert not isinstance(t, str) # https://bugs.python.org/issue39442
            if t in (int, float, Decimal):
                j = 'r'
            if t in (datetime.date, datetime.datetime):
                j = 'c'
            just.append(j)
        return just

    def write_table(self, report:Report, data:Sequence[typing.Any], indent:str='') -> None:
        assert data
        obj0 = data[0]
        header = self.dataclass_to_header(obj0)
        just = self.dataclass_to_just(obj0)
        rows = [list(dataclasses.astuple(obj)) for obj in data]
        report.write_table(rows, header=header, indent=indent, just=just)


def is_close_decimal(a:Decimal, b:Decimal, abs_tol:Decimal=Decimal('.01')) -> bool:
    return abs(a - b) <= abs_tol


def update_pool(pool_updates:list[PoolUpdate], pool:Acquisition, trade:Trade, description:str, delta_cost:Decimal=Decimal('NaN'), delta_shares:Decimal=Decimal('NaN')) -> None:
    if not delta_cost.is_nan():
        pool.cost += delta_cost
        if not pool.cost:
            pool.cost = Decimal(0)
    if not delta_shares.is_nan():
        pool.shares += delta_shares

    pool_updates.append(PoolUpdate(
        date=trade.date,
        description=description.ljust(32),
        identified=abs(delta_shares),
        delta_cost=delta_cost,
        pool_shares=pool.shares,
        pool_cost=dround(pool.cost, 2),
    ))


# Parameters of each kind of transaction; the ones in brackets are optional
trade_params = {
    'BUY': ['shares', 'price', 'expenses', '[tax]'],
    'SELL': ['shares', 'price', 'expenses', '[tax]'],
    'DIVIDEND': ['holding', 'total-income'],
    'CAPRETURN': ['group2-holding', 'total-equalisation'],
    'R': ['restructuring-factor'],
    'SPLIT': ['factor'],
    'UNSPLIT': ['factor'],
}

trade_aliases = {'B': 'BUY', 'S': 'SELL'}


def parse_number(name:str, field:str) -> Decimal:
    try:
        value = Decimal(field)
    except InvalidOperation:
        value = Decimal('NaN')
    if not value.is_finite():
        raise ValueError(f'invalid {name} {field!r}, expected a number without thousands separators or currency symbols')
    if name in ('shares', 'factor', 'restructuring-factor') and value <= 0:
        raise ValueError(f'invalid {name} {field!r}, must be greater than zero')
    if name in ('price', 'holding', 'group2-holding') and value < 0:
        raise ValueError(f'invalid {name} {field!r}, must not be negative')
    return value


def parse_trade(line:str, sources:Sources) -> tuple[str, Trade]:
    """Parse a line into a security and trade, raising ValueError if malformed."""

    row = line.split()

    # Case-insensitive
    trade = row[0].upper()
    trade = trade_aliases.get(trade, trade)
    try:
        names = trade_params[trade]
    except KeyError:
        raise ValueError(f'unknown transaction kind {row[0]!r}, expected one of B, S, {", ".join(trade_params)}') from None

    fields = row[3:]
    required = sum(not name.startswith('[') for name in names)
    if not required <= len(fields) <= len(names):
        raise ValueError(f'wrong number of fields ({len(row)}), expected: {trade} date security {" ".join(names)}')

    _, date_str, security = row[:3]
    try:
        date = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
    except ValueError:
        raise ValueError(f'invalid date {date_str!r}, expected DD/MM/YYYY') from None

    params = [parse_number(name.strip('[]'), field) for name, field in zip(names, fields, strict=False)]

    if trade == 'BUY':
        kind = Kind.BUY
        if len(params) == 4:
            tax = params.pop()
            params[2] += tax
    elif trade == 'SELL':
        kind = Kind.SELL
        # Section 104 rules
        if date < datetime.date(2008, 4, 6):
            raise ValueError('disposals before 6 April 2008 unsupported; replace earlier trades with BUY for Section 104 holding')
        if len(params) == 4:
            tax = params.pop()
            if tax:
                raise ValueError('tax is not supported on SELL; add it to the expenses instead')
    elif trade == 'CAPRETURN':
        kind = Kind.CAPRETURN
    elif trade == 'DIVIDEND':
        kind = Kind.DIVIDEND
    else:
        kind = Kind.RESTRUCTURING
        factor, = params
        if trade == 'UNSPLIT':
            params = [Decimal(1), factor]
        elif trade == 'SPLIT' or factor >= Decimal(1):
            params = [factor, Decimal(1)]
        else:
            params = [Decimal(1), dround(Decimal(1) / factor, 6)]

    return security, Trade(date, kind, params, sources)


class Calculator:

    def __init__(self, rounding:bool=True):
        self.places:int = 0 if rounding else 2
        self.securities: dict[str, list[Trade]] = {}

    def parse(self, stream:typing.TextIO, filename:str='') -> None:
        """Parse trades, raising an InputError with all malformed lines, if any."""
        prefix = f'{filename}: ' if filename else ''
        errors: list[str] = []
        for line_no, line in enumerate(stream, start=1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue

            sources = [(f'{prefix}line {line_no}', line)]
            try:
                security, tr = parse_trade(line, sources)
            except ValueError as e:
                errors.append(format_error(sources, str(e)))
                continue

            trades = self.securities.setdefault(security, [])
            trades.append(tr)

        if errors:
            raise InputError(errors)

    def parse_files(self, streams:Iterable[typing.TextIO]) -> None:
        """Parse several files, raising an InputError with the malformed lines of all, if any."""
        errors: list[str] = []
        for stream in streams:
            try:
                self.parse(stream, getattr(stream, 'name', ''))
            except InputError as e:
                errors.extend(e.messages)
        if errors:
            raise InputError(errors)

    def calculate(self) -> Result:
        result = Result()

        for security, trades in self.securities.items():
            # Sort
            trades.sort(key=operator.attrgetter("date", "kind"))

            # Merge same-day buys/sells, as per
            # https://www.gov.uk/hmrc-internal-manuals/capital-gains-manual/cg51560#IDATX33F
            i = 0
            while i + 1 < len(trades):
                tr0 = trades[i + 0]
                tr1 = trades[i + 1]
                if tr0.date == tr1.date and tr0.kind == tr1.kind and tr0.kind in (Kind.BUY, Kind.SELL):
                    shares0, price0, charges0 = tr0.params
                    shares1, price1, charges1 = tr1.params
                    shares = shares0 + shares1
                    price = (shares0*price0 + shares1*price1) / shares
                    charges = charges0 + charges1
                    params0 = [shares, price, charges]
                    trades[i] = Trade(tr0.date, tr0.kind, params0, tr0.sources + tr1.sources)
                    trades.pop(i + 1)
                else:
                    i += 1

            acquisitions = {}
            disposals = {}

            for tr in trades:
                if tr.kind == Kind.BUY:
                    shares, price, charges = tr.params
                    # XXX: We could track acquisition charges separately (and
                    # round it separately) but coalescing into a single figure
                    # greatly simplifies things
                    cost = shares*price + charges
                    cost = dround(cost, 2, ROUND_HALF_EVEN) # Compensate rounding in unit price
                    cost = dround(cost, self.places, ROUND_CEILING)
                    acquisition = Acquisition(cost, shares, shares)
                    assert tr.date not in acquisitions
                    acquisitions[tr.date] = acquisition
                if tr.kind == Kind.SELL:
                    shares, price, charges = tr.params
                    proceeds = shares*price
                    proceeds = dround(proceeds, 2, ROUND_HALF_EVEN) # Compensate rounding in unit price
                    proceeds = dround(proceeds, self.places, ROUND_FLOOR)
                    charges = dround(charges, self.places, ROUND_CEILING)
                    disposal = Disposal(proceeds, charges, shares, shares)
                    assert tr.date not in disposals
                    disposals[tr.date] = disposal

            # Same day rule
            for date, disposal in disposals.items():
                try:
                    acquisition = acquisitions[date]
                except KeyError:
                    continue
                identify(disposal, acquisition, Identification.SAME_DAY, date)

            # Bed and Breakfast rule
            for i in range(len(trades)):
                tr = trades[i]
                if tr.kind != Kind.SELL:
                    continue
                disposal = disposals[tr.date]
                if not disposal.unidentified:
                    continue
                j = i + 1
                numerator = Decimal(1)
                denominator = Decimal(1)
                for j in range(i, len(trades)):
                    tr2 = trades[j]
                    if (tr2.date - tr.date).days > 30:
                        break
                    if tr2.kind == Kind.RESTRUCTURING:
                        n, d = tr2.params
                        numerator *= n
                        denominator *= d
                    if tr2.kind != Kind.BUY:
                        continue
                    acquisition = acquisitions[tr2.date]
                    if not acquisition.unidentified:
                        continue
                    identify(disposal, acquisition, Identification.BED_AND_BREAKFAST, tr2.date, numerator, denominator)
                    if not disposal.unidentified:
                        break

            pool_updates: list[PoolUpdate] = []

            # Walk trades chronologically:
            # - pooling unidentified shares into a Section 104 pool
            # - tracking equalisation group 1 and group 2 shares and acquisitions
            pool = Acquisition(Decimal(0), Decimal(0), Decimal(0))
            group1_holding = Decimal(0)
            group2_holding = Decimal(0)
            for tr in trades:
                try:
                    if tr.kind == Kind.BUY:
                        acquisition = acquisitions[tr.date]
                        if acquisition.unidentified:
                            if acquisition.unidentified == acquisition.shares:
                                delta_cost = acquisition.cost
                            else:
                                delta_cost = dround(acquisition.cost * acquisition.unidentified / acquisition.shares, self.places, ROUND_CEILING)
                            update_pool(pool_updates, pool, tr,
                                description=f'Bought {acquisition.shares} shares for £{acquisition.cost}',
                                delta_cost=delta_cost,
                                delta_shares=acquisition.unidentified
                            )
                        group2_holding += acquisition.shares

                    elif tr.kind == Kind.SELL:
                        disposal = disposals[tr.date]

                        table = []
                        table.append(('Disposal proceeds', disposal.proceeds, ''))
                        if disposal.cost:
                            table.append(('Disposal costs', -disposal.cost, ''))
                        for identification in disposal.identifications:
                            identified, kind, acquisition_date, numerator, denominator = identification
                            acquisition = acquisitions[acquisition_date]
                            if kind == Identification.SAME_DAY:
                                assert numerator == Decimal(1)
                                assert denominator == Decimal(1)
                                acquisition_date_desc = 'same day'
                            else:
                                assert kind == Identification.BED_AND_BREAKFAST
                                acquisition_date_desc = f'{acquisition_date} (B&B)'
                            if numerator != Decimal(1) or denominator != Decimal(1):
                                restructuring_desc = f' ({numerator}-for-{denominator})'
                            else:
                                restructuring_desc = ''
                            assert identified > Decimal(0)
                            assert identified <= acquisition.shares
                            if identified == acquisition.shares:
                                description = f'Cost of {acquisition.shares}{restructuring_desc} shares acquired on {acquisition_date_desc} for £{acquisition.cost}'
                                table.append((description, -acquisition.cost, ''))
                            else:
                                description = f'Cost of {identified}{restructuring_desc} shares of {acquisition.shares} acquired on {acquisition_date_desc} for £{acquisition.cost}'
                                cost = dround(acquisition.cost * identified / acquisition.shares, self.places, ROUND_CEILING)
                                table.append((description, -cost, f'(-{acquisition.cost} × {identified} / {acquisition.shares})'))
                        if disposal.unidentified:
                            assert pool.cost >= Decimal(0)
                            if pool.shares < disposal.unidentified:
                                available = disposal.shares - disposal.unidentified + pool.shares
                                raise tr.error(security, f'{disposal.shares} shares sold but only {available} are available; check for missing or misdated BUY, SPLIT or UNSPLIT lines')
                            identified = disposal.unidentified
                            if identified == pool.shares:
                                description = f'Cost of {pool.shares} shares in S.104 holding for £{pool.cost}'
                                cost = pool.cost
                                table.append((description, -cost, ''))
                            else:
                                description = f'Cost of {identified} shares of {pool.shares} in S.104 holding for £{pool.cost}'
                                cost = dround(pool.cost * identified / pool.shares, self.places, ROUND_CEILING)
                                table.append((description, -cost, f'({-pool.cost} × {identified} / {pool.shares})'))
                            update_pool(pool_updates, pool, tr,
                                description=f'Sold {disposal.shares} shares',
                                delta_shares = -identified,
                                delta_cost = -cost
                            )

                        # Assume FIFO for notional distributions and equalisation payments
                        if group1_holding >= disposal.shares:
                            group1_holding -= disposal.shares
                        else:
                            group2_holding -= disposal.shares - group1_holding
                            group1_holding = Decimal(0)

                        gain = Decimal(0)
                        allowable_costs = Decimal(0)
                        for description, cost, calculation in table:
                            if calculation:
                                assert math.isclose(eval(calculation.replace('×', '*')), cost, abs_tol=1.0)
                            gain += cost
                            if cost < Decimal(0):
                                allowable_costs -= cost

                        assert gain == disposal.proceeds - allowable_costs

                        result.add_disposal(DisposalResult(
                            date=tr.date,
                            security=security,
                            shares=disposal.shares,
                            proceeds=disposal.proceeds,
                            costs=allowable_costs,
                            table=table
                        ))

                    elif tr.kind == Kind.DIVIDEND:

                        if not pool.shares:
                            raise tr.error(security, 'no shares held on ex-dividend date')

                        reference_holding, income = tr.params
                        holding = group1_holding + group2_holding
                        if not (is_close_decimal(reference_holding, holding) or is_close_decimal(reference_holding, pool.shares)):
                            warnings.warn(f'{format_location(tr.sources)}: DIVIDEND {tr.date:%d/%m/%Y} {security}: expected holding of {holding} {security} but {reference_holding} were specified')
                        assert pool.shares >= holding

                        # https://www.gov.uk/hmrc-internal-manuals/capital-gains-manual/cg57707
                        # Add notional distribution to the Section 104 pool cost
                        income = dround(income, self.places, ROUND_CEILING)

                        update_pool(pool_updates, pool, tr,
                            description="Notional distribution",
                            delta_cost=income,
                        )

                    elif tr.kind == Kind.CAPRETURN:
                        if not pool.shares:
                            raise tr.error(security, 'no shares held on ex-dividend date')

                        reference_holding, equalisation = tr.params
                        if not is_close_decimal(reference_holding, group2_holding):
                            warnings.warn(f'{format_location(tr.sources)}: CAPRETURN {tr.date:%d/%m/%Y} {security}: expected Group 2 holding of {group2_holding} {security} but {reference_holding} was specified')

                        # https://www.gov.uk/hmrc-internal-manuals/capital-gains-manual/cg57705
                        # Allocate equalisation payments to Group 2 acquisitions in proportion to the remaining holdings
                        if equalisation > pool.cost:
                            raise tr.error(security, f'equalisation of £{equalisation} exceeds the £{pool.cost} cost of the Section 104 holding')

                        equalisation = dround(equalisation, self.places, ROUND_FLOOR)

                        update_pool(pool_updates, pool, tr,
                            description="Equalisation payment",
                            delta_cost = -equalisation,
                        )

                        # Move Group 2 shares into Group 1
                        group1_holding += group2_holding
                        group2_holding = Decimal(0)

                    elif tr.kind == Kind.RESTRUCTURING:

                        numerator, denominator = tr.params

                        pool.shares    = pool.shares    * numerator / denominator
                        group1_holding = group1_holding * numerator / denominator
                        group2_holding = group2_holding * numerator / denominator

                        pool_updates.append(PoolUpdate(
                            date=tr.date,
                            description=f"{numerator}-for-{denominator} share restructuring",
                            identified=Decimal('NaN'),
                            delta_cost=Decimal('NaN'),
                            pool_shares=pool.shares,
                            pool_cost=dround(pool.cost, 2),
                        ))

                    else:  # pragma: no cover
                        raise NotImplementedError(tr.kind)

                except InputError:
                    raise
                except BaseException:
                    sys.stderr.write(f"Exception calculating trade: {tr}\n")
                    raise

            if pool_updates:
                result.section104_tables[security] = pool_updates

        result.finalize()

        return result


def main() -> None:
    argparser = argparse.ArgumentParser()
    argparser.add_argument('-y', '--tax-year', metavar='TAX_YEAR', default=None, help='tax year in XXXX/YYYY, XX/YY, YYYY, or YY format')
    argparser.add_argument('--rounding', action=argparse.BooleanOptionalAction, default=True, help='(dis)enable rounding to whole pounds')
    argparser.add_argument('--format', choices=['text', 'html', 'pdf'], default='text')
    argparser.add_argument('filename', nargs='+', metavar='FILENAME', help='file with input trades')
    args = argparser.parse_args()

    calculator = Calculator(rounding=args.rounding)
    try:
        with contextlib.ExitStack() as stack:
            calculator.parse_files([stack.enter_context(open(filename, 'rt')) for filename in args.filename])
        result = calculator.calculate()
    except InputError as e:
        sys.exit(str(e))

    if args.tax_year is not None:
        try:
            tax_year = TaxYear.from_string(args.tax_year)
        except ValueError as e:
            argparser.error(f'invalid tax year {args.tax_year!r}: {e}')
        result.filter_tax_year(tax_year)

    stream = sys.stdout
    report: Report
    if args.format == 'text':
        report = TextReport(stream)
    elif args.format == 'html':
        report = HtmlReport(stream)
    else:
        assert args.format == 'pdf'
        root, _ = os.path.splitext(args.filename[0])
        output = root + '.pdf'
        assert output not in args.filename
        sys.stderr.write(f'info: writing report to {output}\n')
        with open(output, 'wb') as pdf_stream:
            result.write(PdfReport(pdf_stream))
        return
    result.write(report)


if __name__ == '__main__':
    main()
