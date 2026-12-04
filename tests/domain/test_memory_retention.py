from datetime import date

from job_helper.domain.memory_retention import OFFER_MEMORY_DAYS, offer_memory_cutoff

TODAY = date(2026, 12, 4)


def test_retention_is_thirty_days():
    assert OFFER_MEMORY_DAYS == 30


def test_cutoff_is_today_minus_thirty_days():
    assert offer_memory_cutoff(TODAY) == date(2026, 11, 4)


def test_offer_saved_before_cutoff_is_forgotten_and_on_cutoff_is_kept():
    cutoff = offer_memory_cutoff(TODAY)

    assert date(2026, 11, 3) < cutoff
    assert not date(2026, 11, 4) < cutoff


def test_cutoff_crosses_month_and_year_boundaries():
    assert offer_memory_cutoff(date(2027, 1, 15)) == date(2026, 12, 16)
    assert offer_memory_cutoff(date(2024, 3, 1)) == date(2024, 1, 31)
