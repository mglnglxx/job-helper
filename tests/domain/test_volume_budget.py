import dataclasses

import pytest

from job_helper.domain.criteria import DailyLimits
from job_helper.domain.volume_budget import VolumeBudget

# Cada límite de DailyLimits se llama igual que la propiedad del límite efectivo.
COUNTERS = pytest.mark.parametrize(
    ("limit", "record", "counter", "reached_flag"),
    [
        ("max_searches", "record_search", "searches", "searches_limit_reached"),
        (
            "max_offers_opened",
            "record_offer_opened",
            "offers_opened",
            "offers_limit_reached",
        ),
        (
            "max_profiles_visited",
            "record_profile_visited",
            "profiles_visited",
            "profiles_limit_reached",
        ),
    ],
    ids=["searches", "offers", "profiles"],
)
REACHED = ("searches_limit_reached", "offers_limit_reached", "profiles_limit_reached")
COUNTER_NAMES = ("searches", "offers_opened", "profiles_visited")


def budget(max_searches=3, max_offers_opened=30, max_profiles_visited=3):
    return VolumeBudget(
        DailyLimits(
            max_searches=max_searches,
            max_offers_opened=max_offers_opened,
            max_profiles_visited=max_profiles_visited,
        )
    )


def reached(value):
    return {name: getattr(value, name) for name in REACHED}


def only(reached_flag):
    return {name: name == reached_flag for name in REACHED}


def test_new_budget_from_daily_limits():
    new = budget()

    assert (new.searches, new.offers_opened, new.profiles_visited) == (0, 0, 0)
    assert (new.max_searches, new.max_offers_opened, new.max_profiles_visited) == (
        3,
        30,
        3,
    )
    assert not any(reached(new).values())


def test_budget_requires_daily_limits():
    with pytest.raises(TypeError):
        VolumeBudget()

    new = budget()
    with pytest.raises(dataclasses.FrozenInstanceError):
        new.searches = 99
    with pytest.raises(dataclasses.FrozenInstanceError):
        new.limits = None


@COUNTERS
def test_each_limit_reached_separately(limit, record, counter, reached_flag):
    current = budget()
    limit_value = getattr(current, limit)

    for _ in range(limit_value - 1):
        current = getattr(current, record)()
    assert not any(reached(current).values())

    current = getattr(current, record)()
    assert getattr(current, counter) == limit_value
    assert reached(current) == only(reached_flag)

    current = getattr(current, record)()
    assert getattr(current, counter) == limit_value + 1
    assert reached(current) == only(reached_flag)


@COUNTERS
def test_record_returns_new_budget(limit, record, counter, reached_flag):
    previous = budget()
    snapshot = dataclasses.astuple(previous)

    recorded = getattr(previous, record)()

    assert recorded is not previous
    assert getattr(recorded, counter) == getattr(previous, counter) + 1
    assert dataclasses.astuple(previous) == snapshot
    assert recorded.limits == previous.limits
    for other in COUNTER_NAMES:
        if other != counter:
            assert getattr(recorded, other) == getattr(previous, other)


@pytest.mark.parametrize("configured", [-1, 0])
@COUNTERS
def test_negative_or_zero_limit_is_reached(
    configured, limit, record, counter, reached_flag
):
    current = budget(**{limit: configured})

    assert getattr(current, limit) == 0
    assert getattr(current, counter) == 0
    assert reached(current) == only(reached_flag)


def test_limits_are_capped():
    capped = budget(max_searches=10, max_offers_opened=100, max_profiles_visited=50)

    assert (
        capped.max_searches,
        capped.max_offers_opened,
        capped.max_profiles_visited,
    ) == (3, 30, 3)
    assert capped.limits == DailyLimits(
        max_searches=10, max_offers_opened=100, max_profiles_visited=50
    )
