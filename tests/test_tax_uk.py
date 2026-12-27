#
# Copyright (c) 2023 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import typing
from contextlib import nullcontext

import pytest

from tax.uk import (
    IncomeTaxThresholds,
    TaxYear,
    cgt_allowance,
    cgt_rates,
    nmpa,
    state_pension_age,
    tax,
)

income_tax_threshold_20 = IncomeTaxThresholds.income_tax_threshold_20
income_tax_threshold_40 = IncomeTaxThresholds.income_tax_threshold_40
income_tax_threshold_45 = IncomeTaxThresholds.income_tax_threshold_45
pa_limit = IncomeTaxThresholds.pa_limit
marriage_allowance = IncomeTaxThresholds.marriage_allowance


basic_rate_allowance  = income_tax_threshold_40 - income_tax_threshold_20
higher_rate_allowance = income_tax_threshold_45 - income_tax_threshold_40

cgt_rate_basic, cgt_rate_higher = cgt_rates


# income, income_tax, cg, cgt, ma
combined_test_cases = [
    (0, 0, 0, 0, 0),
    (0, 0, cgt_allowance, 0, 0),
    (0, 0, cgt_allowance + 1, cgt_rate_basic, 0),
    (0, 0, cgt_allowance + basic_rate_allowance, basic_rate_allowance*cgt_rate_basic, 0),
    (0, 0, cgt_allowance + basic_rate_allowance + 1, basic_rate_allowance*cgt_rate_basic + cgt_rate_higher, 0),
    (0, 0, cgt_allowance + income_tax_threshold_40, basic_rate_allowance*cgt_rate_basic + (income_tax_threshold_40 - basic_rate_allowance)*cgt_rate_higher, 0),
    (0, 0, cgt_allowance + income_tax_threshold_40 + 1, basic_rate_allowance*cgt_rate_basic + (income_tax_threshold_40 + 1 - basic_rate_allowance)*cgt_rate_higher, 0),
    (1, 0, 0, 0, 0),
    (income_tax_threshold_20, 0, 0, 0, 0),
    (income_tax_threshold_20, marriage_allowance*0.20, 0, 0, -marriage_allowance),
    (income_tax_threshold_20, 0, cgt_allowance, 0, 0),
    (income_tax_threshold_20, 0, cgt_allowance + basic_rate_allowance, basic_rate_allowance*cgt_rate_basic, 0),
    (income_tax_threshold_20, 0, cgt_allowance + basic_rate_allowance + 1, basic_rate_allowance*cgt_rate_basic + cgt_rate_higher, 0),
    (income_tax_threshold_20 + 1, 0.20, 0, 0, 0),
    (income_tax_threshold_20 + marriage_allowance, 0, 0, 0, marriage_allowance),
    (income_tax_threshold_40, basic_rate_allowance*0.20, 0, 0, 0),
    (income_tax_threshold_40, (basic_rate_allowance - marriage_allowance)*0.20, 0, 0, marriage_allowance),
    (income_tax_threshold_40, basic_rate_allowance*0.20, cgt_allowance, 0, 0),
    (income_tax_threshold_40, basic_rate_allowance*0.20, cgt_allowance + 1, cgt_rate_higher, 0),
    (income_tax_threshold_40 + 1, basic_rate_allowance*0.20 + 0.40, 0, 0, 0),
    (pa_limit, basic_rate_allowance*0.20 + (pa_limit - income_tax_threshold_40) * 0.40, 0, 0, 0),
    (pa_limit, basic_rate_allowance*0.20 + (pa_limit - income_tax_threshold_40) * 0.40, cgt_allowance, 0, 0),
    (pa_limit, basic_rate_allowance*0.20 + (pa_limit - income_tax_threshold_40) * 0.40, cgt_allowance + 1, cgt_rate_higher, 0),
    (pa_limit + 1, basic_rate_allowance*0.20 + (pa_limit - income_tax_threshold_40) * 0.40 + 0.40*1.5, 0, 0, 0),
    (income_tax_threshold_45, basic_rate_allowance*0.20 + (income_tax_threshold_45 - basic_rate_allowance) * 0.40, 0, 0, 0),
    (income_tax_threshold_45, basic_rate_allowance*0.20 + (income_tax_threshold_45 - basic_rate_allowance) * 0.40, cgt_allowance, 0, 0),
    (income_tax_threshold_45, basic_rate_allowance*0.20 + (income_tax_threshold_45 - basic_rate_allowance) * 0.40, cgt_allowance + 1, cgt_rate_higher, 0),
    (income_tax_threshold_45 + 1, basic_rate_allowance*0.20 + (income_tax_threshold_45 - basic_rate_allowance) * 0.40 + 0.45, 0, 0, 0),
]


@pytest.mark.parametrize("income,income_tax,cg,cgt,ma", combined_test_cases)
def test_tax(income:int, cg:int, income_tax:float, cgt:float, ma:int) -> None:
    itt = IncomeTaxThresholds()
    income_tax_, cgt_ = tax(itt, income, cg, marriage_allowance=ma)
    assert income_tax_ == pytest.approx(income_tax, abs=1e-2)
    assert cgt_ == pytest.approx(cgt, abs=1e-2)


str_to_tax_year_params = [
    ("2023/2024", nullcontext(TaxYear(2023, 2024))),
    ("2023/24",   nullcontext(TaxYear(2023, 2024))),
    ("23/2024",   nullcontext(TaxYear(2023, 2024))),
    ("23/24",     nullcontext(TaxYear(2023, 2024))),
    ("2024",      nullcontext(TaxYear(2023, 2024))),
    ("24",        nullcontext(TaxYear(2023, 2024))),
    ("00",        nullcontext(TaxYear(1999, 2000))),
    ("0",         pytest.raises(ValueError)),
    ("10000",     pytest.raises(ValueError)),
    ("XX/YY",     pytest.raises(ValueError)),
    ("YY",        pytest.raises(ValueError)),
    ("2023/2025", pytest.raises(ValueError)),
]

@pytest.mark.parametrize("s,eyc", [pytest.param(s, eyc, id=s) for s, eyc in str_to_tax_year_params])
def test_str_to_tax_year(s:str, eyc:typing.ContextManager) -> None:
    with eyc as ey:
        assert TaxYear.from_string(s) == ey


@pytest.mark.parametrize("dob,age", [
    (1955, 66),
    (1960, 66),
    (1961, 67),
    (1962, 67),
    (1977, 67),
    (1978, 68),
    (1990, 68),
])
def test_state_pension_age(dob:int, age:int) -> None:
    assert state_pension_age(dob) == age


@pytest.mark.parametrize("dob,age", [
    (1960, 55),
    (1971, 55),
    (1972, 57),
    (1973, 57),
    (1986, 57),
    (1987, 58),
    (2000, 58),
])
def test_nmpa(dob:int, age:int) -> None:
    assert nmpa(dob) == age
