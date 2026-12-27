#
# Copyright (c) 2026 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import csv
import io
import os.path
import sys

from data import tidm, tradeweb

data_dir = os.path.join(os.path.dirname(__file__), 'data')


def test_main(monkeypatch, capsys) -> None:
    filename = os.path.join(data_dir, 'Tradeweb_FTSE_ClosePrices_20231201.csv')
    monkeypatch.setattr(sys, 'argv', ['tradeweb.py', filename])
    tradeweb.main()
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert rows
    for row in rows:
        assert row['date'] == '2023-12-01'
        assert float(row['price']) > 0.0
    assert len(rows) == len(list(tradeweb.parse(filename)))


def test_main_no_tidm(monkeypatch, capsys) -> None:
    filename = os.path.join(data_dir, 'Tradeweb_FTSE_ClosePrices_20231201.csv')
    isins = [entry['ISIN'] for entry in tradeweb.parse(filename)]

    # Pretend the first gilt was newly issued
    tidms = tidm.load()
    del tidms[isins[0]]
    monkeypatch.setattr(tidm, 'load', lambda: tidms)

    monkeypatch.setattr(sys, 'argv', ['tradeweb.py', filename])
    tradeweb.main()
    captured = capsys.readouterr()
    assert captured.err == f'warning: no TIDM for {isins[0]}; skipping\n'
    assert [row['isin'] for row in csv.DictReader(io.StringIO(captured.out))] == isins[1:]
