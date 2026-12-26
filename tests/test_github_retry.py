"""Simulate the GitHub failure paths without sleeping, publishing or sending email."""
from io import BytesIO
from pathlib import Path
import ssl
import subprocess
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

import github_retry
import publish_monitor
import source_revision
import sources


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    waits = []
    monkeypatch.setattr(github_retry.time, "sleep", waits.append)
    return waits


def http(code, headers=None):
    return HTTPError("https://example.invalid", code, "error", headers or {}, None)


def test_raw_503_then_success_keeps_pinned_url(monkeypatch, sleeps):
    url = "https://raw.githubusercontent.com/owner/engine/" + "a"*40 + "/data/risk_overlay.json"
    get = Mock(side_effect=[http(503), URLError(TimeoutError()), BytesIO(b"{}")])
    monkeypatch.setattr(github_retry.urllib.request, "urlopen", get)
    assert sources._fetch_url(url) == b"{}"
    assert [c.args for c in get.call_args_list] == [(url,)] * 3
    assert sleeps == [5, 15]


def test_api_exhaustion_propagates_final_error(monkeypatch, sleeps):
    get = Mock(side_effect=[http(500), http(502), http(503), http(504)])
    monkeypatch.setattr(github_retry.urllib.request, "urlopen", get)
    with pytest.raises(HTTPError) as err:
        source_revision.api_json("https://api.github.com/repos/owner/engine")
    assert err.value.code == 504 and get.call_count == 4
    assert sleeps == [5, 15, 45]


@pytest.mark.parametrize("error", [http(401), http(403), http(404), ValueError("bad blob"),
                                   URLError(ssl.SSLCertVerificationError())])
def test_permanent_error_stops_immediately(error, sleeps):
    operation = Mock(side_effect=error)
    with pytest.raises(type(error)):
        github_retry.retry(operation, "test")
    assert operation.call_count == 1 and not sleeps


@pytest.mark.parametrize("code", [403, 429])
def test_rate_limit_wait(code, sleeps):
    operation = Mock(side_effect=[http(code, {"Retry-After":"30"}), True])
    assert github_retry.retry(operation, "test")
    assert sleeps == [30]


def cli_error(message):
    return subprocess.CalledProcessError(1, ["command"], stderr=message)


def test_pages_rechecks_ambiguous_post(monkeypatch, sleeps):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/monitor")
    run = Mock(side_effect=["new", "built old", cli_error("gh: bad gateway (HTTP 502)"),
                            "building new"])
    monkeypatch.setattr(publish_monitor, "command", run)
    publish_monitor.pages()
    assert sum("POST" in c.args for c in run.call_args_list) == 1
    assert run.call_count == 4 and sleeps == [5]


def test_push_retries_transport_and_rebases_only_on_conflict(monkeypatch, sleeps):
    run = Mock(side_effect=[cli_error("error: RPC failed; HTTP 503"),
                            cli_error("[rejected] (fetch first)"),
                            cli_error("Could not resolve host: github.com"), "", ""])
    monkeypatch.setattr(publish_monitor, "command", run)
    publish_monitor.push()
    assert [c.args[1] for c in run.call_args_list] == ["push","push","pull","pull","push"]
    assert sleeps == [5, 5]


def test_failure_email_stays_after_publication_guards():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/daily_monitor.yml").read_text()
    before, alert = workflow.split("- name: Email failure alert")
    assert "publish_monitor.py push" in before and "publish_monitor.py pages" in before
    assert alert.strip().startswith("if: failure()")


def test_git_503_exhaustion_never_rebases(monkeypatch, sleeps):
    run = Mock(side_effect=cli_error("fatal: The requested URL returned error: 503"))
    monkeypatch.setattr(publish_monitor, "command", run)
    with pytest.raises(subprocess.CalledProcessError):
        publish_monitor.push()
    assert [c.args[1] for c in run.call_args_list] == ["push"] * 4
    assert sleeps == [5, 15, 45]


def test_git_permission_failure_stops_immediately(monkeypatch, sleeps):
    run = Mock(side_effect=cli_error("fatal: The requested URL returned error: 403"))
    monkeypatch.setattr(publish_monitor, "command", run)
    with pytest.raises(subprocess.CalledProcessError):
        publish_monitor.push()
    assert run.call_count == 1 and not sleeps
