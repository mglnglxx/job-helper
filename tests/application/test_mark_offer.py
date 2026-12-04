import pytest

from job_helper.application.mark_offer import MarkedOffer, MarkOffer, make_mark_offer
from job_helper.domain.offer_state import OfferStatus


class FakeOfferState:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def mark_seen(self, linkedin_id):
        self.calls.append(("seen", linkedin_id))

    def mark_rejected(self, linkedin_id):
        self.calls.append(("rejected", linkedin_id))

    def mark_applied(self, linkedin_id):
        self.calls.append(("applied", linkedin_id))


@pytest.mark.parametrize("status", list(OfferStatus))
def test_mark_offer_sets_status(status):
    state = FakeOfferState()

    result = make_mark_offer(offer_state=state)(MarkOffer("123", status))

    assert result == MarkedOffer("123", status)
    assert state.calls == [(status.value, "123")]
