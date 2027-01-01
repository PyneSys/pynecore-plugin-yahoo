"""Answers in the shape of Yahoo's chart endpoint, built by hand."""
import io
import json
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request
from zoneinfo import ZoneInfo

Row = tuple[str, float | None, float | None, float | None, float | None, float | None]


def epoch(text: str, zone: str = 'America/New_York') -> int:
    """Epoch seconds of a local time of the exchange."""
    return int(datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(zone)).timestamp())


def answer(rows: Sequence[Row] = (), *, sessions: Sequence[tuple[str, str]] = (),
           current: tuple[str, str] = ('2026-12-31T09:30', '2026-12-31T16:00'),
           dividends: Sequence[tuple[str, float]] = (),
           splits: Sequence[tuple[str, float, float]] = (), **meta: Any) -> dict[str, Any]:
    """
    :param rows: Local time, open, high, low, close, volume
    :param sessions: Local open and close of every trading day of an intraday answer
    :param current: Local open and close of the last trading day
    :param dividends: Local date and amount
    :param splits: Local date, numerator and denominator
    :param meta: What differs from a NASDAQ stock
    """
    details = {'exchangeTimezoneName': 'America/New_York', 'exchangeName': 'NMS', 'currency': 'USD',
               'instrumentType': 'EQUITY', 'regularMarketPrice': 273.05, 'longName': 'Apple Inc.'} | meta
    zone = details['exchangeTimezoneName']

    def span(bounds: tuple[str, str]) -> dict[str, int]:
        return {'start': epoch(bounds[0], zone), 'end': epoch(bounds[1], zone)}

    details['currentTradingPeriod'] = {'regular': span(current)}
    if sessions:
        details['tradingPeriods'] = [[span(bounds)] for bounds in sessions]
    columns = {name: [row[i] for row in rows]
               for i, name in enumerate(('open', 'high', 'low', 'close', 'volume'), 1)}
    events = {
        'dividends': {day: {'date': epoch(f'{day}T09:30', zone), 'amount': amount}
                      for day, amount in dividends},
        'splits': {day: {'date': epoch(f'{day}T09:30', zone), 'numerator': up, 'denominator': down}
                   for day, up, down in splits},
    }
    return {'chart': {'result': [{'meta': details, 'timestamp': [epoch(row[0], zone) for row in rows],
                                  'indicators': {'quote': [columns]}, 'events': events}],
                      'error': None}}


class FakeYahoo:
    """
    Stands in for ``urlopen`` and keeps the parameters of every request.

    :ivar requests: The query of each request, with the symbol under ``symbol``
    """

    def __init__(self, reply: Callable[[dict[str, str]], dict[str, Any]]) -> None:
        self.requests: list[dict[str, str]] = []
        self._reply = reply

    def __call__(self, request: Request, timeout: float) -> io.BytesIO:
        url = urlsplit(request.full_url)
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        query['symbol'] = url.path.rsplit('/', 1)[1]
        self.requests.append(query)
        return io.BytesIO(json.dumps(self._reply(query)).encode())
