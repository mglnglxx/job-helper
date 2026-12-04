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
        SearchQuery("a", "x"),
        SearchQuery("a", "y"),
        SearchQuery("b", "x"),
    )


def test_without_locations_one_search_per_title():
    plan = plan_searches(searches(["a", "b"]), budget())
    assert plan == (SearchQuery("a", None), SearchQuery("b", None))


def test_plan_is_cut_to_remaining_searches():
    plan = plan_searches(searches(["a", "b"], ["x", "y"]), budget(3, done=1))
    assert plan == (SearchQuery("a", "x"), SearchQuery("a", "y"))


def test_plan_is_cut_to_the_cap_of_the_budget():
    plan = plan_searches(searches(["a", "b", "c", "d"]), budget(50))
    assert len(plan) == 3


def test_no_searches_left_gives_empty_plan():
    assert plan_searches(searches(["a"], ["x"]), budget(3, done=3)) == ()
    assert plan_searches(searches(["a"], ["x"]), budget(3, done=5)) == ()
    assert plan_searches(searches(["a"], ["x"]), budget(0)) == ()


def test_without_titles_gives_empty_plan():
    assert plan_searches(searches([], ["x"]), budget()) == ()


def test_modality_does_not_change_the_plan():
    with_modality = Searches(("a",), ("x",), (Modality.REMOTE,))
    assert plan_searches(with_modality, budget()) == (SearchQuery("a", "x"),)
