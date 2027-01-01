"""
Finding a stock's symbol.

Yahoo has a search but no list. The list is that of the United States' exchanges, which Nasdaq
publishes every day for everyone (https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs), with
the symbols turned into Yahoo's notation.
"""
import json
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import urlencode

from pynecore.core.plugin.symbols import NamedSymbol

from .chart import YahooError, read_url
from .symbols import TYPES

#: Nasdaq's own stocks, and those of every other US exchange.
DIRECTORY_URLS = ('https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt',
                  'https://www.nasdaqtrader.com/dynamic/symdir/otherlisted.txt')

SEARCH_URL = 'https://query1.finance.yahoo.com/v1/finance/search'

#: The user is typing: a late answer is of no use.
SEARCH_TIMEOUT_S = 5.0

#: Ends of the names that say nothing.
_COMMON = (' - Common Stock', ' Common Stock')

#: What follows the dot in the directory -> what follows Yahoo's dash: units, warrants, rights.
_SUFFIXES = {'U': 'UN', 'W': 'WT', 'R': 'RI'}


def yahoo_symbol(symbol: str, name: str) -> str:
    """
    A symbol of the US directory in Yahoo's notation.

    MEASURED with Yahoo's charts (2027-01-01): ``BRK.B`` is ``BRK-B``, the preferred stock
    ``ABR$D`` is ``ABR-PD``, and units, warrants and rights have their own endings.

    :param symbol: The directory's symbol
    :param name: The directory's name of it
    :return: Yahoo's symbol
    """
    base, mark, suffix = re.fullmatch(r'([^.$]*)([.$]?)(.*)', symbol).groups()  # type: ignore[union-attr]
    if mark == '$':
        return f'{base}-P{suffix}'
    if not mark:
        return base
    if suffix == 'V' and re.search(r'when[- ]issued', name, re.IGNORECASE):
        return f'{base}-WI'
    return f'{base}-{_SUFFIXES.get(suffix, suffix)}'


def _directory(url: str) -> Iterator[NamedSymbol]:
    """
    :param url: One of :data:`DIRECTORY_URLS`
    :return: Its stocks and ETFs, without the exchanges' test symbols
    :raises YahooError: If the directory cannot be read
    """
    try:
        text = read_url(url, 'The symbol directory of Nasdaq').decode('utf-8', 'replace')
    except HTTPError as e:
        raise YahooError(f"The symbol directory of Nasdaq answered {e.code}", retryable=True) from e
    head, *lines = text.splitlines() or ['']
    columns = head.split('|')
    try:
        name_at, test_at = columns.index('Security Name'), columns.index('Test Issue')
    except ValueError:
        raise YahooError("The symbol directory of Nasdaq has changed. "
                         "The plugin needs an update.") from None
    for line in lines:
        row = line.split('|')
        # The last line is the time the file was made
        if len(row) != len(columns) or row[test_at] != 'N':
            continue
        name = row[name_at].strip()
        symbol = yahoo_symbol(row[0], name)
        for end in _COMMON:
            name = name.removesuffix(end)
        yield NamedSymbol(symbol, name)


def us_symbols() -> list[NamedSymbol]:
    """
    :return: The stocks and ETFs listed in the United States, by symbol
    :raises YahooError: If the directory cannot be read
    """
    with ThreadPoolExecutor(len(DIRECTORY_URLS)) as pool:
        parts = list(pool.map(lambda url: list(_directory(url)), DIRECTORY_URLS))
    return sorted(symbol for part in parts for symbol in part)


def search(text: str) -> list[NamedSymbol]:
    """
    Ask Yahoo's search.

    :param text: A symbol or a part of a company's name
    :return: The stocks and ETFs it finds, with the exchange after the name, in Yahoo's order
    :raises YahooError: If Yahoo cannot be reached or answers with an error
    """
    query = urlencode({'q': text, 'quotesCount': 50, 'newsCount': 0})
    try:
        quotes = json.loads(read_url(f'{SEARCH_URL}?{query}', timeout=SEARCH_TIMEOUT_S))['quotes']
    except HTTPError as e:
        raise YahooError(f"Yahoo's search answered {e.code}", retryable=True) from e
    except (ValueError, KeyError, TypeError) as e:
        raise YahooError("The answer of Yahoo's search has changed") from e
    found = []
    for quote in quotes:
        if quote.get('quoteType') not in TYPES:
            continue
        name = quote.get('longname') or quote.get('shortname') or ''
        exchange = quote.get('exchDisp')
        found.append(NamedSymbol(quote['symbol'], f'{name} ({exchange})'.strip() if exchange else name))
    return found
