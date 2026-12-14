import pytest

from tools.info_factor_demo.single_policy import TradingClock, at, contributions


def test_publication_at_noon_appears_immediately_and_enters_next_day_cutoff_once():
    sessions = ["2026-11-26", "2026-11-27", "2026-11-30"]
    clock = TradingClock(sessions)
    thursday, friday, monday = [at(day, "12:00") for day in sessions]
    event = {"event_id": "test", "published_at": friday.isoformat(), "demo_weight": 2.0,
             "direction": 1, "grade": 2, "policy_effective_date": "2026-11-30"}

    def score(start, end, daily):
        return contributions([event], clock, start, end, 480, 1200, exclusive=daily)[0]

    assert not score(thursday, friday, True)["known"]
    assert score(thursday, friday, False)["new_score"] == 2
    assert score(friday, at(sessions[1], "13:00"), False)["new_score"] == 0
    assert clock.next_continuous(friday) == at(sessions[1], "13:00").isoformat()
    close = at(sessions[1], "15:00")
    open_next = at(sessions[2], "09:30")
    assert score(friday, close, False)["active_score"] == score(close, open_next, False)["active_score"]
    assert score(close, open_next, False)["announced_effective_today"]
    assert score(close, open_next, False)["new_score"] == 0
    assert score(friday, monday, True)["new_score"] == 2
    assert score(friday, monday, True)["active_score"] == pytest.approx(2**0.5)
