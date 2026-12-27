#
# Copyright (c) 2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import datetime
from collections.abc import Callable

from data import mortality

type Escalation = Callable[[int], float]


cur_year = datetime.datetime.now(datetime.UTC).year


def escalation_level(years:int) -> float:
    return 1.0


def escalation_fixed(rate:float) -> Escalation:
    def escalation(years:int) -> float:
        return float((1.0 + rate) ** years)
    return escalation


def escalation_deferred(delay:int) -> Callable[[Escalation], Escalation]:
    def decorate(fn:Escalation) -> Escalation:
        def escalation(years:int) -> float:
            return 0.0 if years < delay else fn(years - delay)
        return escalation
    return decorate


# https://en.wikipedia.org/wiki/Actuarial_present_value
def present_value(cur_age:int, yield_curve:Callable[[float], float], table:mortality.Table, escalation:Escalation=escalation_level) -> float:
    yob = cur_year - cur_age

    ages = list(range(cur_age, 121))

    p = 1.0
    pv = 0.0
    for age in ages:
        years = age - cur_age
        index = float(years)
        index = max(index,  0.5)
        index = min(index, 40.0)
        pay = escalation(years)
        rate = yield_curve(index)
        if False:
            print(f'{years:2d}  {rate:6.2%}  {p:7.2%}')
        pv += pay * p * (1.0 + rate)**-years
        qx = table.mortality(yob + age, age)
        p *= 1.0 - qx
    assert p == 0.0

    return pv


def annuity_rate(cur_age:int, yield_curve:Callable[[float], float], table:mortality.Table) -> float:
    pv = present_value(cur_age, yield_curve, table)
    ar = 1.0/pv
    return ar
