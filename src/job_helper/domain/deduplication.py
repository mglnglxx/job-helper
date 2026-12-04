from collections.abc import Iterable
from collections.abc import Set as AbstractSet

from job_helper.domain.job_offer import JobOffer


def deduplicate_offers(
    offers: Iterable[JobOffer], seen_ids: AbstractSet[str]
) -> tuple[JobOffer, ...]:
    kept: list[JobOffer] = []
    kept_ids: set[str] = set()
    for offer in offers:
        if offer.linkedin_id in seen_ids or offer.linkedin_id in kept_ids:
            continue
        kept_ids.add(offer.linkedin_id)
        kept.append(offer)
    return tuple(kept)
