from job_helper.domain.deduplication import deduplicate_offers
from job_helper.domain.job_offer import JobOffer, Modality


def offer(linkedin_id, title="Backend Developer"):
    return JobOffer(
        linkedin_id=linkedin_id,
        title=title,
        company="Acme",
        modality=Modality.REMOTE,
        description="Python.",
        url=f"https://www.linkedin.com/jobs/view/{linkedin_id}/",
    )


def test_keeps_first_occurrence_in_batch():
    first = offer("1", title="Primera")
    second = offer("2")
    repeated = offer("1", title="Repetida")
    third = offer("3")

    result = deduplicate_offers([first, second, repeated, third], frozenset())

    assert isinstance(result, tuple)
    assert len(result) == 3
    assert result[0] is first
    assert result[1] is second
    assert result[2] is third


def test_drops_seen_ids():
    seen = offer("1")
    fresh = offer("2")
    also_seen = offer("3")

    result = deduplicate_offers([seen, fresh, also_seen], frozenset({"1", "3"}))

    assert result == (fresh,)


def test_empty_batch():
    assert deduplicate_offers([], frozenset()) == ()
    assert deduplicate_offers(iter(()), frozenset({"1"})) == ()
