#
# Copyright (c) 2024-2025 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#


import datetime
import io
import os.path
import warnings
from typing import TextIO

import streamlit as st

import common
from cgtcalc import Calculator, InputError
from report import HtmlReport, PdfReport, Report, TextReport
from tax.uk import TaxYear

common.set_page_config(
    page_title="CGT Calculator",
    layout="wide",
)


st.title('Capital Gains Calculator')


st.markdown('''This is a UK Capital Gains calculator.
Please read more [here](https://github.com/LateGenXer/finance/blob/main/cgtcalc.md).
''')


#
# Parameters
#

with st.sidebar:
    st.header("Parameters")

    _, current_tax_year_end = TaxYear.from_date(datetime.date.today())

    options = ['All']
    for y in range(current_tax_year_end, 2008, -1):
        options.append(f'{y - 1}/{y}')
    tax_year = st.selectbox('Tax year', options, key="tax_year")

    rounding = st.checkbox("Rounding", value=True, key="rounding", help="Round to whole pounds.")

    format_ = st.selectbox('Format', ['HTML', 'Text', 'PDF'], key='format')

#
# Inputs
#

st.html("<style>textarea { font-family: monospace !important; font-size: 14px !important; }</style>")

placeholder_filename = os.path.join(os.path.dirname(__file__), '..', 'tests', 'data', 'cgtcalc', '2024-2025.tsv')
with open(placeholder_filename, 'rt') as f:
    placeholder = f.read()
transactions = st.text_area(
    label="Transactions",
    key='transactions',
    height = 14*20,
    placeholder=placeholder,
    help='[Format specification](https://github.com/LateGenXer/finance/blob/main/cgtcalc.md#format)'
)


#
# Calculation
#

stream:TextIO
stream = io.StringIO(transactions or placeholder)

calculator = Calculator(rounding=rounding)
input_error:InputError|None = None
with warnings.catch_warnings(record=True) as caught_warnings:
    warnings.simplefilter("always")
    try:
        calculator.parse(stream)
        result = calculator.calculate()
    except InputError as e:
        input_error = e
    for warning in caught_warnings:
        st.warning(warning.message, icon="⚠️")

if input_error is not None:
    st.error('Please correct the following in the transactions:', icon="🚨")
    # Not Markdown, as it quotes the input
    st.code(str(input_error), language=None, wrap_lines=True)
    common.analytics_html()
    st.stop()

if tax_year != 'All':
    result.filter_tax_year(TaxYear.from_string(tax_year))

report:Report
with st.container(border=True):
    if format_ == 'HTML':
        html = io.StringIO()
        report = HtmlReport(html)
        result.write(report)
        st.iframe(html.getvalue(), height=768)
    elif format_ == 'Text':
        text = io.StringIO()
        report = TextReport(text)
        result.write(report)
        st.markdown('```\n' + text.getvalue() + '```\n')
    else:
        assert format_ == 'PDF'
        buffer = io.BytesIO()
        report = PdfReport(buffer)
        result.write(report)

        timestamp = datetime.datetime.now(datetime.UTC).isoformat(sep='-', timespec='seconds')
        st.download_button("Download PDF", buffer.getvalue(), file_name=f"cgtcalc-{timestamp}.pdf", mime="application/pdf", help="Download PDF report.", width='stretch')


        # https://discuss.streamlit.io/t/rendering-pdf-on-ui/13505
        # b64 = base64.b64encode(buffer.getvalue()).decode('ASCII')
        #h = f'<embed class="pdfobject" type="application/pdf" title="Embedded PDF" src="data:application/pdf;base64,{b64}" style="overflow:auto; width:100%; height:768px;" />'
        #st.markdown(h, unsafe_allow_html=True)

        h = report.as_html()
        st.iframe(h, height=768)


common.analytics_html()
