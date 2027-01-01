"""
Turns Yahoo's dividend and split lists into what was paid and what was split.

Yahoo rewrites both for its adjusted prices:

* a dividend is divided by every later split, so the 0.82 dollars of 2020-08-07 are listed as
  0.205 after Apple's 4:1 split;
* a spin-off is listed as a split with an odd ratio (``1046:1000``), and the later dividends
  are divided by it too, though not at every company;
* the value of the spun-off shares is sometimes listed as a dividend of the same day.
"""
from collections.abc import Sequence
from datetime import date
from math import gcd
from typing import NamedTuple

from pynecore.core.corporate_events import Dividend, Split

#: The smaller side of a real split's ratio. MEASURED against TradingView on 30 US companies
#: (2027-01-01): every split since 1980 has at most 4 there, every spin-off at least 100.
MAX_SPLIT_SIDE = 10

#: Yahoo rounds the amounts to this many decimals.
AMOUNT_DECIMALS = 6

#: What an amount set by a board is a multiple of. Used only to tell whether a spin-off's
#: ratio is in Yahoo's amounts.
ROUND_AMOUNT = 0.0025

#: How many dividends before a spin-off decide that.
SPIN_OFF_SAMPLE = 12


class _Ratio(NamedTuple):
    """One row of Yahoo's split list."""
    date: date
    numerator: float
    denominator: float

    @property
    def is_split(self) -> bool:
        """Whether shares were split, rather than a part of the company spun off."""
        return (self.numerator.is_integer() and self.denominator.is_integer()
                and min(self.numerator, self.denominator) <= MAX_SPLIT_SIDE)

    @property
    def factor(self) -> float:
        """New shares for one old share."""
        return self.numerator / self.denominator


def real_events(dividends: Sequence[tuple[date, float]],
                ratios: Sequence[tuple[date, float, float]]) -> tuple[list[Dividend], list[Split]]:
    """
    The dividends as they were paid, and the splits without the spin-offs.

    :param dividends: Yahoo's dividends: ex-date and adjusted amount, oldest first
    :param ratios: Yahoo's splits: date, numerator and denominator, oldest first
    :return: The dividends and the splits
    """
    rows = [_Ratio(*ratio) for ratio in ratios]
    spun_off = {row.date for row in rows if not row.is_split}
    cash = [(day, amount) for day, amount in dividends if day not in spun_off and amount > 0]

    # From the newest ratio back, so each spin-off is judged with every later one settled
    factors = [1.0] * len(cash)
    for row in reversed(rows):
        before = [i for i, (day, _) in enumerate(cash) if day < row.date]
        if row.is_split or _is_applied(row, rows, cash, factors, before[-SPIN_OFF_SAMPLE:]):
            for i in before:
                factors[i] *= row.factor

    paid = [Dividend(day, gross=_rounded(amount, factor))
            for (day, amount), factor in zip(cash, factors, strict=True)]
    splits = []
    for row in rows:
        if row.is_split:
            common = gcd(int(row.numerator), int(row.denominator))
            splits.append(Split(row.date, row.numerator / common, row.denominator / common))
    return paid, splits


def _is_applied(spin_off: _Ratio, rows: Sequence[_Ratio], cash: Sequence[tuple[date, float]],
                factors: Sequence[float], sample: Sequence[int]) -> bool:
    """
    Whether Yahoo divided the earlier dividends by a spin-off's ratio.

    It does at most companies, but not at all: AT&T's dividends before 2022 are not divided by
    its 1324:1000. Real amounts are round, and the wrong factor leaves none of them round.

    :param spin_off: The spin-off
    :param rows: Every ratio of the company
    :param cash: The dividends
    :param factors: What each dividend is to be multiplied by for the later ratios
    :param sample: Indices of the last dividends before the spin-off
    :return: ``True`` when the ratio has to be undone, also when the amounts do not tell
    """
    with_ratio = without_ratio = 0
    for i in sample:
        day, amount = cash[i]
        # Ratios between the dividend and the spin-off, which the caller has not reached yet
        factor = factors[i]
        for row in rows:
            if day < row.date < spin_off.date:
                factor *= row.factor
        with_ratio += _is_round(amount, factor * spin_off.factor)
        without_ratio += _is_round(amount, factor)
    return with_ratio >= without_ratio


def _error(factor: float) -> float:
    """
    :param factor: What an amount is multiplied by
    :return: The largest error of the product from Yahoo's rounding
    """
    return 0.5 * 10 ** -AMOUNT_DECIMALS * factor * 1.01 + 1e-9


def _is_round(amount: float, factor: float) -> bool:
    """
    :param amount: Yahoo's amount
    :param factor: What it is multiplied by
    :return: Whether the product can be a round amount
    """
    paid = amount * factor
    return abs(paid - round(paid / ROUND_AMOUNT) * ROUND_AMOUNT) <= _error(factor)


def _rounded(amount: float, factor: float) -> float:
    """
    :param amount: Yahoo's amount
    :param factor: What it is multiplied by
    :return: The shortest amount that Yahoo's rounded one can stand for
    """
    paid = amount * factor
    for decimals in range(2, AMOUNT_DECIMALS + 1):
        if abs(paid - round(paid, decimals)) <= _error(factor):
            return round(paid, decimals)
    return round(paid, AMOUNT_DECIMALS)
