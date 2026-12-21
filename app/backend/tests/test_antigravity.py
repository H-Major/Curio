"""Quota separation and expiry for the Antigravity protocol."""


from antigravity_cli.profiles import Quota

H = "antigravity"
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
