from collections.abc import Callable
from dataclasses import dataclass

from job_helper.application.ports import (
    OfferChoice,
    SemanticMemory,
    TrackedApplicationStore,
)


@dataclass(frozen=True, slots=True)
class ListPreparationOffers:
    pass


def make_list_preparation_offers(
    *, memory: SemanticMemory, applications: TrackedApplicationStore
) -> Callable[[ListPreparationOffers], tuple[OfferChoice, ...]]:
    def list_preparation_offers(
        command: ListPreparationOffers,
    ) -> tuple[OfferChoice, ...]:
        choices = {offer.linkedin_id: offer for offer in memory.list_offers()}
        for application in applications.list_all():
            choices[application.linkedin_id] = OfferChoice(
                application.linkedin_id, application.title, application.company
            )
        return tuple(
            sorted(
                choices.values(),
                key=lambda offer: (offer.title, offer.company, offer.linkedin_id),
            )
        )

    return list_preparation_offers
