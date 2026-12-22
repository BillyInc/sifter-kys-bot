"""Caller analysis end to end with HTTP and Redis faked. All keys are fake."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests

from auth import AuthUser
from config import Config
from services import token_analyzer
from twitter.api_keys import ENV_VAR
from twitter.tweet_extractor import TwitterTweetExtractor
from twitter.twitter_api_pool import TwitterAPIKeyPool

T0 = 1_750_000_000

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


def _tweet(query):
    """A tweet 10 minutes before the rally that this search is about."""
    since = datetime.strptime(query.split()[-2], "since:%Y-%m-%d_%H:%M:%S_UTC")
    created = since + timedelta(minutes=25)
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


def _many_pumps(count):
    """Candles with `count` separate pumps, each larger than the one before."""
    prices, price = [1.0] * 7, 1.0
    for n in range(count):
        for step in range(1, 6):
            prices.append(price * (1 + (0.08 + 0.02 * n) * step))
        price = prices[-1]
        prices += [price] * 12
    return [
        {"unix_time": T0 + i * 300, "o": prices[i - 1] if i else 1.0,
         "h": close, "l": 1.0, "c": close, "v": 10_000}
        for i, close in enumerate(prices)
    ]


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
    state = {
        "calls": calls, "search_status": 200, "redis": _Redis(),
        "candles": _candles(),
    }

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append((url, headers, params))
        if "token_creation_info" in url:
            return _Response({"success": True, "data": {"blockUnixTime": T0}})
        if "birdeye" in url:
            return _Response({"success": True, "data": {"items": state["candles"]}})
        if url == "https://api.twitterapi.io/twitter/tweet/advanced_search":
            return _Response({"tweets": [_tweet(params["query"])]}, state["search_status"])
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
    # The rally starts 35 minutes after launch, so its window opens at launch
    launch = datetime.fromtimestamp(T0, tz=timezone.utc)
    since = launch.strftime("since:%Y-%m-%d_%H:%M:%S_UTC")
    assert since in _twitter_calls(http)[0][2]["query"]


def test_route_returns_callers(monkeypatch, http, client, login):
    _set_keys(monkeypatch)

    response = client.post("/api/analyze", json={"tokens": [TOKEN]}, headers=login("a"))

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


@pytest.fixture
def login(monkeypatch):
    """Headers for a fake user; any other token is rejected."""
    monkeypatch.setattr(
        "auth.AuthService.verify_token",
        lambda token: AuthUser(token[5:]) if token.startswith("user-") else None,
    )
    return lambda name: {"Authorization": f"Bearer user-{name}"}


def _post(client, tokens, headers=None):
    return client.post("/api/analyze", json={"tokens": tokens}, headers=headers)


@pytest.mark.parametrize("headers", [None, {"Authorization": "Bearer bad"}])
def test_login_required_and_nothing_is_called(monkeypatch, http, client, login, headers):
    _set_keys(monkeypatch)

    response = _post(client, [TOKEN], headers)

    assert response.status_code == 401
    assert "error" in response.get_json()
    assert http["calls"] == []


def test_too_many_tokens_rejected_before_any_call(monkeypatch, http, client, login):
    _set_keys(monkeypatch)

    response = _post(client, [TOKEN] * (Config.ANALYZE_MAX_TOKENS + 1), login("a"))

    assert response.status_code == 400
    assert response.get_json() == {"error": "at most 3 tokens per request"}
    assert http["calls"] == []


def test_only_the_largest_pumps_are_searched_and_it_says_so(monkeypatch, http):
    _set_keys(monkeypatch)
    http["candles"] = _many_pumps(4)

    result = _analyze()

    assert result["rallies"] == 4
    assert result["pump_info"] == (
        "4 pump(s) detected; Twitter search limited to the 2 largest of 4 pumps"
    )
    largest = sorted(result["rally_details"], key=lambda r: r["peak_gain_pct"])[-2:]
    expected = {
        datetime.fromtimestamp(r["start_time"] - 35 * 60, tz=timezone.utc)
        .strftime("since:%Y-%m-%d_%H:%M:%S_UTC")
        for r in largest
    }
    searches = [c for c in _twitter_calls(http) if "advanced_search" in c[0]]
    assert len(searches) == 10
    assert {c[2]["query"].split()[-2] for c in searches} == expected


def test_full_request_at_the_defaults_fits_the_ceiling(monkeypatch, http, client, login):
    _set_keys(monkeypatch)
    http["candles"] = _many_pumps(4)
    tokens = [{**TOKEN, "address": f"A{i}"} for i in range(3)]

    response = _post(client, tokens, login("a"))

    assert len(_twitter_calls(http)) == 33
    assert not any("partial" in r["pump_info"] for r in response.get_json()["results"])


@pytest.mark.parametrize("status", [200, 500])
def test_call_ceiling_counts_retries_and_marks_partial(monkeypatch, http, client, login, status):
    _set_keys(monkeypatch)
    monkeypatch.setattr(Config, "ANALYZE_MAX_TWITTER_CALLS", 4)
    http["search_status"] = status
    tokens = [TOKEN, {**TOKEN, "address": "Other"}]

    response = _post(client, tokens, login("a"))

    assert response.status_code == 200
    assert len(_twitter_calls(http)) == 4
    for result in response.get_json()["results"]:
        assert result["pump_info"].endswith(
            "partial caller results: Twitter call limit reached"
        )
    assert http["redis"].data == {}
    if status == 200:  # what was found before the ceiling is kept
        assert response.get_json()["results"][0]["top_accounts"]


def test_time_budget_stops_calls_and_later_tokens(monkeypatch, http):
    _set_keys(monkeypatch)
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    fake_get = requests.get

    def slow_get(url, **kwargs):
        if "twitterapi.io" in url:
            assert kwargs["timeout"] <= 30
            now[0] += 20
        return fake_get(url, **kwargs)

    monkeypatch.setattr(requests, "get", slow_get)
    service = token_analyzer.TokenAnalyzerService()

    first = service.analyze_single_token(dict(TOKEN), 1, 2)
    calls_so_far = len(http["calls"])
    second = service.analyze_single_token({**TOKEN, "address": "Other"}, 2, 2)

    assert len(_twitter_calls(http)) == 3  # started at 0s, 20s and 40s of 45s
    assert first["pump_info"].endswith("partial caller results: request time limit reached")
    assert second["success"] is False
    assert "time limit" in second["error"]
    assert len(http["calls"]) == calls_so_far
    assert http["redis"].data == {}


def test_cache_hit_echoes_the_callers_own_token(monkeypatch, http):
    _set_keys(monkeypatch)
    _analyze({**TOKEN, "note": "first user"})

    assert "note" not in _analyze()["token"]


@pytest.mark.parametrize("hour, day, allowed", [
    ("5 per hour", "20 per day", 5),
    ("100 per hour", "2 per day", 2),
])
def test_limits_are_per_user_and_skip_preflight(monkeypatch, login, hour, day, allowed):
    monkeypatch.setattr(Config, "RATELIMIT_STORAGE_URI", "memory://")
    monkeypatch.setattr(Config, "ANALYZE_RATE_LIMIT_HOUR", hour)
    monkeypatch.setattr(Config, "ANALYZE_RATE_LIMIT_DAY", day)
    client = _fresh_app(monkeypatch).test_client()

    for _ in range(allowed + 2):
        preflight = client.options("/api/analyze", headers={
            "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
        })
        assert preflight.status_code == 200
    statuses = [_post(client, [], login("a")).status_code for _ in range(allowed + 1)]

    assert statuses == [400] * allowed + [429]
    assert _post(client, [], login("b")).status_code == 400


def _fresh_app(monkeypatch):
    from unittest.mock import MagicMock
    from app import create_app

    for name in ("init_scheduler", "preload_trending_cache", "start_wallet_monitoring"):
        monkeypatch.setattr(f"app.{name}", MagicMock())
    monkeypatch.setattr("app.Redis.from_url", MagicMock())
    return create_app()


@pytest.mark.parametrize("raw, expected", [
    (None, 3), ("", 3), ("7", 7), ("0", 3), ("-1", 3), ("lots", 3),
])
def test_cap_env_parsing(monkeypatch, raw, expected):
    from config import _positive_int_env

    if raw is None:
        monkeypatch.delenv("FAKE_CAP", raising=False)
    else:
        monkeypatch.setenv("FAKE_CAP", raw)
    assert _positive_int_env("FAKE_CAP", 3) == expected


# -- Birdeye requests and the launch window ----------------------------------

def _birdeye(http, part):
    return [c for c in http["calls"] if part in c[0]]


def test_default_timeframe_analyzes_the_week_after_launch(monkeypatch, http):
    _set_keys(monkeypatch)

    _analyze()

    [launch] = _birdeye(http, "token_creation_info")
    assert launch[2] == {"address": "FakeAddress"}
    [(_, headers, params)] = _birdeye(http, "ohlcv")
    assert params == {
        "address": "FakePairAddress", "type": "5m",
        "time_from": T0, "time_to": T0 + 7 * 86400,
    }
    assert headers["x-chain"] == "solana"


def test_relative_window_candle_size_and_usd_volume(monkeypatch, http):
    _set_keys(monkeypatch)
    monkeypatch.setattr(time, "time", lambda: T0 + 10_000.0)

    result = _analyze({**TOKEN, "settings": {
        "analysis_timeframe": "last_24h", "candle_size": "1h",
    }})

    assert _birdeye(http, "token_creation_info") == []
    params = _birdeye(http, "ohlcv")[0][2]
    assert params["type"] == "1H"
    assert params["time_to"] - params["time_from"] == 86400
    # v_usd is token volume times close price
    volume = result["rally_details"][0]["volume_data"]
    assert volume["peak_volume"] == pytest.approx(10_000 * 1.65)


def test_failed_launch_lookup_is_said_and_not_cached(monkeypatch, http):
    _set_keys(monkeypatch)
    fake_get = requests.get

    def no_launch(url, **kwargs):
        if "token_creation_info" in url:
            return _Response({"success": False})
        return fake_get(url, **kwargs)

    monkeypatch.setattr(requests, "get", no_launch)

    result = _analyze()

    assert "launch time unavailable" in result["pump_info"]
    assert http["redis"].data == {}


# -- Cache -------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"name": "Other"}, {"pair_address": "Other"}, {"chain": "base"},
    {"address": "Other"}, {"ticker": "OTHER"}, {"settings": {"t_minus": 20}},
])
def test_cache_key_covers_what_changes_the_answer(monkeypatch, http, change):
    _set_keys(monkeypatch)
    _analyze()

    _analyze({**TOKEN, **change})

    assert len(http["redis"].data) == 2


def test_capped_result_is_still_cached(monkeypatch, http):
    _set_keys(monkeypatch)
    http["candles"] = _many_pumps(4)
    _analyze()
    calls = len(http["calls"])

    again = _analyze()

    assert "limited to the 2 largest" in again["pump_info"]
    assert len(http["calls"]) == calls


# -- Odd or failing Twitter responses -----------------------------------------

def _override(monkeypatch, part, make_response):
    fake_get = requests.get
    seen = []

    def get(url, **kwargs):
        response = fake_get(url, **kwargs)
        if part not in url:
            return response
        seen.append(url)
        return make_response(response)

    monkeypatch.setattr(requests, "get", get)
    return seen


@pytest.mark.parametrize("author", ["missing", None, {}])
def test_authorless_tweets_are_skipped_not_fatal(monkeypatch, http, author):
    _set_keys(monkeypatch)

    def add_authorless(response):
        tweet = {**response.json()["tweets"][0], "id": "t2", "author": author}
        if author == "missing":
            del tweet["author"]
        return _Response({"tweets": [tweet, *response.json()["tweets"]]})

    _override(monkeypatch, "advanced_search", add_authorless)

    result = _analyze()

    assert [a["author_id"] for a in result["top_accounts"]] == ["111"]
    assert result["pump_info"] == "1 pump(s) detected"


@pytest.mark.parametrize("part, body", [
    ("advanced_search", {"status": "error", "msg": "no credits"}),
    ("advanced_search", {"status": "error", "tweets": []}),
    ("advanced_search", {"tweets": None}),
    ("advanced_search", {}),
    ("batch_info_by_ids", {"status": "error"}),
    ("batch_info_by_ids", {"status": "success", "users": None}),
])
def test_error_bodies_are_failures_and_not_cached(monkeypatch, http, part, body):
    _set_keys(monkeypatch)
    _override(monkeypatch, part, lambda response: _Response(body))

    result = _analyze()

    assert result["pump_info"].endswith("Twitter caller search incomplete")
    assert http["redis"].data == {}


@pytest.mark.parametrize("part", ["advanced_search", "batch_info_by_ids"])
def test_call_that_fails_every_retry_is_counted(monkeypatch, http, part):
    _set_keys(monkeypatch)
    seen = _override(monkeypatch, part, lambda response: _Response({}, 500))

    result = _analyze()

    assert len(seen) == (15 if part == "advanced_search" else 3)
    assert result["pump_info"].endswith("Twitter caller search incomplete")
    assert http["redis"].data == {}


@pytest.mark.parametrize("created", [T0, str(T0)])
def test_unix_timestamps_are_utc(monkeypatch, created):
    extractor = TwitterTweetExtractor(TwitterAPIKeyPool([]))
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        parsed = extractor._parse_tweet_timestamp(created)
    finally:
        monkeypatch.undo()
        time.tzset()
    assert parsed == datetime(2025, 6, 15, 15, 6, 40)


# -- Secrets -------------------------------------------------------------------

SECRET = "fake-secret-key"


@pytest.mark.parametrize("part, error", [
    ("token_creation_info", requests.exceptions.InvalidHeader(SECRET)),
    ("token_creation_info", RuntimeError(SECRET)),
    ("ohlcv", requests.exceptions.InvalidHeader(SECRET)),
    ("ohlcv", RuntimeError(SECRET)),
    ("advanced_search", requests.exceptions.InvalidHeader(SECRET)),
    ("advanced_search", RuntimeError(SECRET)),
    ("ohlcv", _Response({"success": False, "message": SECRET})),
    ("advanced_search", _Response({"status": "error", "msg": SECRET})),
    ("advanced_search", _Response({}, 500)),
])
def test_exception_and_error_text_is_never_logged_or_returned(
    monkeypatch, http, capsys, part, error
):
    _set_keys(monkeypatch)

    def fail(response):
        if isinstance(error, Exception):
            raise error
        error.text = SECRET
        return error

    _override(monkeypatch, part, fail)

    result = _analyze()

    output = capsys.readouterr()
    assert SECRET not in output.out + output.err
    assert SECRET not in json.dumps(result)


def test_birdeye_key_is_stripped():
    out = subprocess.run(
        [sys.executable, "-c", "from config import Config; print(repr(Config.BIRDEYE_API_KEY))"],
        env={**os.environ, "BIRDEYE_API_KEY": " fake-key\r\n"},
        capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip().endswith("'fake-key'")


# -- Wall clock ----------------------------------------------------------------

@pytest.mark.parametrize("hung", ["", "birdeye", "twitterapi"])
def test_request_stays_under_50_seconds_when_calls_hang(monkeypatch, http, hung):
    _set_keys(monkeypatch)
    now = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    fake_get = requests.get

    def timed_get(url, **kwargs):
        if hung and hung not in url:
            now[0] += 1
            return fake_get(url, **kwargs)
        now[0] += kwargs["timeout"]
        raise requests.exceptions.Timeout()

    monkeypatch.setattr(requests, "get", timed_get)
    service = token_analyzer.TokenAnalyzerService()

    for i in range(3):
        service.analyze_single_token({**TOKEN, "address": f"A{i}"}, i + 1, 3)

    assert now[0] < 50
    assert http["redis"].data == {}


# -- Request validation and limits ---------------------------------------------

@pytest.mark.parametrize("tokens", [
    "abc", {"ticker": "A"}, 5, ["abc"], [TOKEN, {"ticker": "A"}],
])
def test_malformed_tokens_rejected_before_any_call(monkeypatch, http, client, login, tokens):
    _set_keys(monkeypatch)

    response = _post(client, tokens, login("a"))

    assert response.status_code == 400
    assert "error" in response.get_json()
    assert http["calls"] == []


def test_unauthenticated_requests_do_not_use_a_users_allowance(monkeypatch, login):
    monkeypatch.setattr(Config, "RATELIMIT_STORAGE_URI", "memory://")
    client = _fresh_app(monkeypatch).test_client()
    forged = {"Authorization": "Bearer bad", "X-Forwarded-For": "203.0.113.9"}

    anonymous = [_post(client, [], forged).status_code for _ in range(8)]

    assert anonymous == [401] * 5 + [429] * 3
    assert [_post(client, [], login("a")).status_code for _ in range(5)] == [400] * 5
