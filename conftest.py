#
# Copyright (c) 2023 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import os
import socket
import urllib.parse

import pytest

import environ

pytest.register_assert_rewrite("gilts")


# Hosts that any test can access.  Tests that access others must be marked as
# live, so that their outages don't fail the CI of unrelated changes.
_allowed_hosts = {
    None,
    '127.0.0.1',
    '::1',
    'localhost',
    # Data cached by .github/workflows/gh-pages.yml
    urllib.parse.urlsplit(environ.pages_url).hostname,
    # Immutable mortality spreadsheets, cached by .github/workflows/test.yml
    'web.archive.org',
    'www.ons.gov.uk',
    # Chrome driver, see tests/test_selenium.py
    'googlechromelabs.github.io',
    'storage.googleapis.com',
    # See tests/test_download.py
    'httpbun.com',
    urllib.parse.urlsplit(os.environ.get('HTTPBUN', '')).hostname,
}

_live = False

_getaddrinfo = socket.getaddrinfo


def _guarded_getaddrinfo(host, *args, **kwargs):
    if isinstance(host, bytes):
        host = host.decode('ascii')
    if not _live and host not in _allowed_hosts:
        raise RuntimeError(f'access to {host} from a test not marked as live')
    return _getaddrinfo(host, *args, **kwargs)


def pytest_configure(config):
    socket.getaddrinfo = _guarded_getaddrinfo


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    global _live
    _live = item.get_closest_marker('live') is not None


def pytest_addoption(parser):
    parser.addoption("--show-browser", action="store_true", default=False, help="Show browser")
    parser.addoption("--show-plots", action="store_true", default=False, help="Show plots")
    parser.addoption("--production", action="store_true", help="Test the live site, once it runs the latest commit")
    parser.addoption("--site", default="https://lategenxer.streamlit.app", help="Site to test with --production")
    parser.addoption("--branch", default="main", help="Branch which the site runs")


@pytest.fixture(scope="session")
def show_browser(request):
    return request.config.getoption("--show-browser")


@pytest.fixture(scope="session")
def show_plots(request):
    return request.config.getoption("--show-plots")


@pytest.fixture(scope="session")
def production(request):
    return request.config.getoption("--production")


@pytest.fixture(scope="session")
def site(request):
    return request.config.getoption("--site").rstrip('/')


@pytest.fixture(scope="session")
def site_branch(request):
    return request.config.getoption("--branch")
