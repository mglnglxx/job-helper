from collections.abc import Callable
from dataclasses import dataclass

from job_helper.application.ports import OfferStateStore
from job_helper.domain.offer_state import OfferStatus


@dataclass(frozen=True, slots=True)
class MarkOffer:
    linkedin_id: str
    status: OfferStatus


@dataclass(frozen=True, slots=True)
class MarkedOffer:
    linkedin_id: str
    status: OfferStatus


def make_mark_offer(
    *, offer_state: OfferStateStore
) -> Callable[[MarkOffer], MarkedOffer]:
    def mark_offer(command: MarkOffer) -> MarkedOffer:
        match command.status:
            case OfferStatus.REJECTED:
                offer_state.mark_rejected(command.linkedin_id)
            case OfferStatus.APPLIED:
                offer_state.mark_applied(command.linkedin_id)
            case OfferStatus.SEEN:
                offer_state.mark_seen(command.linkedin_id)
        return MarkedOffer(command.linkedin_id, command.status)

    return mark_offer
