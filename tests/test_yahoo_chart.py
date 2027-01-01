"""What the plugin reads out of an answer of the chart endpoint, and the errors it turns it into."""
import io
import logging
import struct
from datetime import date, time
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest

from pynecore_yahoo.chart import Chart, YahooError, fetch_chart, real_price

from .yahoo_answers import answer, epoch


@pytest.mark.parametrize('price', [337.33, 0.0001, 1.005, 273.05, 54321.5, 7.0])
def __test_a_single_precision_price_gets_its_decimals_back__(price):
    sent = struct.unpack('f', struct.pack('f', price))[0]
    assert real_price(sent) == price


def __test_a_double_precision_price_keeps_six_decimals__():
    assert real_price(0.12345678) == 0.123457


def __test_the_row_of_the_last_trade_is_no_daily_bar__():
    bars = Chart('AAPL', '1d', answer([
        ('2026-12-30T09:30', 10, 12, 9, 11, 100),
        ('2026-12-31T09:30', 11, 13, 10, 12, 200),
        ('2026-12-31T16:00:01', 11, 13, 10, 12, 200),
    ])).bars()
    assert [bar.timestamp for bar in bars] == [epoch('2026-12-30T09:30') * 1000,
                                               epoch('2026-12-31T09:30') * 1000]
    assert (bars[1].open, bars[1].high, bars[1].low, bars[1].close, bars[1].volume) == (11, 13, 10, 12, 200)


def __test_an_intraday_row_outside_the_day_s_session_is_no_bar__():
    bars = Chart('AAPL', '60m', answer(
        [('2026-12-24T12:30', 10, 12, 9, 11, 100),
         ('2026-12-24T13:00', 11, 11, 11, 11, 0),
         ('2026-12-28T13:30', 10, 12, 9, 11, 100)],
        sessions=[('2026-12-24T09:30', '2026-12-24T13:00'), ('2026-12-28T09:30', '2026-12-28T16:00')],
    )).bars()
    assert [bar.timestamp for bar in bars] == [epoch('2026-12-24T12:30') * 1000,
                                               epoch('2026-12-28T13:30') * 1000]


def __test_a_row_without_prices_is_left_out__():
    bars = Chart('AAPL', '1d', answer([
        ('2026-12-30T09:30', None, None, None, None, None),
        ('2026-12-31T09:30', 11, 13, 10, 12, None),
    ])).bars()
    assert [(bar.close, bar.volume) for bar in bars] == [(12, 0)]


def __test_a_bar_that_contradicts_itself_is_widened_or_left_out__(caplog):
    with caplog.at_level(logging.WARNING):
        bars = Chart('SAP.DE', '1d', answer([
            ('2001-01-02T09:00', 15, 12, 9, 11, 100),
            ('2001-01-03T09:00', 10, 12, 9, 8, 100),
            ('2001-01-04T09:00', 15, 12, 9, 11, 0),
        ], exchangeTimezoneName='Europe/Berlin')).bars()
    assert [(bar.open, bar.high, bar.low, bar.close) for bar in bars] == [(15, 15, 9, 11), (10, 12, 8, 8)]
    assert 'SAP.DE has 3 bars' in caplog.text


def __test_a_shortened_day_does_not_change_the_usual_session__():
    chart = Chart('AAPL', '60m', answer(sessions=[
        ('2026-12-22T09:30', '2026-12-22T16:00'), ('2026-12-23T09:30', '2026-12-23T16:00'),
        ('2026-12-24T09:30', '2026-12-24T13:00')]))
    assert chart.usual_session() == (time(9, 30), time(16))


def __test_events_carry_the_exchange_s_date_in_order__():
    chart = Chart('7203.T', '1d', answer(
        dividends=[('2026-09-29', 45.0), ('2026-03-30', 50.0)], splits=[('2021-09-29', 5, 1)],
        exchangeTimezoneName='Asia/Tokyo'))
    assert chart.dividends() == [(date(2026, 3, 30), 50.0), (date(2026, 9, 29), 45.0)]
    assert chart.splits() == [(date(2021, 9, 29), 5.0, 1.0)]


@pytest.mark.parametrize('payload', [{}, {'chart': {'result': []}}, {'chart': {'result': [{'meta': {}}]}}, []])
def __test_an_answer_of_another_shape_asks_for_an_update__(payload):
    with pytest.raises(YahooError, match='needs an update'):
        Chart('AAPL', '1d', payload)


@pytest.mark.parametrize('code, body, message, retryable', [
    (404, b'', 'no symbol NOPE', False),
    (429, b'Too Many Requests', 'try again later', True),
    (422, b'{"chart": {"error": {"description": "1m data not available"}}}', '1m data not available', False),
    (503, b'<html>', 'answered 503', True),
])
def __test_a_refused_request_tells_why__(monkeypatch, code, body, message, retryable):
    def refuse(request, **_):
        raise HTTPError(request.full_url, code, '', Message(), io.BytesIO(body))

    monkeypatch.setattr('pynecore_yahoo.chart.urlopen', refuse)
    with pytest.raises(YahooError, match=message) as caught:
        fetch_chart('NOPE', '1d', range='1mo')
    assert caught.value.retryable is retryable


def __test_a_lost_connection_can_be_retried__(monkeypatch):
    def fail(*_, **__):
        raise URLError('no route')

    monkeypatch.setattr('pynecore_yahoo.chart.urlopen', fail)
    with pytest.raises(YahooError, match='cannot be reached') as caught:
        fetch_chart('AAPL', '1d')
    assert caught.value.retryable


def __test_an_answer_that_is_not_json_can_be_retried__(monkeypatch):
    monkeypatch.setattr('pynecore_yahoo.chart.urlopen', lambda *_, **__: io.BytesIO(b'<html>'))
    with pytest.raises(YahooError, match='not JSON') as caught:
        fetch_chart('AAPL', '1d')
    assert caught.value.retryable
