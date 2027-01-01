"""The list of US stocks and Yahoo's search."""
import io
import json
from urllib.error import HTTPError, URLError

import pytest

from pynecore.core.plugin.symbols import NamedSymbol
from pynecore_yahoo import Yahoo, YahooError

NASDAQ = """\
Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares
AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N
ZAZZT|Tick Pilot Test Stock Class A Common Stock|G|Y|N|100|N|N
File Creation Time: 0101202708:01|||||||
"""

OTHERS = """\
ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
KBR.V|KBR, Inc. Common Stock When-Issued|N|KBRw|N|100|N|KBR#
MKC.V|McCormick & Company, Incorporated Common Stock|N|MKC.V|N|100|N|MKC.V
BRK.B|Berkshire Hathaway Inc. Common Stock|N|BRK.B|N|100|N|BRK.B
ABR$D|Arbor Realty Trust Preferred Series D|N|ABRpD|N|100|N|ABR-D
DCOM$|Dime Preferred|N|DCOMp|N|100|N|DCOM-
PORT.U|Port Units|N|PORT.U|N|100|N|PORT=
PORT.W|Port Warrants|N|PORT.WS|N|100|N|PORT+
SOUL.R|Soul Rights|N|SOULr|N|100|N|SOUL^
File Creation Time: 0101202708:01|||||||
"""


@pytest.fixture
def web(monkeypatch):
    """Answer the requests with a text or an error by the end of the address' path."""

    def start(**pages) -> list[str]:
        asked: list[str] = []

        def urlopen(request, timeout):
            asked.append(request.full_url)
            page = pages[request.full_url.split('?')[0].rsplit('/', 1)[1].removesuffix('.txt')]
            if isinstance(page, Exception):
                raise page
            return io.BytesIO(page.encode())

        monkeypatch.setattr('pynecore_yahoo.chart.urlopen', urlopen)
        return asked

    return start


def __test_us_stocks_are_listed_in_yahoo_s_notation__(web):
    web(nasdaqlisted=NASDAQ, otherlisted=OTHERS)
    listed = Yahoo.list_symbols(None)
    assert [symbol.id for symbol in listed] == [
        'AAPL', 'ABR-PD', 'BRK-B', 'DCOM-P', 'KBR-WI', 'MKC-V', 'PORT-UN', 'PORT-WT', 'SOUL-RI']
    assert listed[0].name == 'Apple Inc.' and listed[2].name == 'Berkshire Hathaway Inc.'
    assert Yahoo(symbol=None).get_list_of_symbols() == [symbol.id for symbol in listed]


@pytest.mark.parametrize('page, message', [
    (HTTPError('', 503, '', None, None), 'answered 503'),  # type: ignore[arg-type]
    (URLError('no route'), 'The symbol directory of Nasdaq cannot be reached'),
    ('<html>Sorry</html>', 'has changed'),
    ('', 'has changed'),
])
def __test_an_unreadable_list_is_an_error__(web, page, message):
    web(nasdaqlisted=NASDAQ, otherlisted=page)
    with pytest.raises(YahooError, match=message):
        Yahoo.list_symbols(None)


def __test_the_search_keeps_stocks_and_funds__(web):
    asked = web(search=json.dumps({'quotes': [
        {'symbol': 'IBIT', 'quoteType': 'ETF', 'exchDisp': 'NASDAQ', 'shortname': 'iShares Bitcoin Trust ETF'},
        {'symbol': 'BTC-USD', 'quoteType': 'CRYPTOCURRENCY', 'exchDisp': 'CCC', 'longname': 'Bitcoin USD'},
        {'symbol': 'BTCC-U.TO', 'quoteType': 'EQUITY', 'longname': 'Purpose Bitcoin ETF', 'shortname': 'PURPOSE'},
        {'symbol': 'X.L', 'quoteType': 'EQUITY', 'exchDisp': 'London'}, {'name': 'no symbol'}]}))
    assert Yahoo.search_symbols('bit coin&', None) == [
        NamedSymbol('IBIT', 'iShares Bitcoin Trust ETF (NASDAQ)'), NamedSymbol('BTCC-U.TO', 'Purpose Bitcoin ETF'),
        NamedSymbol('X.L', '(London)')]
    assert 'q=bit+coin%26&' in asked[0]


@pytest.mark.parametrize('page, message', [
    (HTTPError('', 429, '', None, None), 'answered 429'),  # type: ignore[arg-type]
    ('{}', 'has changed'), ('<html>', 'has changed')])
def __test_a_failed_search_is_an_error__(web, page, message):
    web(search=page)
    with pytest.raises(YahooError, match=message):
        Yahoo.search_symbols('apple', None)
