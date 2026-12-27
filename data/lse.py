"""London Stock Exchange helpers."""


#
# Copyright (c) 2023-2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import csv
import datetime
import email.utils
import logging
import os.path
import string
import sys
from pprint import pp
from typing import Any

import requests

__all__ = [
    'get_instrument_data',
    'get_latest_gilt_prices',
    'lookup_tidm',
]


logger = logging.getLogger('lse')


def is_tidm(tidm:str) -> bool:
    if len(tidm) not in (3, 4):
        return False

    for c in tidm:
        if c not in string.ascii_uppercase + string.digits + string.punctuation:
            return False

    return True


# Luhn algorithm
def luhn(n: str) -> str:
    assert isinstance(n, str)
    assert n.isnumeric()

    ln = len(n)
    s = 0
    for i in range(ln):
        d = n[ln - i - 1]
        if i & 1 == 0:
            d = str(int(d) * 2)
        for c in d:
            s += int(c)
    ck = 10 - (s % 10)

    ck = ck % 10

    return str(ck)


# https://en.wikipedia.org/wiki/International_Securities_Identification_Number
def is_isin(ticker: str) -> bool:
    assert isinstance(ticker, str)

    if len(ticker) != 12:
        return False

    if not ticker[:2].isalpha():
        return False

    if not ticker[2:11].isalnum():
        return False

    if not ticker[11].isnumeric():
        return False

    n = ''
    for c in ticker[:11]:
        if c.isalpha():
            n += str(ord(c.upper()) - 55)
        else:
            assert c.isnumeric()
            n += c
    ck = luhn(n)

    return ticker[11] == ck


_headers = {
    'accept': 'application/json',
    'origin': 'https://www.londonstockexchange.com',
    'referer': 'https://www.londonstockexchange.com/',
    'user-agent': 'Mozilla/5.0'
}


_api = 'https://apidata.londonstockexchange.com'


# https://requests.readthedocs.io/en/latest/user/advanced/#keep-alive
_session = requests.Session()


def _get(path:str, params:dict[str, str]) -> dict[str, Any]:
    r = _session.get(_api + path, params=params, headers=_headers, stream=False)
    try:
        obj = r.json()
    except ValueError:
        obj = {}
    if not r.ok:
        raise ValueError(obj.get('message', str(r.status_code)))
    data: dict[str, Any] = obj['data']
    return data


# https://www.londonstockexchange.com/live-markets/market-data-dashboard/price-explorer
def _search(quick_filter_text:str, filter_model:dict[str, Any]|None=None) -> tuple[datetime.datetime, list[dict[str, Any]]]:
    url = _api + '/search/v1/query'
    # Use small pages under pytest to exercise paging, as there are only ~100
    # gilts; otherwise large pages to minimize requests.
    page_size = 25 if 'PYTEST_CURRENT_TEST' in os.environ else 150
    start_row = 0
    content: list[dict[str, Any]] = []
    while True:
        payload = {
            'type': 'instrument',
            'group': False,
            'tradingVenue': 'LSE',
            'quickFilterText': quick_filter_text,
            'startRow': start_row,
            # endRow is exclusive
            'endRow': start_row + page_size,
        }
        if filter_model is not None:
            payload['filterModel'] = filter_model
        r = _session.post(url, headers=_headers, json=payload, stream=False)
        assert r.ok
        # This can create troubles with timezones
        dt = email.utils.parsedate_to_datetime(r.headers['Date'])
        obj = r.json()
        data = obj.get('Data', [])
        instruments = [item for item in data if item['type'] == 'instrument']
        content.extend(instruments)
        start_row += page_size
        # Results include news items after the instruments, which we don't
        # need, and deep pages can trigger server errors, so stop early.
        if len(instruments) < len(data) or not data or start_row >= obj['rowCount']:
            return dt, content


def lookup_tidm(isin:str) -> str:
    logger.info(f'Looking up TIDM of {isin}')
    # Grouped search returns all listings of the instrument in a single
    # unpaginated response, as done by the website's search box.
    payload = {
        'type': 'instrument',
        'group': True,
        'quickFilterText': isin,
    }
    r = _session.post(_api + '/search/v1/query', headers=_headers, json=payload, stream=False)
    r.raise_for_status()
    instruments = [
        item for item in r.json().get('Data', [])
        if item['type'] == 'instrument' and item['isin'] == isin and item['tradingVenue'] == 'LSE'
    ]
    if len(instruments) != 1:
        logger.warning(f'Found {len(instruments)} TIDMs for ISIN {isin}')
    tidm: str = instruments[0]['tidm']
    return tidm


def _parse_price(value:str|None) -> float|None:
    if value is None or value in ('', '-'):
        return None
    return float(value.replace(',', ''))


def _parse_date(value:str|None) -> datetime.date|None:
    if value is None or value in ('', '-'):
        return None
    return datetime.datetime.strptime(value, '%d %B %Y').date()


def get_instrument_data(tidm:str) -> dict[str, Any]:
    logger.info(f'Getting {tidm} instrument data')

    instrument = _get('/nrdp/v1', {'tidm': tidm})
    assert instrument['tidm'] == tidm

    ric = _get('/rdp/v1/ric', {'tidm': tidm})['ric']
    pricing = _get('/rdp/v1/pricing', {'ric': ric})

    # Last close is formatted as "<price> on <date>"
    lastclose_s, _, lastclosedate_s = pricing.get('LAST_CLOSE_LAST_CLOSE_DATE', '').partition(' on ')
    if not lastclosedate_s:
        lastclose_s = pricing.get('LAST_CLOSE')
        lastclosedate_s = pricing.get('OFF_CLS_DT')
    lastclose = _parse_price(lastclose_s)
    lastclosedate = _parse_date(lastclosedate_s)

    # TRDPRC_1 can be empty when market is closed, or for instruments with low
    # trading volume
    lastprice = _parse_price(pricing.get('TRDPRC_1'))
    if lastprice is None:
        lastprice = lastclose

    return {
        'tidm': tidm,
        'isin': instrument['isinCode'],
        'ric': ric,
        'name': instrument['instrumentName'],
        'currency': instrument['currency'],
        'lastprice': lastprice,
        'lastclose': lastclose,
        'lastclosedate': None if lastclosedate is None else lastclosedate.isoformat(),
        'bid': _parse_price(pricing.get('BID')),
        'offer': _parse_price(pricing.get('ASK')),
        'midPrice': _parse_price(pricing.get('MID_PRICE')),
    }


def get_latest_gilt_prices(skip_unpriced:bool=True) -> tuple[datetime.datetime, list[dict[str, Any]]]:
    '''Get the latest gilt prices.

    Gilts without price (e.g., newly issued gilts before their first close) are
    skipped, unless skip_unpriced is false, in which case they are returned with
    a None price.
    '''

    logger.info('Getting gilt prices from LSE')

    # https://www.londonstockexchange.com/en/price-explorer?priceExplorer_searchTag=Gilts
    # The searchTag filter alone merely ranks Gilts first, so also search for
    # TRIH (HM Treasury's issuer code) which excludes STRIPS (UKTS).
    filter_model = {'searchTag': {'filterType': 'set', 'values': ['Gilts']}}
    dt, instruments = _search('TRIH', filter_model)
    content: list[dict[str, Any]] = []
    for instrument in instruments:
        if instrument['issuerCode'] != 'TRIH' or 'Gilts' not in (instrument['searchTag'] or []):
            continue
        lastprice = _parse_price(instrument['price'])
        if lastprice is None and skip_unpriced:
            continue
        content.append({
            'isin': instrument['isin'],
            'tidm': instrument['tidm'],
            'ric': instrument['ric'],
            'description': instrument['instrumentName'],
            'currency': instrument['currency'],
            'lastprice': lastprice,
        })
    return dt, content


def main() -> None:
    logging.basicConfig(format='%(asctime)s %(name)s %(levelname)s %(message)s', level=logging.INFO)

    _, content = get_latest_gilt_prices()

    isins = set()
    latestclosedate = datetime.date(datetime.MINYEAR, 1, 1)

    w = csv.writer(sys.stdout, lineterminator='\n')

    th = ['date', 'isin', 'tidm', 'price']
    w.writerow(th)

    for item in content:
        isin = item['isin']
        tidm = item['tidm']

        data = get_instrument_data(tidm)

        try:
            assert data['tidm'] == tidm
            assert data['isin'] == isin
            assert data['currency'] == 'GBP'

            lastclose = data['lastclose']
            if lastclose is None:
                # Newly auctioned gilts often start with a null closing price
                continue

            lastclosedate = datetime.datetime.fromisoformat(data['lastclosedate']).date()

        except Exception:  # pragma: no cover
            pp(data, stream=sys.stderr)
            raise

        tr = [lastclosedate.isoformat(), isin, tidm, lastclose]
        w.writerow(tr)

        isins.add(isin)
        latestclosedate = max(latestclosedate, lastclosedate)

    # LSE sometimes gives incomplete data when ongoing maintenance
    from gilts.gilts import Issued
    issued = Issued(csv_filename = os.path.join(os.path.dirname(__file__), 'dmo_issued.csv'), rpi_series=None)
    from ukcalendar import next_business_day
    settlement_date = next_business_day(latestclosedate)

    status = 0
    for gilt in issued.filter(settlement_date=settlement_date):
        if gilt.isin not in isins:
            sys.stderr.write(f'error: {gilt.isin} ({gilt.short_name()}): price missing\n')
            status = 1
    sys.exit(status)


if __name__ == '__main__':
    main()
