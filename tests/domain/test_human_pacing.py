import random
import time

import pytest

from job_helper.domain.human_pacing import reading_time, start_delay, step_pause

SAMPLES = 2000


def test_start_delay_stays_within_range():
    random.seed(1)
    delays = [start_delay() for _ in range(SAMPLES)]
    assert all(10 <= delay <= 120 for delay in delays)


def test_step_pause_is_short_with_occasional_long_tail():
    random.seed(2)
    pauses = [step_pause() for _ in range(SAMPLES)]
    short = [p for p in pauses if 2 <= p <= 6]
    long = [p for p in pauses if 15 <= p <= 45]
    assert len(short) + len(long) == SAMPLES
    assert short
    assert long
    assert 0.05 < len(long) / SAMPLES < 0.15


def test_reading_time_is_proportional_to_word_count():
    short_text = " ".join(["palabra"] * 100)
    long_text = " ".join(["palabra"] * 200)
    random.seed(3)
    first = reading_time(short_text)
    random.seed(3)
    second = reading_time(long_text)
    assert 3 < first < 90
    assert 3 < second < 90
    assert second == pytest.approx(2 * first)


def test_reading_time_stays_within_jitter_margin():
    text = " ".join(["palabra"] * 100)
    base = 100 / 5
    for seed in range(200):
        random.seed(seed)
        assert 0.8 * base <= reading_time(text) <= 1.2 * base


def test_same_seed_gives_same_durations():
    def sequence():
        random.seed(4)
        return [
            start_delay(),
            step_pause(),
            reading_time("uno dos tres cuatro cinco seis siete"),
            step_pause(),
            reading_time(""),
        ]

    assert sequence() == sequence()


def test_domain_returns_floats_without_sleeping(monkeypatch):
    def fail(_seconds):
        raise AssertionError("el dominio no debe dormir")

    monkeypatch.setattr(time, "sleep", fail)
    random.seed(5)
    assert isinstance(start_delay(), float)
    assert isinstance(step_pause(), float)
    assert isinstance(reading_time("hola mundo"), float)
    assert isinstance(reading_time(""), float)


@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_reading_time_of_empty_text_is_minimum(text):
    random.seed(6)
    assert reading_time(text) == 3


def test_reading_time_of_long_text_is_maximum():
    random.seed(7)
    assert reading_time(" ".join(["palabra"] * 10_000)) == 90
