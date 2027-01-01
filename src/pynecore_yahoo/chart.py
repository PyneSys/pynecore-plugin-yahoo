"""
Yahoo Finance's chart endpoint: bars, symbol details, dividends and splits in one answer.

The endpoint is not a documented API. It is what the charts of finance.yahoo.com load, it needs
no key, and it can change without notice: every surprise in an answer is an error here, never a
guess.
"""
import json
import logging
import struct
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, time
from functools import cached_property
from http.client import HTTPException
from math import isfinite
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from pynecore.core.plugin import ProviderError
from pynecore.types.ohlcv import OHLCV

logger = logging.getLogger(__name__)

CHART_URL = 'https://query1.finance.yahoo.com/v8/finance/chart/'

#: Yahoo's interval of daily bars.
DAILY = '1d'

TIMEOUT_S = 20.0

#: Yahoo turns a client without a browser-like name away.
USER_AGENT = 'Mozilla/5.0'


class YahooError(ProviderError):
    """
    Yahoo gave no usable answer.

    :ivar retryable: The same request may succeed later
    """

    def __init__(self, message: str, *, retryable: bool = False):
        """
        :param message: What happened, for the user
        :param retryable: Whether the same request may succeed later
        """
        super().__init__(message)
        self.retryable = retryable


def real_price(value: float) -> float:
    """
    The price Yahoo's number stands for.

    Yahoo sends single precision numbers written out in double: 337.33 arrives as
    337.3299865722656. The shortest decimal with the same single precision value is the price.

    :param value: The number in the answer
    :return: The price
    """
    single = struct.unpack('f', struct.pack('f', value))[0]
    if single != value:
        # Computed by Yahoo in double precision
        return round(value, 6)
    for digits in range(1, 10):
        short = float(f'{value:.{digits}g}')
        if struct.unpack('f', struct.pack('f', short))[0] == single:
            return short
    return value


class Chart:
    """
    One answer of the chart endpoint.

    :ivar symbol: The requested symbol
    :ivar intraday: The bars are shorter than a day
    :ivar meta: The symbol's details
    :ivar timezone: The exchange's timezone
    """

    def __init__(self, symbol: str, interval: str, payload: Any) -> None:
        """
        :param symbol: The requested symbol
        :param interval: The requested interval
        :param payload: The parsed answer
        :raises YahooError: If the answer has no chart in it
        """
        self.symbol = symbol
        self.intraday = interval != DAILY
        try:
            self._result: Mapping[str, Any] = payload['chart']['result'][0]
            self.meta: Mapping[str, Any] = self._result['meta']
            self.timezone = ZoneInfo(self.meta['exchangeTimezoneName'])
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise YahooError(f"Yahoo's answer for {symbol} has changed: {type(e).__name__} {e}. "
                             f"The plugin needs an update.") from e

    def local(self, timestamp: float) -> datetime:
        """
        :param timestamp: Epoch seconds
        :return: The moment in the exchange's timezone
        """
        return datetime.fromtimestamp(timestamp, self.timezone)

    @cached_property
    def sessions(self) -> dict[date, tuple[int, int]]:
        """Open and close of the regular session of every trading day of an intraday answer, in
        epoch seconds. Shortened days have their own close."""
        periods = self.meta.get('tradingPeriods')
        if not isinstance(periods, list):
            return {}
        spans = [span for day in periods for span in day]
        return {self.local(span['start']).date(): (span['start'], span['end']) for span in spans}

    def usual_session(self) -> tuple[time, time]:
        """
        The regular session of an ordinary day.

        ``currentTradingPeriod`` would tell the last day's, which a holiday may have shortened.

        :return: The most frequent open and close of an intraday answer, exchange time
        :raises YahooError: If the answer has no trading day
        """
        hours = Counter((self.local(start).time(), self.local(end).time())
                        for start, end in self.sessions.values())
        if not hours:
            raise YahooError(f"Yahoo has no trading hours for {self.symbol}")
        return hours.most_common(1)[0][0]

    def bars(self) -> list[OHLCV]:
        """
        The bars that have prices, oldest first.

        An answer ends with a row of the last trade at the moment it was made, which is no
        bar: it repeats the last day of a daily chart, and stands at or after the close of an
        intraday one.

        Some old bars of exchanges outside the United States contradict themselves: the open or
        the close is outside the range. The range is widened to it, and such a bar without
        volume, a day nobody traded on, is left out. The log tells how many there were.

        :return: The bars, stamped with their open time
        """
        stamps = self._result.get('timestamp') or []
        quotes = self._result['indicators']['quote'][0]
        bars: list[OHLCV] = []
        last_day: date | None = None
        contradicting = 0
        for i, stamp in enumerate(stamps):
            day = self.local(stamp).date()
            if self.intraday:
                session = self.sessions.get(day)
                if session is None or not session[0] <= stamp < session[1]:
                    continue
            elif day == last_day:
                continue
            last_day = day
            row = [quotes[name][i] for name in ('open', 'high', 'low', 'close')]
            if any(price is None or not isfinite(price) for price in row):
                continue
            opened, high, low, close = (real_price(price) for price in row)
            volume = float(quotes['volume'][i] or 0)
            top, bottom = max(opened, high, low, close), min(opened, high, low, close)
            if high != top or low != bottom:
                contradicting += 1
                if not volume:
                    continue
            bars.append(OHLCV(stamp * 1000, opened, top, bottom, close, volume))
        if contradicting:
            logger.warning("Yahoo's data of %s has %d bars with an open or a close outside their "
                           "range: the range was widened, those without volume were left out",
                           self.symbol, contradicting)
        return bars

    def dividends(self) -> list[tuple[date, float]]:
        """:return: Ex-date and adjusted amount of every dividend, oldest first"""
        return sorted((self.local(row['date']).date(), float(row['amount']))
                      for row in self._events('dividends'))

    def splits(self) -> list[tuple[date, float, float]]:
        """:return: Day, numerator and denominator of every split and spin-off, oldest first"""
        return sorted((self.local(row['date']).date(), float(row['numerator']),
                       float(row['denominator'])) for row in self._events('splits'))

    def _events(self, kind: str) -> list[Mapping[str, Any]]:
        """
        :param kind: ``dividends`` or ``splits``
        :return: The rows of the answer
        """
        return list((self._result.get('events') or {}).get(kind, {}).values())


def read_url(url: str, source: str = 'Yahoo', timeout: float = TIMEOUT_S) -> bytes:
    """
    Download a page.

    :param url: The address
    :param source: Whose page it is, for the error
    :param timeout: Seconds to wait for the server
    :return: The answer's body
    :raises HTTPError: If the server answers with an error
    :raises YahooError: If the server cannot be reached
    """
    try:
        with urlopen(Request(url, headers={'User-Agent': USER_AGENT}), timeout=timeout) as answer:
            return answer.read()
    except HTTPError:
        raise
    except (URLError, HTTPException, TimeoutError, ConnectionError) as e:
        raise YahooError(f"{source} cannot be reached: {e}", retryable=True) from e


def fetch_chart(symbol: str, interval: str, **params: str | int) -> Chart:
    """
    Ask the chart endpoint.

    :param symbol: Yahoo's symbol (``"AAPL"``, ``"SAP.DE"``)
    :param interval: Yahoo's interval (``"1d"``, ``"60m"``)
    :param params: The window (``range`` or ``period1`` and ``period2``) and ``events``
    :return: The answer
    :raises YahooError: If Yahoo cannot be reached or has no such symbol
    """
    url = f"{CHART_URL}{quote(symbol, safe='')}?{urlencode({'interval': interval, **params})}"
    try:
        payload = json.loads(read_url(url))
    except HTTPError as e:
        raise _http_error(symbol, e.code, e.read()) from e
    except ValueError as e:
        raise YahooError(f"Yahoo's answer for {symbol} is not JSON", retryable=True) from e
    return Chart(symbol, interval, payload)


def _http_error(symbol: str, code: int, body: bytes) -> YahooError:
    """
    :param symbol: The requested symbol
    :param code: HTTP status
    :param body: The answer's body
    :return: The error for the user
    """
    if code == 404:
        return YahooError(f"Yahoo has no symbol {symbol}")
    if code == 429:
        return YahooError("Yahoo refuses more requests for now, try again later", retryable=True)
    try:
        why = json.loads(body)['chart']['error']['description']
    except (ValueError, KeyError, TypeError):
        why = ''
    return YahooError(f"Yahoo answered {code} for {symbol}{f': {why}' if why else ''}",
                      retryable=code >= 500)
