"""Quota separation and expiry for the Antigravity protocol."""

from antigravity_cli.profiles import Quota
from harness_plugins.antigravity.quota import quota_group, quota_windows

H = "antigravity"


def test_quota_group_maps_gemini_orchestrator_and_third_party():
    assert quota_group("gemini-4-neon") == "gemini"
    assert quota_group("gemini-pro-orchestrator-neon") == "gemini"
    assert quota_group("orchestrator-neon") == "gemini"
    assert quota_group("Orchestrator-Carbon") == "gemini"
    assert quota_group("claude-opus-5-5") == "other"
    assert quota_group("gpt-5") == "other"
    assert quota_group("unknown-model") is None


def test_quotas_distinct_unknown_and_expiry():
    q = Quota()
    q.update(
        b'{"command":{"data":{"groups":[{"name":"Gemini Models","buckets":[{"name":"Weekly Limit Remaining","remaining_fraction":0.73}]}]}}}'
    )
    assert q.snapshot(H + ":a:gemini")["week_percent"] == 73
    assert q.snapshot(H + ":a:other")["week_percent"] is None
    assert q.snapshot(H + ":b:key")["week_percent"] is None
    q.updated -= 200
    assert q.snapshot(H + ":a:gemini")["week_percent"] is None


def test_quota_ignores_ambiguous_or_invalid_windows_without_filling_missing_values():
    week = {"name": "Weekly Limit Remaining", "remaining_fraction": 0.125}
    short = {"name": "Five Hour Limit Remaining", "remaining_fraction": 0}
    groups = [
        {"name": "New models", "buckets": [short]},
        {
            "name": "Gemini models",
            "buckets": [short, dict(short, remaining_fraction=1), week],
        },
        {
            "name": "Claude and GPT Models",
            "buckets": [short, dict(week, reset_time="bad")],
        },
    ]
    assert quota_windows(groups) == {
        "gemini": {"week": (12.5, None)},
        "other": {"five_hour": (0, None)},
    }
    invalid = [None, {}, {"name": week["name"], "remaining_count": 3}]
    invalid.extend(dict(week, remaining_fraction=v) for v in (False, "1", -1, 2))
    for row in invalid:
        assert not quota_windows([None, {"name": "Gemini Models", "buckets": [row]}])
