#!/usr/bin/env python3


import csv
import os.path
import sys
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from gilts.gilts import Issued

fieldnames = [
    'ISIN_CODE',
    'INSTRUMENT_NAME',
    'REDEMPTION_DATE',
    'FIRST_ISSUE_DATE',
    'BASE_RPI_87',
]


csv_path = os.path.join(os.path.dirname(__file__), 'dmo_issued.csv')


def parse(parser:Iterable[dict[str, Any]], entries:dict[str, dict[str, Any]]) -> None:
    for entry in parser:
        entry['REDEMPTION_DATE'] = Issued._parse_date(entry['REDEMPTION_DATE']).isoformat()
        entry['FIRST_ISSUE_DATE'] = Issued._parse_date(entry['FIRST_ISSUE_DATE']).isoformat()
        try:
            entry['BASE_RPI_87'] = round(Decimal(entry['BASE_RPI_87']), 5)
        except KeyError:
            entry['BASE_RPI_87'] = ''

        entries[entry['ISIN_CODE']] = entry


def main() -> None:
    entries: dict[str, dict[str, Any]] = {}
    try:
        with open(csv_path, 'rt') as stream:
            for entry in csv.DictReader(stream):
                entries[entry['ISIN_CODE']] = entry
    except FileNotFoundError:
        pass

    if len(sys.argv) > 1:
        for arg in sys.argv[1:]:
            parse(Issued._parse_xml(arg), entries)
    else:
        parse(Issued._download(), entries)

    with open(csv_path, 'wt') as stream:
        w = csv.DictWriter(stream, fieldnames, extrasaction='ignore', lineterminator='\n')
        w.writeheader()
        for isin_code in sorted(entries):
            w.writerow(entries[isin_code])


if __name__ == '__main__':
    main()
