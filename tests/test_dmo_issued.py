#
# Copyright (c) 2026 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import csv
import os.path
import sys

from data import dmo_issued


xml_path = os.path.join(os.path.dirname(__file__), 'data', 'dmo-D1A-20231201.xml')


def read(path) -> dict[str, dict[str, str]]:
    with open(path, 'rt') as stream:
        return {entry['ISIN_CODE']: entry for entry in csv.DictReader(stream)}


def test_main(monkeypatch, tmp_path) -> None:
    csv_path = tmp_path / 'dmo_issued.csv'
    monkeypatch.setattr(dmo_issued, 'csv_path', str(csv_path))
    monkeypatch.setattr(sys, 'argv', ['dmo_issued.py', xml_path])

    # From scratch
    dmo_issued.main()
    entries = read(csv_path)
    assert list(entries) == sorted(entries)
    assert entries['GB00BMGR2791'] == {
        'ISIN_CODE': 'GB00BMGR2791',
        'INSTRUMENT_NAME': '0 1/8% Treasury Gilt 2024',
        'REDEMPTION_DATE': '2024-01-31',
        'FIRST_ISSUE_DATE': '2020-10-07',
        'BASE_RPI_87': '',
    }

    # Matches what was recorded for the same gilts
    recorded = read(os.path.join(os.path.dirname(dmo_issued.__file__), 'dmo_issued.csv'))
    for isin, entry in entries.items():
        assert entry['REDEMPTION_DATE'] == recorded[isin]['REDEMPTION_DATE']
        assert entry['BASE_RPI_87'] == recorded[isin]['BASE_RPI_87']

    # Redeemed gilts, no longer in the report, are kept
    old = 'GB0000727205,8% Treasury Stock 2003,2003-06-10,1992-12-03,'
    with open(csv_path, 'at') as stream:
        stream.write(old + '\n')
    dmo_issued.main()
    assert list(read(csv_path)) == sorted([*entries, 'GB0000727205'])
    assert old in csv_path.read_text().splitlines()


def test_main_download(monkeypatch, tmp_path) -> None:
    csv_path = tmp_path / 'dmo_issued.csv'
    monkeypatch.setattr(dmo_issued, 'csv_path', str(csv_path))
    monkeypatch.setattr(sys, 'argv', ['dmo_issued.py'])
    dmo_issued.main()
    assert read(csv_path)
