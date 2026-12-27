#
# Copyright (c) 2026 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#

"""Wait for a site to run the latest commit of its branch."""


import subprocess
import time
from collections.abc import Callable

repository_url = 'https://github.com/LateGenXer/finance.git'


def get_latest_commit(branch:str) -> str|None:
    """Get the latest commit of a branch on GitHub, or None if unavailable."""
    try:
        output = subprocess.check_output(['git', 'ls-remote', repository_url, f'refs/heads/{branch}'], text=True, timeout=30)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    return output.split()[0] if output else None


def wait_for_deployment(
    get_deployed:Callable[[], str|None],
    get_latest:Callable[[], str|None],
    timeout:float=600,
    interval:float=15,
    settle:float=10,
) -> None:
    """Wait until the deployed commit is the latest.

    The latest is looked up every time, as there can be another push meanwhile.
    """
    deadline = time.monotonic() + timeout
    while True:
        latest = get_latest()
        deployed = get_deployed()
        print(f'Site runs {deployed}, latest is {latest}')
        if deployed is not None and deployed == latest:
            break
        if time.monotonic() >= deadline:
            raise TimeoutError(f'the site still runs {deployed} after {timeout}s, expected {latest}')
        time.sleep(interval)

    # The site's files are up to date, but give time for Streamlit to reload them
    time.sleep(settle)
