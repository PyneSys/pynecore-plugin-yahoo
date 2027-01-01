"""The provider: symbol details, windows of a download, and the events it hands over."""
import logging
from datetime import UTC, date, datetime, time, timedelta

import pytest

from pynecore.core.corporate_events import Dividend, Split
from pynecore_yahoo import Yahoo, YahooError
from pynecore_yahoo import provider as provider_module
from pynecore_yahoo.chart import Chart
from pynecore_yahoo.symbols import listing_of

from .yahoo_answers import FakeYahoo, answer, epoch

NOW = '2026-12-31T12:00'


@pytest.fixture
def serve(monkeypatch):
    """Answer every request with ``reply`` and stop the clock at ``now``."""

    def start(reply, now: str = NOW) -> FakeYahoo:
        yahoo = FakeYahoo(reply)
        monkeypatch.setattr('pynecore_yahoo.chart.urlopen', yahoo)
        monkeypatch.setattr(provider_module.clock, 'time', lambda: float(epoch(now)))
        return yahoo

    return start


def _download(symbol: str, timeframe: str, start: datetime, end: datetime) -> list:
    provider = Yahoo(symbol=symbol, timeframe=timeframe)
    saved: list = []
    provider.save_ohlcv_data = saved.extend
    provider.download_ohlcv(start, end)
    return saved


@pytest.mark.parametrize('symbol, meta, expected', [
    ('AAPL', {}, ('NASDAQ', 'AAPL', 'USD', 'stock')),
    ('BRK-B', {'exchangeName': 'NYQ'}, ('NYSE', 'BRK.B', 'USD', 'stock')),
    ('SPY', {'exchangeName': 'PCX', 'instrumentType': 'ETF'}, ('AMEX', 'SPY', 'USD', 'fund')),
    ('VOD.L', {'exchangeName': 'LSE', 'currency': 'GBp'}, ('LSE', 'VOD', 'GBX', 'stock')),
    ('VOLV-B.ST', {'exchangeName': 'STO', 'currency': 'SEK'}, ('OMXSTO', 'VOLV_B', 'SEK', 'stock')),
    ('0700.HK', {'exchangeName': 'HKG', 'currency': 'HKD'}, ('HKEX', '700', 'HKD', 'stock')),
    ('ABC.XX', {'exchangeName': 'XXX'}, ('XXX', 'ABC', 'USD', 'stock')),
])
def __test_a_symbol_gets_its_tradingview_name__(symbol, meta, expected):
    assert listing_of(Chart(symbol, '1d', answer(**meta))) == expected


def __test_a_symbol_in_lower_case_gets_yahoo_s_spelling__():
    assert listing_of(Chart('brk-b', '1d', answer(exchangeName='NYQ', symbol='BRK-B'))).ticker == 'BRK.B'


def __test_only_stocks_and_funds_are_served__():
    with pytest.raises(YahooError, match='CRYPTOCURRENCY'):
        listing_of(Chart('BTC-USD', '1d', answer(instrumentType='CRYPTOCURRENCY')))


def __test_an_unknown_timeframe_lists_the_known_ones__():
    with pytest.raises(YahooError, match='1, 5, 15, 30, 60, 1D'):
        Yahoo.to_exchange_timeframe('240')


def __test_symbol_info_of_a_us_stock__(serve):
    serve(lambda query: answer(sessions=[
        ('2026-12-23T09:30', '2026-12-23T16:00'), ('2026-12-24T09:30', '2026-12-24T13:00'),
        ('2026-12-28T09:30', '2026-12-28T16:00')]))
    info = Yahoo(symbol='AAPL', timeframe='1D').update_symbol_info()
    assert (info.prefix, info.ticker, info.type, info.timezone) == ('NASDAQ', 'AAPL', 'stock', 'America/New_York')
    assert (info.mintick, info.pricescale) == (0.01, 100)
    assert [(row.day, row.start, row.end) for row in info.opening_hours] == [
        (day, time(9, 30), time(16)) for day in (0, 2, 3)]


def __test_the_price_step_elsewhere_is_measured_from_the_closes__(serve):
    def reply(query):
        if query['interval'] == '60m':
            return answer(sessions=[('2026-12-30T09:00', '2026-12-30T17:30')], exchangeName='GER',
                          exchangeTimezoneName='Europe/Berlin', currency='EUR')
        return answer([('2026-12-29T09:00', 2, 3, 1, 2.5, 1), ('2026-12-30T09:00', 2, 3, 1, 2.125, 1)],
                      exchangeName='GER', exchangeTimezoneName='Europe/Berlin', currency='EUR')

    serve(reply)
    assert Yahoo(symbol='SAP.DE', timeframe='1D').update_symbol_info().pricescale == 1000


def __test_the_day_that_is_still_open_is_not_stored__(serve):
    rows = [('2026-12-30T09:30', 10, 12, 9, 11, 100), ('2026-12-31T09:30', 11, 13, 10, 12, 50)]
    window = datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 2, tzinfo=UTC)
    serve(lambda query: answer(rows))
    assert [bar.close for bar in _download('AAPL', '1D', *window)] == [11]
    serve(lambda query: answer(rows), now='2026-12-31T16:19')
    assert [bar.close for bar in _download('AAPL', '1D', *window)] == [11]
    serve(lambda query: answer(rows), now='2026-12-31T16:20')
    assert [bar.close for bar in _download('AAPL', '1D', *window)] == [11, 12]


def __test_the_last_hour_of_a_day_ends_with_the_session__(serve):
    # The bar of 15:30 is half an hour long
    rows = [('2026-12-31T14:30', 10, 12, 9, 11, 100), ('2026-12-31T15:30', 11, 13, 10, 12, 50)]
    sessions = [('2026-12-31T09:30', '2026-12-31T16:00')]
    serve(lambda query: answer(rows, sessions=sessions), now='2026-12-31T16:20')
    bars = _download('AAPL', '60', datetime(2026, 12, 31, tzinfo=UTC), datetime(2027, 1, 2, tzinfo=UTC))
    assert [bar.close for bar in bars] == [11, 12]


def __test_one_minute_bars_are_asked_by_the_week_without_repeats__(serve):
    def reply(_):
        return answer([('2026-12-21T10:00', 10, 12, 9, 11, 100), ('2026-12-28T10:00', 11, 13, 10, 12, 50)],
                      sessions=[('2026-12-21T09:30', '2026-12-21T16:00'), ('2026-12-28T09:30', '2026-12-28T16:00')])

    yahoo = serve(reply)
    end = datetime.fromtimestamp(epoch(NOW), UTC)
    bars = _download('AAPL', '1', end - timedelta(days=17), end)
    spans = [(int(query['period1']), int(query['period2'])) for query in yahoo.requests]
    assert [(stop - start) / 86_400 for start, stop in spans] == [7, 7, 3]
    assert [stop for _, stop in spans[:-1]] == [start for start, _ in spans[1:]]
    assert [bar.close for bar in bars] == [11, 12]


def __test_a_start_before_yahoo_s_history_is_cut_and_logged__(serve, caplog):
    yahoo = serve(lambda query: answer(sessions=[('2026-12-30T09:30', '2026-12-30T16:00')]))
    with caplog.at_level(logging.WARNING):
        _download('AAPL', '60', datetime(2010, 1, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC))
    assert int(yahoo.requests[0]['period1']) == epoch(NOW) - 729 * 86_400
    assert 'last 729 days only' in caplog.text


def __test_events_are_handed_over_under_the_tradingview_name__(serve):
    yahoo = serve(lambda query: answer(dividends=[('2020-08-07', 0.205)], splits=[('2020-08-31', 4, 1)]))
    events = Yahoo.fetch_corporate_events('AAPL', None)
    assert (events.ticker, events.timezone, events.currency) == ('NASDAQ:AAPL', 'America/New_York', 'USD')
    assert events.open == time(9, 30)
    assert events.events == {'dividends': [Dividend(date(2020, 8, 7), gross=0.82)],
                             'splits': [Split(date(2020, 8, 31), 4, 1)]}
    assert yahoo.requests[0]['period1'] == '0'
