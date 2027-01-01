"""Yahoo's rewritten dividends and splits turned back into what was paid and split."""
from datetime import date, timedelta

from pynecore.core.corporate_events import Dividend, Split
from pynecore_yahoo.events import real_events


def _quarters(last: date, count: int) -> list[date]:
    return [last - timedelta(days=91 * i) for i in reversed(range(count))]


def __test_a_dividend_is_multiplied_by_every_later_split__():
    dividends, splits = real_events(
        [(date(2014, 5, 8), 0.1175), (date(2020, 8, 7), 0.205), (date(2020, 11, 6), 0.205)],
        [(date(2014, 6, 9), 7, 1), (date(2020, 8, 31), 4, 1)])
    assert dividends == [Dividend(date(2014, 5, 8), gross=3.29), Dividend(date(2020, 8, 7), gross=0.82),
                         Dividend(date(2020, 11, 6), gross=0.205)]
    assert splits == [Split(date(2014, 6, 9), 7, 1), Split(date(2020, 8, 31), 4, 1)]


def __test_a_reverse_split_is_undone_too__():
    dividends, splits = real_events([(date(2021, 7, 1), 0.08)], [(date(2021, 8, 2), 1, 8)])
    assert dividends == [Dividend(date(2021, 7, 1), gross=0.01)]
    assert splits == [Split(date(2021, 8, 2), 1, 8)]


def __test_a_split_is_given_in_lowest_terms__():
    assert real_events([], [(date(2005, 6, 1), 10, 5)])[1] == [Split(date(2005, 6, 1), 2, 1)]


def __test_a_spin_off_is_no_split_but_its_ratio_is_undone__():
    # IBM: the amounts before Kyndryl are divided by 1.046
    days = _quarters(date(2021, 8, 9), 12)
    dividends, splits = real_events([(day, round(1.64 / 1.046, 6)) for day in days] + [(date(2022, 2, 10), 1.64)],
                                    [(date(2021, 11, 4), 1046, 1000)])
    assert [row.gross for row in dividends] == [1.64] * 13
    assert splits == []


def __test_a_spin_off_yahoo_did_not_apply_is_not_undone__():
    # AT&T: the amounts before Warner Bros. Discovery are the paid ones
    days = _quarters(date(2022, 1, 7), 12)
    dividends, splits = real_events([(day, 0.52) for day in days] + [(date(2022, 7, 7), 0.278)],
                                    [(date(2022, 4, 11), 1324, 1000)])
    assert [row.gross for row in dividends] == [0.52] * 12 + [0.278]
    assert splits == []


def __test_a_split_before_a_spin_off_is_counted_when_its_ratio_is_judged__():
    # Divided by the split only: 0.52 / 3 is no round amount with or without the spin-off's ratio
    days = _quarters(date(2021, 6, 25), 6)
    dividends, splits = real_events([(day, round(0.52 / 3, 6)) for day in days],
                                    [(date(2021, 8, 2), 3, 1), (date(2023, 1, 4), 1281, 1000)])
    assert [row.gross for row in dividends] == [0.52] * 6
    assert splits == [Split(date(2021, 8, 2), 3, 1)]


def __test_the_value_of_spun_off_shares_is_no_dividend__():
    dividends, _ = real_events([(date(2023, 9, 28), 0.24), (date(2023, 10, 2), 27.7), (date(2023, 12, 28), 0.24)],
                               [(date(2023, 10, 2), 1128, 1000)])
    assert [row.date for row in dividends] == [date(2023, 9, 28), date(2023, 12, 28)]
