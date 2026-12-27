#
# Copyright (c) 2024-2025 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import types

import pytest
import requests

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    pytest.skip("No Streamlit; skipping.", allow_module_level=True)

import streamlit as st

import environ

default_timeout = 30


# Fixed SONIA rate, to avoid accessing Bank of England's website
def fake_get(url, **kwargs):
    assert 'SeriesCodes=IUDSOIA' in url
    return types.SimpleNamespace(raise_for_status=lambda: None, text='DATE,IUDSOIA\n01 Dec 2026,3.7283\n')


@pytest.fixture(scope="function")
def at(request, monkeypatch):
    if request.node.get_closest_marker('live') is None:
        monkeypatch.setattr(requests, 'get', fake_get)
    else:
        # Don't reuse the fake rate
        st.cache_data.clear()
    at = AppTest.from_file("../Home.py", default_timeout=default_timeout)
    at.switch_page('pages/6_Net_Yields.py')
    at.run()
    assert not at.exception
    return at


@pytest.mark.parametrize('response', [
    types.SimpleNamespace(raise_for_status=lambda: None, text='DATE,IUDSOIA\n'),
    types.SimpleNamespace(raise_for_status=lambda: None, text='<html></html>'),
    requests.ConnectionError(),
])
def test_no_sonia_rate(monkeypatch, response):
    def get(url, **kwargs):
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(requests, 'get', get)
    st.cache_data.clear()
    at = AppTest.from_file("../Home.py", default_timeout=default_timeout)
    at.switch_page('pages/6_Net_Yields.py')
    at.run()
    assert not at.exception
    assert not any(at.dataframe[0].value['Instrument'].str.contains('MMF'))
    # Failures should not be cached
    monkeypatch.setattr(requests, 'get', fake_get)
    at.run()
    assert not at.exception
    assert any(at.dataframe[0].value['Instrument'].str.contains('MMF'))


def test_run(at):
    # Ensure no state corruption
    at.run()
    assert not at.exception


@pytest.mark.parametrize("value", ['Conventional', 'Index-linked', 'Both'])
def test_gilts_type(at, value):
    gilts_type = at.radio(key="gilts_type")
    gilts_type.set_value(value)
    at.run()
    assert not at.exception


def test_mortgage(at):
    mortgage_rate = at.number_input(key="mortgage_rate")
    mortgage_rate.set_value(5.0)
    at.run()
    assert not at.exception


@pytest.mark.live
@pytest.mark.skipif(environ.ci, reason="frequent timeouts")
def test_latest_gilt_prices(at):
    at.query_params['latest'] = '1'
    at.run(timeout=60)
    assert not at.exception


def test_implied_inflation(at):
    at.query_params['implied_inflation'] = '1'
    gilts_type = at.radio(key="gilts_type")
    gilts_type.set_value('Both')
    at.run()
    assert not at.exception
