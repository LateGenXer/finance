#
# Copyright (c) 2026 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import subprocess
import time
from collections.abc import Callable

import deployment  # type: ignore[import-not-found]
import pytest


class Clock:
    now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds:float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch:pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(time, 'sleep', clock.sleep)
    return clock


def sequence(*values:str|None) -> Callable[[], str|None]:
    """Return each value in turn, then keep returning the last."""
    remaining = list(values)
    return lambda: remaining.pop(0) if len(remaining) > 1 else remaining[0]


@pytest.mark.parametrize('deployed,latest,elapsed', [
    pytest.param(['new'], ['new'], 10, id='up to date'),
    pytest.param(['old', None, 'new'], ['new'], 40, id='late update'),
    pytest.param(['old', 'new', 'newer'], ['new', 'newer'], 40, id='pushed meanwhile'),
    pytest.param(['new'], [None, 'new'], 25, id='GitHub unavailable'),
])
def test_wait_for_deployment(clock:Clock, deployed:list[str|None], latest:list[str|None], elapsed:float) -> None:
    deployment.wait_for_deployment(sequence(*deployed), sequence(*latest))
    assert clock.now == elapsed


@pytest.mark.parametrize('deployed,latest', [
    ('old', 'new'),
    (None, 'new'),
    (None, None),
])
def test_wait_for_deployment_timeout(clock:Clock, deployed:str|None, latest:str|None) -> None:
    with pytest.raises(TimeoutError, match=f'still runs {deployed} after 600s, expected {latest}'):
        deployment.wait_for_deployment(sequence(deployed), sequence(latest))
    assert clock.now == 600


def test_get_latest_commit(monkeypatch:pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, 'check_output', lambda *args, **kwargs: '0123abcd\trefs/heads/main\n')
    assert deployment.get_latest_commit('main') == '0123abcd'

    monkeypatch.setattr(subprocess, 'check_output', lambda *args, **kwargs: '')
    assert deployment.get_latest_commit('missing') is None

    def fail(*args:object, **kwargs:object) -> str:
        raise subprocess.CalledProcessError(128, 'git')
    monkeypatch.setattr(subprocess, 'check_output', fail)
    assert deployment.get_latest_commit('main') is None
