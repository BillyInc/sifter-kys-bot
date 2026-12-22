"""Caller analysis end to end with HTTP and Redis faked. All keys are fake."""
import json
import time
from datetime import datetime, timezone

import pytest
import requests

from config import Config
from services import token_analyzer
from twitter.api_keys import ENV_VAR

# Candle 7 is the first green one
T0 = 1_750_000_000
RALLY_START = T0 + 7 * 300

TOKEN = {
    "ticker": "FAKE",
    "name": "Fake Coin",
    "address": "FakeAddress",
    "pair_address": "FakePairAddress",
    "chain": "solana",
}


def _candles():
    prices = [1.0] * 7 + [1.1, 1.22, 1.35, 1.5, 1.65] + [1.65] * 5
    return [
        {"unix_time": T0 + i * 300, "o": prices[i - 1] if i else 1.0,
         "h": close, "l": 1.0, "c": close, "v": 10_000}
        for i, close in enumerate(prices)
    ]


def _tweet():
    created = datetime.fromtimestamp(RALLY_START - 600, tz=timezone.utc)
    return {
        "id": "t1",
        "text": "Just bought $FAKE on dexscreener, loading more",
        "createdAt": created.strftime("%a %b %d %H:%M:%S +0000 %Y"),
        "author": {"id": "111", "userName": "fake_caller"},
        "likeCount": 20,
        "retweetCount": 5,
        "replyCount": 1,
    }


class _Response:
    def __init__(self, body, status=200):
        self.status_code = status
        self.text = ""
        self._body = body

    def json(self):
        return self._body

    def raise_for_status(self):
        assert self.status_code == 200


class _Redis:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def setex(self, key, ttl, value):
        self.data[key] = value


@pytest.fixture
def http(monkeypatch):
    """Fake every outbound GET; an unexpected URL fails the test."""
    calls = []
    state = {"calls": calls, "search_status": 200, "redis": _Redis()}

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append((url, headers, params))
        if "token_creation_info" in url:
            return _Response({"success": True, "data": {"blockUnixTime": T0}})
        if "birdeye" in url:
            return _Response({"success": True, "data": {"items": _candles()}})
        if url == "https://api.twitterapi.io/twitter/tweet/advanced_search":
            return _Response({"tweets": [_tweet()]}, state["search_status"])
        if url == "https://api.twitterapi.io/twitter/user/batch_info_by_ids":
            return _Response({"status": "success", "users": [{
                "id": "111", "userName": "fake_caller", "name": "Fake Caller",
                "followers": 1234, "isBlueVerified": True,
            }]})
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    monkeypatch.setattr(token_analyzer, "_redis", state["redis"])
    monkeypatch.setattr(Config, "BIRDEYE_API_KEY", "fake-birdeye")
    monkeypatch.setattr(Config, "TWITTER_BEARER_TOKEN", "")
    return state


def _set_keys(monkeypatch):
    monkeypatch.setenv(ENV_VAR, json.dumps([{"user_id": "u", "api_key": "fake-twitter-key"}]))


def _analyze(token=TOKEN):
    return token_analyzer.TokenAnalyzerService().analyze_single_token(dict(token), 1, 1)


def _twitter_calls(http):
    return [c for c in http["calls"] if "twitterapi.io" in c[0]]


def test_callers_returned_end_to_end(monkeypatch, http):
    _set_keys(monkeypatch)

    result = _analyze()

    assert result["success"], result.get("error")
    assert result["pump_info"] == "1 pump(s) detected"
    [caller] = result["top_accounts"]
    assert caller["author_id"] == "111"
    assert caller["username"] == "fake_caller"
    assert caller["followers"] == 1234
    assert caller["avg_timing"] == -10.0
    assert "111" in result["_account_data"]
    # 5 searches for one rally plus one user lookup
    assert len(_twitter_calls(http)) == 6
    assert all(c[1] == {"x-api-key": "fake-twitter-key"} for c in _twitter_calls(http))
    assert len(http["redis"].data) == 1


def test_timing_does_not_depend_on_server_timezone(monkeypatch, http):
    _set_keys(monkeypatch)
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        result = _analyze()
    finally:
        monkeypatch.undo()
        time.tzset()
    assert result["top_accounts"][0]["avg_timing"] == -10.0


def test_route_returns_callers(monkeypatch, http, client):
    _set_keys(monkeypatch)

    response = client.post("/api/analyze", json={"tokens": [TOKEN]})

    assert response.status_code == 200
    assert response.get_json()["results"][0]["top_accounts"][0]["username"] == "fake_caller"


@pytest.mark.parametrize("value", [None, "not json fake-sensitive"])
def test_without_usable_keys_says_so_and_caches_nothing(monkeypatch, http, capsys, value):
    if value is None:
        monkeypatch.delenv(ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(ENV_VAR, value)

    result = _analyze()

    assert result["success"]
    assert result["rallies"] == 1
    assert result["top_accounts"] == []
    assert result["pump_info"] == "1 pump(s) detected; Twitter caller analysis not configured"
    assert _twitter_calls(http) == []
    assert http["redis"].data == {}
    output = capsys.readouterr().out
    assert ENV_VAR in output
    assert "fake-sensitive" not in output


def test_failed_search_is_reported_and_not_cached(monkeypatch, http):
    _set_keys(monkeypatch)
    http["search_status"] = 429

    result = _analyze()

    assert result["pump_info"] == "1 pump(s) detected; Twitter caller search incomplete"
    assert result["top_accounts"] == []
    assert http["redis"].data == {}


def test_cache_is_not_shared_between_tokens_with_one_ticker(monkeypatch, http):
    _set_keys(monkeypatch)
    _analyze()

    other = _analyze({**TOKEN, "address": "OtherAddress"})

    assert other["token"]["address"] == "OtherAddress"
    assert len(http["redis"].data) == 2
