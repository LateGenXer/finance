#
# Copyright (c) 2023-2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import io
import os.path
import socket
import subprocess
import time
import urllib.parse

import pytest
from deployment import get_latest_commit, wait_for_deployment  # type: ignore[import-not-found]
from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

import environ

data_dir = os.path.join(os.path.dirname(__file__), 'data')


@pytest.fixture(scope="session")
def server(production, site):
    if production:
        if urllib.parse.urlsplit(site).hostname.endswith('.streamlit.app'):
            # XXX Avoid the iframe
            site += '/~/+'
        yield site
        return

    host = '127.0.0.1'

    # Let the system pick a free port, so that parallel workers never share a
    # server, which would stop as soon as the worker that started it finished
    with socket.create_server((host, 0)) as sock:
        port = sock.getsockname()[1]

    app = subprocess.Popen([
        'streamlit', 'run',
        '--server.address', host,
        '--server.port', str(port),
        '--server.headless', 'true',
        '--',
        'Home.py'
    ], stdout=subprocess.DEVNULL)

    try:

        # Normally takes under a second, but much longer when the machine is busy
        deadline = time.monotonic() + 30
        while True:
            try:
                socket.create_connection((host, port), timeout=1).close()
                break
            except OSError:
                if app.poll() is not None:
                    raise RuntimeError(f'streamlit exited with status {app.returncode}') from None
                if time.monotonic() >= deadline:
                    raise TimeoutError from None
                time.sleep(0.010)

        yield f'http://{host}:{port}'

    finally:
        app.terminate()
        app.wait()


@pytest.fixture(scope="session")
def driver(show_browser):
    options = Options()
    if not show_browser:
        options.add_argument('--headless=new')  #https://www.selenium.dev/blog/2023/headless-is-going-away/
        options.add_argument('--window-size=1080,1920')
        # https://stackoverflow.com/questions/45631715/downloading-with-chrome-headless-and-selenium/73840130#73840130
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")

    try:
        # https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2204-Readme.md
        executable_dir = os.environ['CHROMEWEBDRIVER']
    except KeyError:
        from webdriver_manager.chrome import ChromeDriverManager
        executable_path = ChromeDriverManager().install()
    else:
        executable_path = os.path.join(executable_dir, "chromedriver")

    service = Service(executable_path=executable_path, log_output="chromedriver.log")

    driver = webdriver.Chrome(service=service, options=options)

    # https://statcounter.com/support/ignore-your-own-visits/
    # https://www.selenium.dev/documentation/webdriver/interactions/cookies/
    driver.get('https://www.statcounter.com/images/404.png')
    driver.add_cookie({
        'name': 'blocking',
        'value': '13036387'
    })

    try:
        yield driver
    finally:
        driver.quit()


# Use the same analytics anonymous ID.
analytics_cookie = {
    'name': 'ajs_anonymous_id',
    'value': 'ac78b155-525b-4578-97f6-58aa2f2bf366'
}


def wait_for_page(driver, timeout=90):
    """Wait for a freshly loaded page to run till the end.

    The first load can be slow on busy CI runners, as nothing is cached yet.
    """
    driver.implicitly_wait(timeout)
    try:
        driver.find_element(By.ID, 'test-marker')
    except NoSuchElementException:
        # Show whether the page was slow or stuck.  Captured by pytest, so it
        # ends up in the CI logs.
        print(f'Page text after {timeout}s:')
        print(driver.execute_script('return document.body.innerText'))
        raise
    finally:
        driver.implicitly_wait(30)


def get_deployed_commit(server, driver):
    """Get the commit which the site runs, or None if it doesn't tell."""
    try:
        # The quickest page to load
        driver.get(server + '/Disclaimer')
        driver.implicitly_wait(60)
        return driver.find_element(By.ID, 'test-marker').get_attribute('data-commit')
    except WebDriverException:
        # Sites can be unavailable while they are updated
        return None
    finally:
        driver.implicitly_wait(30)


@pytest.fixture(scope="session", autouse=True)
def latest_deployment(production, site_branch, server, driver):
    if production:
        wait_for_deployment(lambda: get_deployed_commit(server, driver), lambda: get_latest_commit(site_branch))


def test_deployed_commit(production, server, driver):
    commit = get_deployed_commit(server, driver)
    assert commit is not None
    if not production:
        assert commit == environ.get_commit()


#
# Gilt Ladder Builder
#

@pytest.fixture(scope="function")
def gilt_ladder_page(server, driver):
    driver.get(server + '/Gilt_Ladder')

    driver.add_cookie(analytics_cookie)

    wait_for_page(driver)

    return driver


def test_gilt_ladder_default(gilt_ladder_page):
    driver = gilt_ladder_page

    driver.implicitly_wait(0)
    with pytest.raises(NoSuchElementException):
        driver.find_element(By.XPATH, "//div[@class='stException']")


def test_gilt_ladder_index_linked(gilt_ladder_page):
    driver = gilt_ladder_page

    index_linked = driver.find_element(By.XPATH, "//p[text()='Index-linked']")
    index_linked.click()

    time.sleep(3)

    driver.implicitly_wait(30)
    driver.find_element(By.ID, 'test-marker')

    driver.implicitly_wait(0)
    with pytest.raises(NoSuchElementException):
        driver.find_element(By.XPATH, "//div[@class='stException']")
        driver.save_screenshot('selenium.png')


def test_gilt_ladder_file_upload(gilt_ladder_page):
    driver = gilt_ladder_page

    advanced_tab = driver.find_element(By.XPATH, "//p[text()='Advanced']")
    advanced_tab.click()

    driver.implicitly_wait(30)

    # https://www.selenium.dev/documentation/webdriver/elements/file_upload/
    s = driver.find_element(By.XPATH, "//input[@type='file']")
    s.send_keys(os.path.join(data_dir, 'test_schedule.csv'))

    time.sleep(3)

    driver.find_element(By.ID, 'test-marker')
    driver.implicitly_wait(0)

    with pytest.raises(NoSuchElementException):
        driver.find_element(By.XPATH, "//div[@class='stException']")
        driver.save_screenshot('selenium.png')


#
# Retirement Plan Calculator
#

@pytest.fixture(scope="function")
def rtp_page(server, driver):
    driver.get(server + '/Retirement_Tax_Planner')

    driver.add_cookie(analytics_cookie)

    wait_for_page(driver)

    return driver


def test_rtp_default(production, rtp_page):
    driver = rtp_page

    driver.implicitly_wait(0)
    with pytest.raises(NoSuchElementException):
        driver.find_element(By.XPATH, "//div[@class='stException']")

    driver.implicitly_wait(30)

    # https://www.selenium.dev/documentation/webdriver/elements/file_upload/
    s = driver.find_element(By.XPATH, "//input[@type='file']")
    s.send_keys(os.path.join(data_dir, 'rtp-params-default.json'))

    time.sleep(3)

    driver.find_element(By.ID, 'test-marker')
    driver.implicitly_wait(0)

    with pytest.raises(NoSuchElementException):
        driver.find_element(By.XPATH, "//div[@class='stException']")
        driver.save_screenshot('selenium.png')


#
# Capital Gains Calculator
#

@pytest.fixture(scope="function")
def cgtcalc_page(server, driver):
    driver.get(server + '/CGT_Calculator')

    driver.add_cookie(analytics_cookie)

    wait_for_page(driver)

    return driver


def test_cgtcalc_default(production, cgtcalc_page):
    driver = cgtcalc_page

    driver.implicitly_wait(0)
    with pytest.raises(NoSuchElementException):
        driver.find_element(By.XPATH, "//div[@class='stException']")

    driver.implicitly_wait(30)

    filename = os.path.join(data_dir, 'cgtcalc', 'jameshay-example.tsv')
    with open(filename, 'rt') as stream:
        transactions = stream.read()
    textarea = driver.find_element(By.XPATH, "//textarea")
    textarea.send_keys(transactions.replace('\t', ' '))

    actions = ActionChains(driver)
    actions.move_to_element(textarea)
    actions.key_down(Keys.CONTROL)
    actions.send_keys(Keys.ENTER)
    actions.key_up(Keys.CONTROL)
    actions.perform()

    time.sleep(3)

    iframe = driver.find_element(By.XPATH, "//iframe")
    srcdoc = iframe.get_attribute('srcdoc')

    if not production:
        from cgtcalc import Calculator
        from report import HtmlReport

        calculator = Calculator()
        with open(filename, 'rt') as stream:
            calculator.parse(stream)
        result = calculator.calculate()
        expected_html = io.StringIO()
        report = HtmlReport(expected_html)
        result.write(report)

        assert srcdoc == expected_html.getvalue()
