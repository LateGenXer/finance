#
# Copyright (c) 2026 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


#
# Test the code that depends on LSE's API with canned responses.  See
# test_lse.py for tests against the actual service.
#


import csv
import io
import os.path
import types

import pytest

from data import lse, tidm
from gilts.gilts import GiltPrices


_http_date = 'Tue, 01 Dec 2026 17:00:00 GMT'


class FakeSession:
    '''Mimic the subset of LSE's API responses used by data/lse.py.'''

    def __init__(self) -> None:
        self.instruments: list[dict] = []
        self.pricing: dict[str, dict] = {}
        self.searches = 0

    def add(self, isin:str, tidm:str, price:str|None='99.50', issuer:str='TRIH', tags:tuple[str, ...]|None=('Gilts',), **pricing:str|None) -> None:
        self.instruments.append({
            'type': 'instrument',
            'isin': isin,
            'tidm': tidm,
            'ric': tidm + '.L',
            'instrumentName': 'Gilt ' + tidm,
            'currency': 'GBP',
            'tradingVenue': 'LSE',
            'issuerCode': issuer,
            'searchTag': tags,
            'price': price,
        })
        self.pricing[tidm + '.L'] = pricing or {
            'LAST_CLOSE_LAST_CLOSE_DATE': '99.25 on 01 December 2026',
            'TRDPRC_1': '99.50',
            'BID': '99.40',
            'ASK': '99.60',
            'MID_PRICE': '99.50',
        }

    def post(self, url:str, json:dict, **kwargs) -> types.SimpleNamespace:
        assert url.endswith('/search/v1/query')
        self.searches += 1
        obj:dict
        if json['group']:
            obj = {'Data': [i for i in self.instruments if i['isin'] == json['quickFilterText']]}
        else:
            obj = {
                'Data': self.instruments[json['startRow'] : json['endRow']],
                'rowCount': len(self.instruments),
            }
        return types.SimpleNamespace(ok=True, headers={'Date': _http_date}, json=lambda: obj, raise_for_status=lambda: None)

    def get(self, url:str, params:dict, **kwargs) -> types.SimpleNamespace:
        path = url.removeprefix(lse._api)
        data:dict
        if path == '/rdp/v1/pricing':
            data = self.pricing[params['ric']]
        else:
            found = [i for i in self.instruments if i['tidm'] == params['tidm']]
            if not found:
                return types.SimpleNamespace(ok=False, status_code=404, json=lambda: {'message': 'Not found'})
            instrument, = found
            if path == '/rdp/v1/ric':
                data = {'ric': instrument['ric']}
            else:
                assert path == '/nrdp/v1'
                data = {**instrument, 'isinCode': instrument['isin']}
        return types.SimpleNamespace(ok=True, json=lambda: {'data': data})


@pytest.fixture
def session(monkeypatch) -> FakeSession:
    session = FakeSession()
    monkeypatch.setattr(lse, '_session', session)
    return session


def test_lookup_tidm(session:FakeSession) -> None:
    session.add('GB00BBJNQY21', 'TR68')
    session.add('GB00BLBDX619', 'TR73')
    assert lse.lookup_tidm('GB00BLBDX619') == 'TR73'


def test_get_instrument_data(session:FakeSession) -> None:
    session.add('GB00BBJNQY21', 'TR68')
    data = lse.get_instrument_data('TR68')
    assert data['isin'] == 'GB00BBJNQY21'
    assert data['lastprice'] == 99.5
    assert data['lastclose'] == 99.25
    assert data['lastclosedate'] == '2026-12-01'
    assert data['bid'] == 99.4
    assert data['offer'] == 99.6

    with pytest.raises(ValueError, match='Not found'):
        lse.get_instrument_data('TR73')


def test_get_instrument_data_fallbacks(session:FakeSession) -> None:
    # No trades, and separate last close price and date
    session.add('GB00BBJNQY21', 'TR68', LAST_CLOSE='1,099.25', OFF_CLS_DT='30 November 2026', TRDPRC_1='-')
    data = lse.get_instrument_data('TR68')
    assert data['lastclose'] == 1099.25
    assert data['lastclosedate'] == '2026-11-30'
    assert data['lastprice'] == 1099.25
    assert data['midPrice'] is None

    # Newly issued
    session.add('GB00BLBDX619', 'TR73', LAST_CLOSE=None)
    data = lse.get_instrument_data('TR73')
    assert data['lastclose'] is None
    assert data['lastclosedate'] is None
    assert data['lastprice'] is None


def test_get_latest_gilt_prices(session:FakeSession) -> None:
    # Enough for several pages, none of which should be lost or repeated
    tidms = [f'T{i:03}' for i in range(60)]
    for t in tidms:
        session.add('GB00BBJNQY21', t)
    session.add('GB00BLBDX619', 'NEW', price='-')
    session.add('GB0007980591', 'BP.', issuer='BP')
    session.add('GB0007980591', 'STRP', tags=None)

    dt, content = lse.get_latest_gilt_prices()
    assert session.searches == 3
    assert dt.isoformat() == '2026-12-01T17:00:00+00:00'
    assert [item['tidm'] for item in content] == tidms

    _, content = lse.get_latest_gilt_prices(skip_unpriced=False)
    assert [item['tidm'] for item in content] == tidms + ['NEW']
    assert content[-1]['lastprice'] is None


def test_prices_from_latest(session:FakeSession) -> None:
    session.add('GB00BBJNQY21', 'TR68')
    # Low trading volume
    session.add('GB00BLBDX619', 'TR73', LAST_CLOSE='98.00', OFF_CLS_DT='01 December 2026')
    # Without any price
    session.add('GB00BMGR2791', 'TN24', LAST_CLOSE=None)

    prices = GiltPrices.from_latest()
    assert prices.prices == {'TR68': 99.5, 'TR73': 98.0}
    assert prices.get_prices_date().isoformat() == '2026-12-01T16:45:00+00:00'


def issued_isins() -> list[str]:
    with open(os.path.join(os.path.dirname(lse.__file__), 'dmo_issued.csv'), 'rt') as stream:
        return [entry['ISIN_CODE'] for entry in csv.DictReader(stream)]


@pytest.mark.parametrize('complete', [True, False])
def test_main(session:FakeSession, capsys, complete:bool) -> None:
    # Made up TIDMs, as the newest gilts might not have one yet
    isins = issued_isins()
    for i, isin in enumerate(isins):
        if complete or isin != 'GB00BBJNQY21':
            session.add(isin, f'T{i:03}')
        else:
            # Without a closing price
            session.add(isin, f'T{i:03}', LAST_CLOSE=None)

    with pytest.raises(SystemExit) as excinfo:
        lse.main()
    out, err = capsys.readouterr()
    entries = list(csv.DictReader(io.StringIO(out)))

    if complete:
        assert excinfo.value.code == 0
        assert [entry['isin'] for entry in entries] == isins
        assert entries[0] == {'date': '2026-12-01', 'isin': isins[0], 'tidm': 'T000', 'price': '99.25'}
    else:
        assert excinfo.value.code == 1
        assert 'GB00BBJNQY21' in err
        assert len(entries) == len(isins) - 1


def test_tidm_main(session:FakeSession, monkeypatch, tmp_path) -> None:
    tidm_csv = tmp_path / 'tidm.csv'
    tidm_csv.write_text('GB00BBJNQY21,TR68\n')
    monkeypatch.setattr(tidm, 'data_dir', str(tmp_path))
    monkeypatch.setattr(tidm, 'tidm_csv', str(tidm_csv))

    session.add('GB00BBJNQY21', 'TR68')
    # Newly issued gilts are included, even without price
    session.add('GB0007980591', 'NEW', price=None)
    tidm.main()
    assert tidm_csv.read_text() == 'GB0007980591,NEW\nGB00BBJNQY21,TR68\n'

    # TIDMs aren't expected to change
    session.instruments[0]['tidm'] = 'TR69'
    with pytest.raises(AssertionError):
        tidm.main()
