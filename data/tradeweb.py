#
# Copyright (c) 2023-2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#



import csv
import datetime
import sys
from collections.abc import Iterator


def parse(filename:str) -> Iterator[dict[str, str]]:
    with open(filename, 'rt', encoding='utf-8-sig') as stream:
        for entry in csv.DictReader(stream):
            if entry['Type'] in ('Conventional', 'Index-linked'):

                # 1 7/8% Index-linked Treasury Gilt 2049 was erroneously classed as
                # Conventional for a few days.
                if entry['ISIN'] == 'GB00BT7J0134':
                    entry['Type'] = 'Index-linked'

                yield entry


# Derive gilt closing prices from Tradeweb
#
# https://reports.tradeweb.com/closing-prices/gilts/ > Type: Gilts Only > Export
#
def main() -> None:

    from data.tidm import load as load_tidms

    tidms = load_tidms()

    w = csv.writer(sys.stdout, lineterminator='\n')
    th = ['date', 'isin', 'tidm', 'price']
    w.writerow(th)
    for arg in sys.argv[1:]:

        for entry in parse(arg):
            lastclosedate = datetime.datetime.strptime(entry['Close of Business Date'], '%d/%m/%Y').date()
            isin = entry['ISIN']
            price = entry['Clean Price']
            try:
                tidm = tidms[isin]
            except KeyError:
                # Newly issued gilt not yet in tidm.csv
                sys.stderr.write(f'warning: no TIDM for {isin}; skipping\n')
                continue

            tr = [lastclosedate, isin, tidm, price]
            w.writerow(tr)


if __name__ == '__main__':
    main()
