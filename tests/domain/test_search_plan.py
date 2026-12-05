from job_helper.domain.criteria import DailyLimits, Searches
from job_helper.domain.job_offer import Modality
from job_helper.domain.search_plan import SearchQuery, plan_searches
from job_helper.domain.volume_budget import VolumeBudget


def budget(max_searches=3, done=0):
    return VolumeBudget(DailyLimits(max_searches, 30, 3), searches=done)


def searches(titles, locations=()):
    return Searches(titles=tuple(titles), locations=tuple(locations), modality=())


def test_pairs_follow_title_then_location_order():
    plan = plan_searches(searches(["a", "b"], ["x", "y"]), budget(3))
    assert plan == (
        SearchQuery("a", "x", "a"),
        SearchQuery("a", "y", "a"),
        SearchQuery("b", "x", "b"),
    )


def test_without_locations_one_search_per_title():
    plan = plan_searches(searches(["a", "b"]), budget())
    assert plan == (SearchQuery("a", None, "a"), SearchQuery("b", None, "b"))


def test_plan_is_cut_to_remaining_searches():
    plan = plan_searches(searches(["a", "b"], ["x", "y"]), budget(3, done=1))
    assert plan == (SearchQuery("a", "x", "a"), SearchQuery("a", "y", "a"))


def test_plan_is_cut_to_the_cap_of_the_budget():
    plan = plan_searches(searches(["a", "b", "c", "d"]), budget(50))
    assert len(plan) == 3


def test_no_searches_left_gives_empty_plan():
    assert plan_searches(searches(["a"], ["x"]), budget(3, done=3)) == ()
    assert plan_searches(searches(["a"], ["x"]), budget(3, done=5)) == ()
    assert plan_searches(searches(["a"], ["x"]), budget(0)) == ()


def test_without_titles_gives_empty_plan():
    assert plan_searches(searches([], ["x"]), budget()) == ()


def test_modality_does_not_change_the_pairs():
    with_modality = Searches(("a",), ("x",), (Modality.REMOTE,))
    plan = plan_searches(with_modality, budget())
    assert [(q.title, q.location) for q in plan] == [("a", "x")]


def test_query_text_is_title_followed_by_modalities_joined_with_or():
    both = Searches(("Backend Developer",), (), (Modality.REMOTE, Modality.HYBRID))
    (query,) = plan_searches(both, budget())
    assert query.text == "Backend Developer remote or hybrid"

    all_three = Searches(
        ("a",), (), (Modality.ON_SITE, Modality.REMOTE, Modality.HYBRID)
    )
    (query,) = plan_searches(all_three, budget())
    assert query.text == "a on-site or remote or hybrid"


def test_query_text_without_modality_is_the_title():
    (query,) = plan_searches(searches(["Backend Developer"]), budget())
    assert query.text == "Backend Developer"


def test_query_text_does_not_repeat_modalities():
    repeated = Searches(("a",), (), (Modality.REMOTE, Modality.REMOTE, Modality.HYBRID))
    (query,) = plan_searches(repeated, budget())
    assert query.text == "a remote or hybrid"


def test_query_text_is_the_same_for_every_location():
    with_modality = Searches(("a",), ("x", "y"), (Modality.REMOTE,))
    plan = plan_searches(with_modality, budget())
    assert [q.text for q in plan] == ["a remote", "a remote"]
