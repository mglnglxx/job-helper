from enum import StrEnum


class OfferStatus(StrEnum):
    SEEN = "seen"
    REJECTED = "rejected"
    APPLIED = "applied"
