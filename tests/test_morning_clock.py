"""Hosted scheduling boundaries. Python calendar months are 1-indexed."""
from datetime import datetime
from pathlib import Path
import json
import sys

import pytest

import check_capture_integrity as capture
import deliver_morning as delivery
from morning_clock import phase, run_mode
from nyse_sessions import last_completed_session

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


@pytest.mark.parametrize("stamp,stage,mode", [
    ("2026-11-30T23:29:00Z", "closed", "skip"),
    ("2026-11-30T23:30:00Z", "prices", "skip"),
    ("2026-12-01T00:30:00Z", "check", "check"),
    ("2026-12-01T00:59:59Z", "check", "check"),
    ("2026-12-01T01:00:00Z", "morning", "deliver"),
    ("2026-12-31T05:59:59Z", "morning", "deliver"),
    ("2026-12-31T06:00:00Z", "recovery", "deliver"),
    ("2026-12-31T16:00:00Z", "closed", "skip"),
    ("2027-01-01T01:00:00Z", "morning", "deliver"),
    ("2027-01-02T15:30:00Z", "recovery", "deliver"),
    ("2027-01-03T01:00:00Z", "closed", "skip"),
])
def test_actual_time_governs_delayed_events(stamp, stage, mode):
    now = datetime.fromisoformat(stamp)
    assert phase(now) == stage
    assert run_mode(now, False, False) == mode
    assert run_mode(now, True, False) == "check"
    assert run_mode(now, False, True) == "context"
    assert run_mode(now, True, True) == "check"


def test_only_single_price_lag_can_defer_an_ops_notice():
    price = "Price / NAV (live_track)"
    now = datetime.fromisoformat("2026-12-25T03:21:00Z")
    h = dict(feeds=[dict(feed=price, asOf="2026-12-23", level="stale")],
             messages=[price + " is 1 NYSE session behind (as of 2026-12-23; budget 0)."],
             benchmark_ok=True, consistency_ok=True, reconcile_ok=True)
    blob = dict(health=h, meta={"live_asOf":"2026-12-23"})
    v = dict(status="warn", lag=1, book_level="ok")
    assert capture.routine_price_wait(blob, v, now)
    assert not capture.routine_price_wait(blob, v, now.replace(hour=6))
    for override in (dict(lag=2), dict(status="fail"), dict(book_level="stale")):
        assert not capture.routine_price_wait(blob, {**v, **override}, now)
    for flag in ("benchmark_ok", "consistency_ok", "reconcile_ok"):
        assert not capture.routine_price_wait(dict(blob, health=dict(h, **{flag:False})), v, now)
    h["messages"].append("Other incident")
    assert not capture.routine_price_wait(blob, v, now)


@pytest.mark.parametrize("shared,done", [("sent", "true"), ("sending", "false"), (None, "false")])
def test_holiday_reuses_two_independent_receipts(monkeypatch, tmp_path, shared, done):
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls.fromisoformat("2026-12-26T06:00:00Z")
    assert last_completed_session(Clock.now(None)).isoformat() == "2026-12-24"
    class Ledger:
        def read(self, key):
            state = {"2026-12-24-report":"sent", "2026-12-24-shared-report":shared}[key]
            return ({"status":state} if state else None), None
    monkeypatch.setattr(delivery, "datetime", Clock)
    monkeypatch.setattr(delivery, "GitHubLedger", Ledger)
    monkeypatch.setattr(sys, "argv", ["deliver", "--check-ledger"])
    output = tmp_path / "check"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    delivery.main()
    assert output.read_text().strip() == "complete=" + done


def test_diagnostic_never_uses_mail_or_private_context(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected mail or ledger access")
    for name in ("fetch_context", "GitHubLedger", "send_smtp"):
        monkeypatch.setattr(delivery, name, forbidden)
    monkeypatch.setattr(sys, "argv", ["check", "--check-ready", "--output", str(tmp_path)])
    class Response:
        def json(self): return {"meta":{}, "equity":{"benchmarks":{}}}
        def raise_for_status(self): pass
    monkeypatch.setattr(delivery.requests, "get", lambda *a, **kw: Response())
    monkeypatch.setattr(delivery, "freshness", lambda *a: [])
    monkeypatch.setattr(delivery, "resolve_snapshot", lambda *a: {})
    monkeypatch.setattr(delivery, "changed_files", lambda *a: [])
    monkeypatch.setattr(delivery, "build", lambda *a, **kw: {"nav_date":"session","performance":["day"]})
    for available in (False, True):
        def combined(*args, **kwargs):
            assert kwargs["required_periods"] == ["day"]
            if not available:
                raise delivery.CombinedPending("Waiting")
            return {}
        monkeypatch.setattr(delivery, "fetch_combined", combined)
        delivery.main()
        assert json.loads((tmp_path / "check.json").read_text())["action"] == ("ready" if available else "pending")
    sys.argv.append("--send")
    with pytest.raises(ValueError):
        delivery.main()


def test_workflow_preserves_read_only_path_and_delivery_guards():
    mail = (WORKFLOWS / "morning_email.yml").read_text()
    monitor = (WORKFLOWS / "daily_monitor.yml").read_text()
    for cron in ("30 23 * * 1-5", "30 0 * * 2-6", "0,30 1-5 * * 2-6", "0 6 * * 2-6"):
        assert f"cron: '{cron}'" in monitor
    assert "steps.capture.outputs.routine_wait" in monitor
    assert "cron: '0,30 0-5 * * 2-6'" in mail
    assert "cron: '0 6-15 * * 2-6'" in mail
    assert "steps.clock.outputs.mode == 'check'" in mail
    assert mail.count("steps.clock.outputs.mode == 'deliver'") == 3
    assert "steps.guards.outcome == 'success'" in mail
    assert "cancel-in-progress: false" in mail and "--send --shared" in mail
