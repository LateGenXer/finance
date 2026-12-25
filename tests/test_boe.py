#
# Copyright (c) 2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import csv
import datetime
import math
import zipfile

import openpyxl
import pytest

from data import boe


@pytest.mark.live
def test_load():
    boe.load()


@pytest.mark.parametrize('measure', ('Nominal', 'Real', 'Inflation'))
def test_yield_curves(measure):
    yield_curve = boe.YieldCurve(measure)
    assert isinstance(yield_curve, boe.Curve)

    assert not math.isnan(yield_curve(0.0))
    assert not math.isnan(yield_curve(100.0))


def test_load_fake(monkeypatch, tmp_path) -> None:
    # Same layout as BoE's spreadsheets
    def add_sheet(wb:openpyxl.Workbook, title:str, years:list[float], rates:list[float|str], padding:bool) -> None:
        ws = wb.create_sheet(title)
        ws.append([None, title])
        ws.append([])
        ws.append(['Maturity'])
        ws.append(['years:', *years])
        ws.append(['#VALUE!'])
        ws.append([datetime.datetime(2026, 11, 30), *[9.0 for _ in years]])
        ws.append([datetime.datetime(2026, 12, 1), *rates])
        if padding:
            # Like most, but not all, of the actual spreadsheets
            ws.cell(1, len(years) + 2, ' ')

    def fake_download(url:str, filename:str, **kwargs) -> None:
        with zipfile.ZipFile(filename, 'w') as archive:
            for name in boe._measures.values():
                wb = openpyxl.Workbook()
                add_sheet(wb, '3. spot, short end', [0.08333333, 0.5], ['#N/A', 3.5], padding=True)
                add_sheet(wb, '4. spot curve', [0.5, 1, 40], [3.6, 4.0, 5.0], padding=False)
                with archive.open(f'{name} daily data current month.xlsx', 'w') as stream:
                    wb.save(stream)

    filename = tmp_path / 'boe-yield-curves.csv'
    monkeypatch.setattr(boe, 'download', fake_download)
    monkeypatch.setattr(boe, '_data_dir', str(tmp_path))
    monkeypatch.setattr(boe, '_filename', str(filename))

    boe.load()

    with open(filename, 'rt') as stream:
        rows = {float(row['Years']): row for row in csv.DictReader(stream)}
    assert list(rows) == pytest.approx([0.0, 1/12, 0.5, 1.0, 40.0], abs=1e-6)
    assert rows[0.0]['Date'] == '2026-12-01'
    # The latest rates, with the spot curve overriding the short end
    for measure in boe._measures:
        column = f'{measure}_Spot'
        assert [row[column] for row in rows.values()] == ['', '', '3.600000', '4.000000', '5.000000']
