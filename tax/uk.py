"""UK tax constants and functions."""


import dataclasses
import datetime
import typing


@dataclasses.dataclass
class IncomeTaxThresholds:
    # https://www.gov.uk/government/publications/rates-and-allowances-income-tax/income-tax-rates-and-allowances-current-and-past
    income_tax_threshold_20:int =  12570
    income_tax_threshold_40:int =  50270
    pa_limit               :int = 100000
    income_tax_threshold_45:int = pa_limit + 2*income_tax_threshold_20 # 2023/2024

    # https://www.gov.uk/marriage-allowance
    marriage_allowance     :int = 1260

assert IncomeTaxThresholds.income_tax_threshold_45 == 125140


# https://www.gov.uk/capital-gains-tax/allowances
# https://www.gov.uk/government/publications/reducing-the-annual-exempt-amount-for-capital-gains-tax
cgt_allowance = 3000 # 2026/2027
cgt_rates = [0.18, 0.24]


# https://www.gov.uk/new-state-pension/what-youll-get
# https://www.gov.uk/government/publications/benefit-and-pension-rates-2026-to-2027/proposed-benefit-and-pension-rates-2026-to-2027#state-pension
weeks_per_year = 365.25/7
state_pension_full = 241.30 * weeks_per_year


# https://www.gov.uk/government/publications/increasing-normal-minimum-pension-age/increasing-normal-minimum-pension-age
# https://adviser.royallondon.com/technical-central/pensions/benefit-options/increase-in-normal-minimum-pension-age-in-2028/
#
# NMPA rises from 55 to 57 on 6 April 2028:
# - those born before 6 April 1971 turn 57 before then, so are unaffected;
# - those born 6 April 1971 - 5 April 1973 may access their pensions from 55
#   until 6 April 2028, but then lose access until 57 (except for pensions
#   already in payment);
# - those born after 5 April 1973 can only access their pensions from 57.
#
# Only the year of birth is known, so assume a mid-year birthday (1 June).
# Those born in 1971 then only lose access between 6 April and 1 June 2028,
# so treat them as unaffected.  A single age can't model the access window of
# those born in 1972, so conservatively return 57 for them.
#
# Protected pension ages are not modelled.
def nmpa(dob:int) -> int:
    if dob < 1972:
        return 55
    elif dob < 1987:
        return 57
    else:
        # XXX: Not set in stone; assumes NMPA stays 10 years below state
        # pension age, rising to 58 in 2044.
        return 58


# https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/310231/spa-timetable.pdf
#
# State pension age is:
# - 66 for those born before 6 April 1960;
# - 66 years and 1-11 months for those born 6 April 1960 - 5 March 1961;
# - 67 for those born 6 March 1961 - 5 April 1977;
# - 67 years and 1-11 months for those born 6 April 1977 - 5 April 1978;
# - 68 for those born after 5 April 1978.
#
# Only the year of birth is known, so assume a mid-year birthday (1 June), and
# return the age in whose year the state pension starts.  E.g., for those
# born 1 June 1960 it starts in August 2026, aged 66 and 2 months.
def state_pension_age(dob:int) -> int:
    if dob < 1961:
        return 66
    elif dob < 1978:
        return 67
    else:
        return 68


# https://www.gov.uk/government/publications/rates-and-allowances-pension-schemes/pension-schemes-rates
uiaa     =  3600     # Unearned income annual allowance
aa       = 60000
mpaa     = 10000

# https://www.gov.uk/tax-on-your-private-pension/lump-sum-allowance
lsa = 268275

isa_allowance = 20000


def _split(allowance:float|int, income:float|int) -> tuple[float|int, float|int, float|int]:
    used = min(allowance, income)
    allowance -= used
    income -= used
    return allowance, income, used


def tax(itt:IncomeTaxThresholds, income:float|int, capital_gains:float|int = 0, marriage_allowance:float|int = 0) -> tuple[float, float]:

    assert itt.income_tax_threshold_45 >= itt.pa_limit + 2*itt.income_tax_threshold_20

    # https://www.gov.uk/income-tax-rates/income-over-100000
    personal_allowance   :float = max(itt.income_tax_threshold_20 + marriage_allowance - max(income - itt.pa_limit, 0)*0.5, 0)
    basic_rate_allowance :float = itt.income_tax_threshold_40 - itt.income_tax_threshold_20
    higher_rate_allowance:float = itt.income_tax_threshold_45 - personal_allowance - basic_rate_allowance

    personal_allowance,    income,                 _                  = _split(personal_allowance,    income)
    basic_rate_allowance,  income,                 basic_rate_income  = _split(basic_rate_allowance,  income)
    higher_rate_allowance, additional_rate_income, higher_rate_income = _split(higher_rate_allowance, income)

    income_tax  = basic_rate_income      * 0.20
    income_tax += higher_rate_income     * 0.40
    income_tax += additional_rate_income * 0.45

    if False:
        print("PA", personal_allowance)
        print("20", basic_rate_income      * 0.20)
        print("40", higher_rate_income     * 0.40)
        print("45", additional_rate_income * 0.45)

    # Unused personal allowance can't be set against gains; only the unused
    # basic rate band determines the lower CGT rate.
    _, capital_gains, _                                    = _split(cgt_allowance,        capital_gains)
    _, higher_rate_capital_gains, basic_rate_capital_gains = _split(basic_rate_allowance, capital_gains)

    capital_gains_tax  = basic_rate_capital_gains  * cgt_rates[0]
    capital_gains_tax += higher_rate_capital_gains * cgt_rates[1]

    return income_tax, capital_gains_tax


class TaxYear(typing.NamedTuple):

    year1: int
    year2: int

    def __str__(self) -> str:
        return f'{self.year1}/{self.year2}'

    def start_date(self) -> datetime.date:
        return datetime.date(self.year1, 4, 6)

    def end_date(self) -> datetime.date:
        return datetime.date(self.year2, 4, 5)

    @classmethod
    def from_date(cls, date:datetime.date) -> 'TaxYear':
        if date < date.replace(date.year, 4, 6):
            year1, year2 = date.year - 1, date.year
        else:
            year1, year2 = date.year, date.year + 1
        return cls(year1, year2)

    @staticmethod
    def _str_to_year(s:str) -> int:
        assert isinstance(s, str)
        if not s.isdigit():
            raise ValueError(s)
        y = int(s)
        if len(s) == 2 and s.isdigit():
            y += 2000
        if y < datetime.MINYEAR or y > datetime.MAXYEAR:
            raise ValueError(f'{s} out of range')
        return y

    @classmethod
    def from_string(cls, s:str) -> 'TaxYear':
        try:
            s1, s2 = s.split('/', maxsplit=1)
        except ValueError:
            y2 = cls._str_to_year(s)
            y1 = y2 - 1
        else:
            y1 = cls._str_to_year(s1)
            y2 = cls._str_to_year(s2)
            if y1 + 1 != y2:
                raise ValueError(f'{s1} and {s2} are not consecutive years')
        return cls(y1, y2)


