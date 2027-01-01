"""
Yahoo's symbols and exchange codes in TradingView's terms.

Every exchange below was checked with a listed stock on both sides (2027-01-01).
"""
from typing import NamedTuple

from .chart import Chart, YahooError

#: Yahoo's ``exchangeName`` -> TradingView's exchange prefix.
EXCHANGES = {
    # United States
    'NMS': 'NASDAQ', 'NGM': 'NASDAQ', 'NCM': 'NASDAQ', 'NYQ': 'NYSE', 'PCX': 'AMEX', 'ASE': 'AMEX',
    'BTS': 'CBOE',
    # Americas
    'TOR': 'TSX', 'SAO': 'BMFBOVESPA', 'MEX': 'BMV',
    # Europe
    'GER': 'XETR', 'LSE': 'LSE', 'PAR': 'EURONEXT', 'AMS': 'EURONEXT', 'BRU': 'EURONEXT',
    'LIS': 'EURONEXT', 'ISE': 'EURONEXT', 'OSL': 'OSL', 'EBS': 'SIX', 'MIL': 'MIL', 'MCE': 'BME',
    'STO': 'OMXSTO', 'CPH': 'OMXCOP', 'HEL': 'OMXHEX', 'VIE': 'VIE', 'WSE': 'GPW', 'BUD': 'BET',
    'IST': 'BIST',
    # Asia and Pacific
    'NSI': 'NSE', 'BSE': 'BSE', 'JPX': 'TSE', 'HKG': 'HKEX', 'SHH': 'SSE', 'SHZ': 'SZSE',
    'KSC': 'KRX', 'TAI': 'TWSE', 'SES': 'SGX', 'JKT': 'IDX', 'KLS': 'MYX', 'SET': 'SET',
    'ASX': 'ASX', 'NZE': 'NZX',
    # Middle East and Africa
    'SAU': 'TADAWUL', 'TLV': 'TASE', 'JNB': 'JSE',
}

#: Exchanges whose prices are in dollars and cents, with four decimals below one dollar.
US_EXCHANGES = frozenset(('NMS', 'NGM', 'NCM', 'NYQ', 'PCX', 'ASE', 'BTS'))

#: The exchanges that write a share class with an underscore (``VOLV_B``), not a dot (``BRK.B``).
_UNDERSCORE_CLASSES = frozenset(('OMXSTO', 'OMXCOP', 'OMXHEX'))

#: Currencies quoted in hundredths: Yahoo's code -> TradingView's.
_MINOR_CURRENCIES = {'GBp': 'GBX', 'ZAc': 'ZAC'}

#: Yahoo's ``instrumentType`` -> ``syminfo.type``.
TYPES = {'EQUITY': 'stock', 'ETF': 'fund'}


class Listing(NamedTuple):
    """
    A stock as TradingView names it.

    :ivar prefix: The exchange (``"NASDAQ"``)
    :ivar ticker: The ticker without the exchange (``"AAPL"``)
    :ivar currency: The currency of its prices and dividends
    :ivar type: ``"stock"`` or ``"fund"``
    """
    prefix: str
    ticker: str
    currency: str
    type: str


def listing_of(chart: Chart) -> Listing:
    """
    :param chart: Any chart of the symbol
    :return: The stock in TradingView's terms; an exchange that is not in :data:`EXCHANGES`
        keeps Yahoo's code
    :raises YahooError: If the symbol is neither a stock nor an exchange-traded fund
    """
    kind = TYPES.get(chart.meta.get('instrumentType', ''))
    if kind is None:
        raise YahooError(f"{chart.symbol} is no stock or ETF at Yahoo but "
                         f"{chart.meta.get('instrumentType')}, which this plugin does not serve")
    code = chart.meta['exchangeName']
    prefix = EXCHANGES.get(code, code)
    # Yahoo takes the symbol in lower case too, and answers with its own spelling
    ticker = chart.meta.get('symbol', chart.symbol)
    if code not in US_EXCHANGES:
        ticker = ticker.rsplit('.', 1)[0]
    ticker = ticker.replace('-', '_' if prefix in _UNDERSCORE_CLASSES else '.')
    if prefix == 'HKEX':
        ticker = ticker.lstrip('0')
    currency = chart.meta['currency']
    return Listing(prefix, ticker, _MINOR_CURRENCIES.get(currency, currency), kind)
