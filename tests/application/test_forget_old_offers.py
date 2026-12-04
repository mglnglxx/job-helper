from datetime import UTC, date, datetime

from job_helper.application.forget_old_offers import (
    ForgetOldOffers,
    ForgottenOffers,
    make_forget_old_offers,
)

NOW = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)


class FakeMemory:
    def __init__(self, forgotten):
        self.forgotten = forgotten
        self.cutoffs: list[date] = []

    def save_profile(self, profile):
        raise AssertionError("no se guarda el perfil")

    def save_offer(self, record):
        raise AssertionError("no se guarda ninguna oferta")

    def forget_offers_saved_before(self, cutoff):
        self.cutoffs.append(cutoff)
        return self.forgotten


def test_forget_old_offers_passes_cutoff_and_returns_count():
    memory = FakeMemory(4)

    result = make_forget_old_offers(memory=memory, clock=lambda: NOW)(ForgetOldOffers())

    assert result == ForgottenOffers(4)
    assert memory.cutoffs == [date(2026, 11, 4)]


def test_forget_old_offers_returns_zero_when_nothing_is_old():
    memory = FakeMemory(0)

    result = make_forget_old_offers(memory=memory, clock=lambda: NOW)(ForgetOldOffers())

    assert result.count == 0
    assert len(memory.cutoffs) == 1
