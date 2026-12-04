from collections.abc import Callable
from dataclasses import dataclass

from job_helper.application.ports import Clock, SemanticMemory
from job_helper.domain.memory_retention import offer_memory_cutoff


@dataclass(frozen=True, slots=True)
class ForgetOldOffers:
    pass


@dataclass(frozen=True, slots=True)
class ForgottenOffers:
    count: int


def make_forget_old_offers(
    *, memory: SemanticMemory, clock: Clock
) -> Callable[[ForgetOldOffers], ForgottenOffers]:
    def forget_old_offers(command: ForgetOldOffers) -> ForgottenOffers:
        cutoff = offer_memory_cutoff(clock().date())
        return ForgottenOffers(memory.forget_offers_saved_before(cutoff))

    return forget_old_offers
