#
# Copyright (c) 2024 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


from __future__ import annotations

import math
import typing
from collections.abc import Iterable
from typing import Any, Literal

import streamlit as st

import environ
from data.rpi import RPI

if typing.TYPE_CHECKING:
    # Slow to import, and not needed by all pages
    import pandas as pd

    from data.boe import Curve
    from gilts.gilts import Gilt, GiltPrices, Issued


# https://docs.streamlit.io/library/api-reference/utilities/st.set_page_config
def set_page_config(
    page_title:str,
    page_icon:str=":material/savings:",
    layout:Literal["centered", "wide"]="centered",
    initial_sidebar_state:Literal["auto", "expanded", "collapsed"]="auto",
) -> None:
    st.set_page_config(
        page_title=page_title,
        page_icon=page_icon,
        layout=layout,
        initial_sidebar_state=initial_sidebar_state,
        menu_items={
            "Get help": "https://github.com/LateGenXer/finance/discussions",
            "Report a bug": "https://github.com/LateGenXer/finance/issues",
            "About": """LateGenXer's financial tools.

https://lategenxer.streamlit.app/

https://github.com/LateGenXer/finance

Copyright (c) 2024 LateGenXer.
""",
        }
    )


def analytics_html() -> None:
    # An invisible test marker, used when testing with Selenium to ensure a page ran till the end
    # and, on the live site, which commit it's running
    st.html(f'<span id="test-marker" data-commit="{environ.get_commit()}" style="display:none"></span>')

    # Use https://statcounter.com/ to understand which of the calculators are being
    # used, and therefore worthy of further attention.
    html = (
        '<script type="text/javascript">'
        'var sc_project=13036387; '
        'var sc_invisible=1; '
        'var sc_security="3699fd22"; '
        '</script>'
        '<script type="text/javascript" src="https://www.statcounter.com/counter/counter.js" async></script>'
        '<noscript>'
        '<div class="statcounter">'
        '<a title="Statcounter" href="https://statcounter.com/" target="_blank">'
        '<img class="statcounter" src="https://c.statcounter.com/13036387/0/3699fd22/1/" alt="Statcounter" referrerPolicy="no-referrer-when-downgrade">'
        '</a>'
        '</div>'
        '</noscript>'
        if environ.production else
        '<div class="statcounter">'
        '</div>'
    )

    st.html(html, unsafe_allow_javascript=True)


@st.cache_data(ttl=1*60*60, show_spinner='Getting latest RPI data...')
def get_latest_rpi() -> RPI:
    return RPI()


def rpi_hash(rpi_series:RPI) -> int:
    assert rpi_series.ref_year == RPI.ref_year
    return hash(tuple(rpi_series.series))


@st.cache_data(ttl=30*60, hash_funcs={RPI: rpi_hash}, show_spinner='Getting issued gilts...')
def get_issued_gilts(rpi_series:RPI) -> Issued:
    from gilts.gilts import Issued
    return Issued(rpi_series=rpi_series)


@st.cache_data(ttl=30*60, show_spinner='Getting latest gilt close prices...')
def get_latest_gilt_close_prices() -> GiltPrices:
    from gilts.gilts import GiltPrices
    return GiltPrices.from_last_close()


@st.cache_data(ttl=5*60, show_spinner='Getting latest gilt offer prices...')
def get_latest_gilt_offer_prices() -> GiltPrices:
    from gilts.gilts import GiltPrices
    return GiltPrices.from_latest(kind='offer')


def warn_unpriced_gilts(gilts:Iterable[Gilt], prices:GiltPrices) -> None:
    '''Warn about gilts that are left out for lack of a price.'''
    unpriced = [g for g in gilts if prices.lookup(g.isin) is None]
    if not unpriced:
        return
    msg = 'The following gilts are not included, as there is no price for them yet (newly issued gilts only get a closing price at the end of the next business day):'
    for g in unpriced:
        msg += f'\n- {g.name} ({g.isin})'
    st.warning(msg, icon="⚠️")


def plot_yield_curve(df:pd.DataFrame, yTitle:str, ySeries:str='Yield', cSeries:str='TIDM', ois:Curve|None=None) -> None:
    import altair as alt

    xAxisValues = [0, 1, 2, 3, 5, 10, 15, 30, 50]

    maxMaturity = math.ceil(df['Maturity'].max())
    for v in xAxisValues[1:]:
        xDomainMax = v
        if v >= maxMaturity:
            break

    xAxisValues = [v for v in xAxisValues if v <= xDomainMax]

    xScale = alt.Scale(zero=True, domain=[0, xDomainMax])
    xAxis = alt.Axis(format=".2~f", values=xAxisValues, title="Maturity (years)")
    yDomainMin = min(math.floor(df[ySeries].min()), 0)
    yDomainMax = math.ceil(df[ySeries].max() + 0.25)
    yScale = alt.Scale(zero=True, domain=[yDomainMin, yDomainMax])
    yAxis = alt.Axis(format=".2~f", values=list(range(yDomainMin, yDomainMax + 1)), title=yTitle)

    chart:Any = (
        alt.Chart(df)
        .mark_point()
        .encode(
            alt.X("Maturity:Q", scale=xScale, axis=xAxis),
            alt.Y(ySeries + ":Q", scale=yScale, axis=yAxis),
            alt.Color(cSeries + ":N", legend=None),
        )
    )
    if ois is not None:
        import pandas as pd
        df = pd.DataFrame({'x': ois.xp, 'y': ois.yp * 100.0})
        chart = chart + (
            alt.Chart(df)
            .mark_line(strokeDash=[12, 4], size=1, tooltip='Overnight Index Swaps (OIS) curve', clip=True)
            .encode(
                x=alt.X("x", scale=xScale, axis=xAxis),
                y=alt.Y("y", scale=yScale, axis=yAxis),
                color=alt.value("#333333")
            )
        )
    st.altair_chart(chart, width='stretch')
