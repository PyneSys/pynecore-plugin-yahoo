# PyneCore Yahoo Finance Plugin (unofficial)

Stock and ETF bars, dividends and splits from Yahoo Finance for
[PyneCore](https://pynecore.org), with no account and no API key.

## Read this first

- **Yahoo does not offer this as a service to programs.** The plugin reads the same data the
  charts of finance.yahoo.com load. Yahoo can change it, limit it or stop it at any time, and then
  the plugin stops working until somebody fixes it.
- **Yahoo's terms allow personal use only.** Do not redistribute the data, and do not build a
  product on it.
- **This plugin is not affiliated with Yahoo.**

If something breaks, open an
[issue](https://github.com/PyneSys/pynecore-plugin-yahoo/issues) or send a pull request.

## Usage

```bash
pip install pynesys-pynecore-yahoo

# Daily bars of Apple, as far back as Yahoo has them
pyne data download yahoo --symbol AAPL --timeframe 1D

# Dividends and splits, for request.dividends() and request.splits()
pyne data events yahoo:AAPL
```

The events are stored once per stock, and every script finds them afterwards, whichever provider
the bars come from. Run the command again to get the newer ones. A running bot notices the change, so
a cron job is enough to keep it up to date. Yahoo lists a dividend only after its ex-date has come, so
let the job run during the trading day too. When the script asks for the stock
under another name, for example because the bars come from a broker, give that name too:

```bash
pyne data events yahoo:AAPL --ticker NASDAQ:AAPL
```

Both commands open a searchable list when you leave the symbol out (`pyne data download yahoo`,
`pyne data events yahoo`), so you can look a company up by name.

There is nothing to configure.

## Symbols

Use Yahoo's own symbols, as finance.yahoo.com shows them: `AAPL`, `BRK-B`, `SAP.DE`, `7203.T`.
About 40 exchanges are known by their TradingView name, so `syminfo.prefix` and `syminfo.ticker` are
what a Pine script expects (`NYSE:BRK.B`, `XETR:SAP`, `TSE:7203`). Another exchange keeps Yahoo's
code. Malaysian stocks have a number at Yahoo (`1155.KL`) and a name at TradingView
(`MYX:MAYBANK`), so they need `--ticker`.

Only stocks and ETFs are served. Yahoo has no list of its symbols. The one you can browse here holds the
13,000 or so stocks and ETFs listed in the United States, from the
[symbol directory](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs) Nasdaq publishes. The stocks of
other exchanges are found as you type, by Yahoo's own search, which gives at most seven matches: type
more of the name, or the symbol itself, when the one you need is not among them.

## Bars

| Timeframe       | History                                   |
|-----------------|-------------------------------------------|
| `1D`            | back to the 1970s, or the stock's listing |
| `60`            | 2 years                                   |
| `5`, `15`, `30` | 60 days                                   |
| `1`             | 30 days                                   |

- Regular trading hours only, and no live stream.
- Prices are adjusted for splits, not for dividends.
- A bar is stored 20 minutes after its end, because some exchanges reach Yahoo late.
- **Spin-offs:** when a company spins off a part of itself, Yahoo adjusts the older prices, and so
  does TradingView, but not by exactly the same ratio. Before a spin-off the two differ by a
  constant factor: 0.15% at GE, 0.1% or less at IBM and AT&T, up to 0.23% at Honeywell. At Apple,
  NVIDIA and SPY, which had none, nearly all daily closes are the same.
- Single old bars, mostly before 2001, can differ by more.
- Outside the United States some old bars have an open or a close outside their own range. The plugin
  widens the range, leaves such bars out when they have no volume, and logs how many there were.

## Dividends and splits

Yahoo divides old dividends by every later split and by most spin-offs. The plugin undoes this, so
a script gets the amount that was paid, as on TradingView. Spin-offs, which Yahoo lists as splits
with an odd ratio, are left out.

Compared with TradingView on 30 large US companies, 1692 of 1693 dividends since 2010 are equal
within half a tenth of a cent, and 2499 of 2534 since 2000. What is known to differ:

- Yahoo rounds the newest amounts to three decimals: AT&T's 0.2775 arrives as 0.278.
- Nike's dividends before April 2007 are wrong at Yahoo.
- The value of spun-off shares is sometimes listed as a dividend. The plugin drops it when it is on
  the day of the spin-off.
- A split on the same day as a spin-off is missed (Honeywell, 2026-06-29).

Yahoo's chart data has **no earnings reports** and **no net dividends**, so `request.earnings()` and
`dividends.net` do not work with this plugin.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). The license covers the plugin, not
Yahoo's data.
