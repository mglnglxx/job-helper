from collections.abc import Callable
from dataclasses import dataclass

from job_helper.application.ports import (
    Clock,
    OfferStateStore,
    SemanticMemory,
    TrackedApplicationStore,
)
from job_helper.domain.application_tracking import (
    ApplicationStage,
    linkedin_offer_url,
    start_tracking,
)
from job_helper.domain.offer_state import OfferStatus


@dataclass(frozen=True, slots=True)
class MarkOffer:
    linkedin_id: str
    status: OfferStatus


@dataclass(frozen=True, slots=True)
class MarkedOffer:
    linkedin_id: str
    status: OfferStatus
    tracking_stage: ApplicationStage | None = None


def make_mark_offer(
    *,
    offer_state: OfferStateStore,
    applications: TrackedApplicationStore,
    memory: SemanticMemory,
    clock: Clock,
) -> Callable[[MarkOffer], MarkedOffer]:
    def track_application(linkedin_id: str) -> ApplicationStage:
        existing = applications.find(linkedin_id)
        if existing is not None:
            offer_state.mark_applied(linkedin_id)
            return existing.stage
        remembered = memory.find_offer(linkedin_id)
        offer_state.mark_applied(linkedin_id)
        application = start_tracking(
            linkedin_id=linkedin_id,
            title=remembered.title if remembered else "",
            company=remembered.company if remembered else "",
            url=remembered.url if remembered else linkedin_offer_url(linkedin_id),
            now=clock(),
        )
        applications.save(application)
        return application.stage

    def mark_offer(command: MarkOffer) -> MarkedOffer:
        match command.status:
            case OfferStatus.REJECTED:
                offer_state.mark_rejected(command.linkedin_id)
            case OfferStatus.APPLIED:
                stage = track_application(command.linkedin_id)
                return MarkedOffer(command.linkedin_id, command.status, stage)
            case OfferStatus.SEEN:
                offer_state.mark_seen(command.linkedin_id)
        return MarkedOffer(command.linkedin_id, command.status)

    return mark_offer
