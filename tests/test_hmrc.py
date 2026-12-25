#
# Copyright (c) 2023 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import types

import pytest

import data.hmrc

from decimal import Decimal


@pytest.mark.live
@pytest.mark.parametrize("year,month,currency,rate", [
    (2021, 1, 'EUR', Decimal('1.1075')),
    (2024, 8, 'USD', Decimal('1.3033')),
])
def test_exchange_rates(year:int, month:int, currency:str, rate:Decimal) -> None:
    rates = data.hmrc.exchange_rates(year, month)
    assert rates[currency] == rate


@pytest.mark.live
@pytest.mark.parametrize("currency", [
    'EUR',
    'JPY',
    'USD',
])
def test_exchange_rate(currency:str) -> None:
    rate = data.hmrc.exchange_rate(currency)
    assert rate > Decimal(0)


@pytest.mark.live
def test_current_exchange_rates() -> None:
    rates = data.hmrc.current_exchange_rates()
    assert {'EUR', 'JPY', 'USD'} <= rates.keys()

    # Filtering by currency, from any iterable
    filtered = data.hmrc.current_exchange_rates(currency for currency in ['EUR', 'JPY'])
    assert filtered == {'EUR': rates['EUR'], 'JPY': rates['JPY']}

    assert data.hmrc.current_exchange_rates([]) == {}

    with pytest.raises(KeyError):
        data.hmrc.current_exchange_rates(['XXX'])

    # Filtering must not modify the cached rates
    assert data.hmrc.current_exchange_rates() == rates
    assert len(rates) > 2


def test_exchange_rates_fake(monkeypatch) -> None:
    urls = []

    def get(url:str, **kwargs) -> types.SimpleNamespace:
        urls.append(url)
        return types.SimpleNamespace(ok=True, content=b'''<?xml version="1.0" encoding="UTF-8"?>
<exchangeRateMonthList Period="01/Aug/2024 to 31/Aug/2024">
  <exchangeRate>
    <countryName>Eurozone</countryName>
    <currencyCode>EUR</currencyCode>
    <rateNew>1.1882</rateNew>
  </exchangeRate>
  <exchangeRate>
    <countryName>USA</countryName>
    <currencyCode>USD</currencyCode>
    <rateNew>1.3033</rateNew>
  </exchangeRate>
</exchangeRateMonthList>''')

    monkeypatch.setattr(data.hmrc, '_session', types.SimpleNamespace(get=get))
    # Bypass the cache, so that fake rates don't leak into other tests
    monkeypatch.setattr(data.hmrc, 'exchange_rates', data.hmrc.exchange_rates.__wrapped__)

    assert data.hmrc.exchange_rates(2024, 8) == {'EUR': Decimal('1.1882'), 'USD': Decimal('1.3033')}
    assert urls[0].endswith('/monthly_xml_2024-8.xml')

    assert data.hmrc.exchange_rate('USD') == Decimal('1.3033')
    assert data.hmrc.current_exchange_rates(['EUR']) == {'EUR': Decimal('1.1882')}
