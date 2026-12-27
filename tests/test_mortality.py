#
# Copyright (c) 2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import sys

import numpy as np
import pytest
from pytest import approx

from data import mortality


@pytest.mark.parametrize('gender', ['male', 'female'])
@pytest.mark.parametrize('basis', ['period', 'cohort'])
def test_get_ons_table(basis:str, gender:str) -> None:
    table = mortality.get_ons_table(basis, gender)
    assert isinstance(table, mortality.Table)


@pytest.mark.parametrize('edition', mortality.cmi_editions, ids=lambda edition: str(edition.min_year))
def test_parse_cmi_table(edition:mortality.CmiEdition) -> None:
    array = edition.parse()
    assert array.shape == (edition.max_age - edition.min_age + 1, edition.max_year - edition.min_year + 1)


def test_get_cmi_table() -> None:
    table = mortality.get_cmi_table()
    assert isinstance(table, mortality.Table)


@pytest.fixture(scope='module')
def cmi_table() -> mortality.Table:
    return mortality.get_cmi_table()


def test_mortality_max_age(cmi_table:mortality.Table) -> None:
    assert cmi_table.mortality(2024, 999) == 1.0


def test_mortality_max_year(cmi_table:mortality.Table) -> None:
    assert cmi_table.mortality(9999, 60) == cmi_table.mortality(cmi_table.max_year, 60)


def test_life_expectancy(cmi_table:mortality.Table) -> None:
    mp = mortality.get_ons_table('period', 'male')
    fp = mortality.get_ons_table('period', 'female')

    mc = mortality.get_ons_table('cohort', 'male')
    fc = mortality.get_ons_table('cohort', 'female')
    uc = cmi_table

    year = 2024
    age = 65

    le_mp = mp.life_expectancy(year, 65)
    assert age + le_mp == approx(85, abs=2)

    le_fp = fp.life_expectancy(year, 65)
    assert le_mp < le_fp

    le_mc = mc.life_expectancy(year, 65)
    le_fc = fc.life_expectancy(year, 65)
    le_uc = uc.life_expectancy(year, 65)

    assert le_mc > le_mp
    assert le_fc > le_fp

    assert le_mc < le_fc

    assert le_mc < le_uc
    assert le_fc < le_uc


def test_main(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(sys, 'argv', ['mortality.py', str(tmp_path)])
    mortality.main()
    for edition in mortality.cmi_editions:
        array = np.load(tmp_path / edition.npy)
        assert array.shape == (edition.max_age - edition.min_age + 1, edition.max_year - edition.min_year + 1)


# Published life expectancies for the same projection
# https://www.ons.gov.uk/file?uri=/peoplepopulationandcommunity/birthsdeathsandmarriages/lifeexpectancies/datasets/expectationoflifeprincipalprojectionenglandandwales/2020based/ewppp20ex.xlsx
#
# ONS uses rates past the age of 100 and the year of 2070, which it does not
# publish, hence the tolerance.
@pytest.mark.parametrize('basis,gender,age,expected', [
    ('period', 'male',    0, 80.4),
    ('period', 'male',   65, 19.3),
    ('period', 'male',   80,  8.8),
    ('period', 'female',  0, 83.8),
    ('period', 'female', 65, 21.6),
    ('period', 'female', 80, 10.0),
    ('cohort', 'male',   40, 44.8),
    ('cohort', 'male',   65, 20.3),
    ('cohort', 'male',   80,  9.0),
    ('cohort', 'female', 40, 47.8),
    ('cohort', 'female', 65, 22.7),
    ('cohort', 'female', 80, 10.3),
])
def test_life_expectancy_ons(basis:str, gender:str, age:int, expected:float) -> None:
    table = mortality.get_ons_table(basis, gender)
    assert table.life_expectancy(2026, age) == approx(expected, abs=0.35)
