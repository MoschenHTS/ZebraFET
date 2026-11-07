"""
test_update_checker.py — a bad GitHub response must never break start-up.
"""
import http.client
import json

import pytest

from src.core import update_checker


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return self._payload if isinstance(self._payload, bytes) else json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _serve(monkeypatch, payload=None, error=None):
    def fake_urlopen(*_args, **_kwargs):
        if error is not None:
            raise error
        return _Response(payload)
    monkeypatch.setattr(update_checker.urllib.request, "urlopen", fake_urlopen)


def test_newer_release_is_reported(monkeypatch):
    monkeypatch.setattr(update_checker, "APP_VERSION", "2.3.0")
    _serve(monkeypatch, {"tag_name": "v2.4.0", "html_url": "https://x", "body": "notes"})
    info = update_checker.check_for_update()
    assert (info.version, info.release_url, info.release_notes) == ("2.4.0", "https://x", "notes")


def test_same_release_with_a_shorter_tag_is_not_an_update(monkeypatch):
    monkeypatch.setattr(update_checker, "APP_VERSION", "2.3.0")
    _serve(monkeypatch, {"tag_name": "v2.3"})
    assert update_checker.check_for_update() is None


@pytest.mark.parametrize("payload", [
    {"tag_name": None},
    {},
    ["not", "an", "object"],
    {"tag_name": 5},
    {"tag_name": "nightly"},
    b"\xff\xfe not utf-8",
    b"{broken json",
])
def test_malformed_responses_are_ignored(monkeypatch, payload):
    _serve(monkeypatch, payload)
    assert update_checker.check_for_update() is None


@pytest.mark.parametrize("error", [
    http.client.IncompleteRead(b"partial"),
    TimeoutError("slow"),
    ConnectionResetError("dropped"),
])
def test_network_failures_are_ignored(monkeypatch, error):
    _serve(monkeypatch, error=error)
    assert update_checker.check_for_update() is None


def test_null_notes_and_url_become_empty_strings(monkeypatch):
    monkeypatch.setattr(update_checker, "APP_VERSION", "2.3.0")
    _serve(monkeypatch, {"tag_name": "v2.4.0", "html_url": None, "body": None})
    info = update_checker.check_for_update()
    assert info.release_url == "" and info.release_notes == ""
