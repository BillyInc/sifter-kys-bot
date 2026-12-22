"""Tests for loading TwitterAPI.io credentials from the environment. All values are fake."""
import json

import pytest

from twitter.api_keys import ENV_VAR, TwitterKeysConfigError, load_api_keys
from twitter.tweet_extractor import TwitterTweetExtractor
from twitter.twitter_api_pool import TwitterAPIKeyPool


@pytest.mark.parametrize("value", [None, "", "   ", "[]"])
def test_unset_or_empty_gives_no_keys(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(ENV_VAR, value)
    assert load_api_keys() == []


def test_loads_entries_and_labels_unnamed_ones(monkeypatch):
    monkeypatch.setenv(ENV_VAR, json.dumps([
        {"user_id": "fake-user-a", "api_key": "fake-key-a", "name": "primary"},
        {"user_id": "fake-user-b", "api_key": "fake-key-b"},
    ]))
    assert load_api_keys() == [
        {"user_id": "fake-user-a", "api_key": "fake-key-a", "name": "primary"},
        {"user_id": "fake-user-b", "api_key": "fake-key-b", "name": "key-2"},
    ]


@pytest.mark.parametrize("raw", [
    "[{'api_key': 'fake-sensitive'}]",
    '{"api_key": "fake-sensitive"}',
    '["fake-sensitive"]',
    '[{"api_key": "fake-sensitive"}]',
    '[{"user_id": "fake-sensitive", "api_key": ""}]',
    '[{"user_id": "u", "api_key": "fake-sensitive", "name": 1}]',
])
def test_malformed_value_raises_without_echoing_it(monkeypatch, raw):
    monkeypatch.setenv(ENV_VAR, raw)
    with pytest.raises(TwitterKeysConfigError) as excinfo:
        load_api_keys()
    assert ENV_VAR in str(excinfo.value)
    assert "fake-sensitive" not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ or excinfo.value.__context__ is None


def test_empty_pool_reports_missing_config_on_call(capsys):
    extractor = TwitterTweetExtractor(TwitterAPIKeyPool([]))
    assert extractor._make_request("/twitter/user/last_tweets") is None
    assert ENV_VAR in capsys.readouterr().out


def test_loaded_keys_rotate_through_pool(monkeypatch):
    monkeypatch.setenv(ENV_VAR, json.dumps([
        {"user_id": "u1", "api_key": "fake-1"},
        {"user_id": "u2", "api_key": "fake-2"},
    ]))
    pool = TwitterAPIKeyPool(load_api_keys())
    assert [pool.get_next_key()["api_key"] for _ in range(3)] == ["fake-1", "fake-2", "fake-1"]
