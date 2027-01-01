"""
The Yahoo provider: stock and ETF bars, dividends and splits.
"""
import logging
import time as clock
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, time

from pynecore.core.corporate_events import CorporateEvents
from pynecore.core.plugin import ProviderPlugin, override
from pynecore.core.plugin.events import CorporateEventsPlugin
from pynecore.core.plugin.provider import canonical_timeframe
from pynecore.core.plugin.symbols import NamedSymbol, SymbolSearchPlugin
from pynecore.core.syminfo import SymInfo, SymInfoInterval, SymInfoSession

from .chart import DAILY, Chart, YahooError, fetch_chart
from .directory import search, us_symbols
from .events import real_events
from .symbols import US_EXCHANGES, listing_of

logger = logging.getLogger(__name__)

DAY_S = 86_400

#: TradingView timeframe -> Yahoo's interval.
INTERVALS = {'1': '1m', '5': '5m', '15': '15m', '30': '30m', '60': '60m', '1D': DAILY}

#: How many days back Yahoo has each intraday interval. A request that reaches one second
#: further is refused as a whole, so a day is left for the clock.
HISTORY_DAYS = {'1m': 29, '5m': 59, '15m': 59, '30m': 59, '60m': 729}

#: The longest window of one request, in days.
WINDOW_DAYS = {'1m': 7}

#: A bar is complete this long after its end: some exchanges reach Yahoo 15 to 20 minutes late.
FINAL_AFTER_S = 20 * 60

#: Decimals tried for the price grid of an exchange outside the United States.
MAX_DECIMALS = 4


def _decimals(prices: Iterable[float]) -> int:
    """
    :param prices: Closing prices, which are on the exchange's price grid
    :return: The decimals they need, at most :data:`MAX_DECIMALS`
    """
    most = 0
    for price in prices:
        while most < MAX_DECIMALS and round(price, most) != price:
            most += 1
    return most


class Yahoo(ProviderPlugin[None], CorporateEventsPlugin[None], SymbolSearchPlugin[None]):
    """
    Unofficial Yahoo Finance plugin: stock and ETF bars, dividends and splits.

    Reads the same data the charts of finance.yahoo.com show. It needs no account and no key,
    and covers about 40 exchanges. Yahoo does not offer this as a service to programs: it can
    change or stop at any time, and its terms allow personal use only.

    - Bars: 1, 5, 15, 30, 60 minutes and 1D, regular trading hours. Daily bars go back to the
      1970s, hourly ones 2 years, 5 to 30 minutes 60 days, 1 minute 30 days.
    - Events: dividends (gross) and splits. No earnings reports and no net dividends.
    - Symbols are Yahoo's own: AAPL, BRK-B, SAP.DE, 7203.T. The US ones can be listed, all of
      them can be searched.
    - History only, there is no live stream.
    """

    plugin_name = "Yahoo Finance (unofficial)"

    Config = None

    event_kinds = ('dividends', 'splits')

    fetch_all_by_default = True

    # --- timeframes ---------------------------------------------------------

    @classmethod
    @override
    def to_exchange_timeframe(cls, timeframe: str) -> str:
        """Convert a TradingView timeframe to Yahoo's interval."""
        try:
            return INTERVALS[canonical_timeframe(timeframe)]
        except (KeyError, ValueError):
            raise YahooError(f"Yahoo has no {timeframe!r} bars. Supported timeframes: "
                             f"{', '.join(INTERVALS)}") from None

    @classmethod
    @override
    def to_tradingview_timeframe(cls, timeframe: str) -> str:
        """Convert Yahoo's interval to a TradingView timeframe."""
        for tradingview, yahoo in INTERVALS.items():
            if yahoo == timeframe:
                return tradingview
        raise YahooError(f"Invalid Yahoo interval: {timeframe!r}")

    # --- symbols ------------------------------------------------------------

    @classmethod
    @override
    def list_symbols(cls, config: None) -> list[NamedSymbol]:
        """
        The stocks and ETFs listed in the United States.

        Yahoo itself has no list. :meth:`search_symbols` finds the other exchanges' stocks.

        :param config: Unused, the plugin has no settings
        :return: Yahoo's symbols with the company names, alphabetically
        """
        return us_symbols()

    @classmethod
    @override
    def search_symbols(cls, text: str, config: None) -> list[NamedSymbol]:
        """
        Yahoo's own search, on every exchange.

        :param text: A symbol or a part of a company's name
        :param config: Unused, the plugin has no settings
        :return: At most seven stocks and ETFs, Yahoo gives no more
        """
        return search(text)

    @override
    def get_list_of_symbols(self, *args, **kwargs) -> list[str]:
        """The symbols of :meth:`list_symbols`."""
        return [symbol.id for symbol in us_symbols()]

    @override
    def update_symbol_info(self) -> SymInfo:
        """
        Symbol details from the last month of hourly bars.

        Yahoo does not tell the exchange's price step: a US stock gets its cent, another one
        the decimals of its daily closes.
        """
        assert self.symbol is not None
        recent = fetch_chart(self.symbol, '60m', range='1mo')
        listing = listing_of(recent)
        opens, closes = recent.usual_session()
        days = sorted({day.weekday() for day in recent.sessions})
        if recent.meta['exchangeName'] in US_EXCHANGES:
            decimals = 2 if recent.meta['regularMarketPrice'] >= 1 else 4
        else:
            decimals = _decimals(bar.close for bar in
                                 fetch_chart(self.symbol, DAILY, range='1mo').bars())
        return SymInfo(
            prefix=listing.prefix,
            description=recent.meta.get('longName') or recent.meta.get('shortName') or self.symbol,
            ticker=listing.ticker,
            currency=listing.currency,
            period=canonical_timeframe(self.timeframe) if self.timeframe else '1D',
            type='fund' if listing.type == 'fund' else 'stock',
            volumetype='base',
            mintick=10.0 ** -decimals,
            pricescale=10 ** decimals,
            minmove=1,
            pointvalue=1.0,
            mincontract=1.0,
            timezone=recent.timezone.key,
            opening_hours=[SymInfoInterval(day=day, start=opens, end=closes) for day in days],
            session_starts=[SymInfoSession(day=day, time=opens) for day in days],
            session_ends=[SymInfoSession(day=day, time=closes) for day in days],
        )

    # --- bars ---------------------------------------------------------------

    @override
    def download_ohlcv(self, time_from: datetime, time_to: datetime,
                       on_progress: Callable[[datetime], None] | None = None,
                       limit: int | None = None, with_extra: bool = False):
        """
        Download the complete bars between ``time_from`` and ``time_to``.

        Yahoo keeps intraday bars for a limited time. An earlier ``time_from`` is cut to it,
        and the log says so.

        :param time_from: Start of the window
        :param time_to: End of the window
        :param on_progress: Called with the end of each downloaded part
        :param limit: Unused, Yahoo limits a request by its length in days
        :param with_extra: Unused, there is nothing extra to fetch
        """
        assert self.symbol is not None and self.xchg_timeframe is not None
        interval = self.xchg_timeframe
        now = int(clock.time())
        start, end = (int((t if t.tzinfo else t.replace(tzinfo=UTC)).timestamp())
                      for t in (time_from, time_to))
        end = min(end, now)
        if interval != DAILY:
            earliest = now - HISTORY_DAYS[interval] * DAY_S
            if start < earliest:
                if start > 0:
                    logger.warning(
                        "Yahoo has %s bars of the last %d days only: the history starts at %s, not "
                        "at the requested %s", interval, HISTORY_DAYS[interval],
                        *(datetime.fromtimestamp(t, UTC).strftime('%Y-%m-%d') for t in (earliest, start)))
                start = earliest
        window = WINDOW_DAYS.get(interval, 0) * DAY_S or max(end - start, 1)
        last = 0
        while start < end:
            stop = min(start + window, end)
            chart = fetch_chart(self.symbol, interval, period1=start, period2=stop)
            bars = [bar for bar in chart.bars() if last < bar.timestamp <= stop * 1000
                    and self._end_of(chart, bar.timestamp // 1000) + FINAL_AFTER_S <= now]
            if bars:
                last = bars[-1].timestamp
                self.save_ohlcv_data(bars)
            if on_progress:
                on_progress(datetime.fromtimestamp(stop, UTC).replace(tzinfo=None))
            start = stop

    def _end_of(self, chart: Chart, opened: int) -> int:
        """
        :param chart: The answer the bar is from
        :param opened: The bar's open in epoch seconds
        :return: The bar's end in epoch seconds
        """
        if chart.intraday:
            assert self.timeframe is not None
            return min(opened + int(canonical_timeframe(self.timeframe)) * 60,
                       chart.sessions[chart.local(opened).date()][1])
        # A daily answer knows the close of the last day only, and only that day can be open
        session = chart.meta['currentTradingPeriod']['regular']
        return session['end'] if opened >= session['start'] else opened

    # --- events -------------------------------------------------------------

    @classmethod
    @override
    def fetch_corporate_events(cls, symbol: str, config: None) -> CorporateEvents:
        """
        Every dividend and split Yahoo lists.

        :param symbol: Yahoo's symbol
        :param config: Unused, the plugin has no settings
        :return: The dividends as they were paid, and the splits without the spin-offs
        """
        chart = fetch_chart(symbol, DAILY, period1=0, period2=int(clock.time()), events='div,splits')
        listing = listing_of(chart)
        dividends, splits = real_events(chart.dividends(), chart.splits())
        opened: time = chart.local(chart.meta['currentTradingPeriod']['regular']['start']).time()
        return CorporateEvents(
            f'{listing.prefix}:{listing.ticker}', chart.timezone.key, currency=listing.currency,
            session_open=opened, events={'dividends': dividends, 'splits': splits})
