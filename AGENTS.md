# AGENTS.md

Guidance for coding agents working in this repository.

UK personal finance tools, with a Streamlit front-end served from the `main`
branch at https://lategenxer.streamlit.app/.  **Pushing to `main` deploys to
production.**

## Commands

```shell
# Setup
uv sync

# Run the app locally
uv run streamlit run Home.py

# Run all tests, in parallel
uv run pytest -n auto

# Run a single test file, or a single test
uv run pytest tests/test_cgtcalc.py
uv run pytest tests/test_cgtcalc.py::test_main

# Lint and type check, like CI
uv run pre-commit run --all-files

# Coverage
uv run pytest -n auto --cov=. && uv run coverage html
```

System dependencies: `fonts-noto-mono` (PDF reports), and for the full test
suite `coinor-cbc`, `tidy` and Google Chrome.

## Layout

- `Home.py` and `pages/`: Streamlit entry point and one file per tool
- `common.py`: page configuration, cached data loaders, yield curve plotting
- `environ.py`: environment flags and version

Tools:

- `gilts/gilts.py`: gilt cash flows, prices and yields
- `gilts/ladder.py`: gilt ladder builder, using linear programming
- `rtp/model.py`: Retirement Tax Planner model, using linear programming.  Its
  UI is `pages/2_Retirement_Tax_Planner.py`; `rtp/app.py` is just a redirect
  for the old site.  See `rtp/CONTRIBUTING.md` for how the problem is set up
- `cgtcalc.py`: Capital Gains Tax calculator, implementing HMRC share matching
  rules.  See `cgtcalc.md` for the input format
- `cgtcalculator2cgtcalc.py`: input format converter
- `eri.py`: Excess Reportable Income calculator.  See `eri.md`
- `accrued_income.py`, `annuities.py`, `nsandi_premium_bonds.py`

Shared:

- `tax/`: tax rules by country; `uk.py` has the rates, thresholds and `TaxYear`
- `data/`: fetching and parsing of external data (LSE and Tradeweb prices, DMO
  gilts in issue, ONS RPI, BoE yield curves, ONS and CMI mortality, HMRC
  exchange rates)
- `lp/`: small linear programming layer; `PULP=1` uses PuLP instead
- `report.py`: text, HTML and PDF report writers
- `download.py`: cached HTTP downloads
- `ukcalendar.py`, `xirr.py`: business days and date arithmetic; XIRR/XNPV

## Tests

- `tests/test_*.py` mirror the module names.
- Tests marked `live` query third-party services (LSE, HMRC, etc.), so their
  failures may not be caused by your change.  CI only runs them on schedule; skip
  them with `-m 'not live'`.  Unmarked tests fail if they access such services.
- `tests/data/cgtcalc`, `tests/data/accrued_income` and `tests/data/gilt_ladder`
  hold inputs with expected results.  A missing result is generated on the first
  run: check it by hand, and commit it together with the input.  It fails on CI.
- Test command line scripts by calling their `main()`, not in a subprocess, which
  is slower and escapes the check for access to third-party services.
- Don't regenerate expected results just to make a test pass.
- `test_selenium.py` drives the app with Chrome.  `--show-browser` shows it, and
  `--production` waits for the live site to run the latest commit of `main`, then
  tests it.  `--site` and `--branch` test another deployment.

## Conventions

- Every source file starts with a copyright and SPDX license header.
- Single-quoted strings are preferred.  Don't reformat existing code.
- Add type annotations to new code.
- Use `Decimal`, not `float`, for money in `cgtcalc.py`, `accrued_income.py` and
  `eri.py`.
- Imports are relative to the repository root, e.g., `from data.rpi import RPI`.
- When changing tax rules, link the GOV.UK or HMRC source in a comment.

## Don't edit

- `uv.lock` is written by `uv`: change `pyproject.toml` and run `uv lock`.
- `data/dmo_issued.csv` and `data/tidm.csv` are updated automatically by the
  `update-data` workflow.
