#!/usr/bin/env python3
#
# Copyright (c) 2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import csv
import logging
import operator
import os.path

from data import lse


data_dir = os.path.dirname(__file__)
tidm_csv = os.path.join(data_dir, 'tidm.csv')


def load() -> dict[str, str]:
    tidms = {}

    with open(tidm_csv, 'rt') as stream:
        for isin, tidm in csv.reader(stream):
            assert lse.is_isin(isin)
            assert lse.is_tidm(tidm)
            tidms[isin] = tidm

    return tidms


def main() -> None:
    logging.basicConfig(format='%(asctime)s %(name)s %(levelname)s %(message)s', level=logging.INFO)

    tidms = load()

    # Include unpriced gilts, so that newly issued gilts are picked up before
    # their first close.
    _, content = lse.get_latest_gilt_prices(skip_unpriced=False)
    for item in content:
        isin = item['isin']
        tidm = item['tidm']
        assert lse.is_isin(isin)
        assert lse.is_tidm(tidm)

        try:
            assert tidms[isin] == tidm
        except KeyError:
            tidms[isin] = tidm

    # https://realpython.com/sort-python-dictionary/
    tidms = dict(sorted(tidms.items(), key=operator.itemgetter(0)))

    _tidm_csv = os.path.join(data_dir, '.tidm.csv')

    with open(_tidm_csv, 'wt') as stream:
        for isin, tidm in tidms.items():
            stream.write(f'{isin},{tidm}\n')

    os.replace(_tidm_csv, tidm_csv)


if __name__ == '__main__':
    main()
