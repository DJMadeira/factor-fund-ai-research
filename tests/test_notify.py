"""Handy-Nachrichten: nur bei Ereignissen, ohne Beträge, und nie ein Absturz."""
from datetime import date

from hedgefund import notify
from hedgefund.config import Config
from hedgefund.journal import Journal
from hedgefund.models import OrderIntent

TUE, FRI = date(2026, 12, 15), date(2026, 12, 18)


def journal(*days):
    j = Journal(":memory:")
    for day, eq in days:
        j.db.execute("INSERT INTO equity (ts, day, equity, cash, exposure) VALUES (?,?,?,0,0)", (day, day, eq))
    j.db.commit()
    return j


def titles(j, summary, today=TUE, run_id=1):
    return [m.title for m in notify.build_messages(Config(), j, run_id, summary, today)]


def test_quiet_day_sends_nothing():
    assert titles(journal(("2026-12-14", 100_000), ("2026-12-15", 100_500)), {"action": "none"}) == []


def test_rebalance_lists_trades_vetoes_and_failed_orders_without_amounts():
    j = journal(("2026-12-15", 100_000))
    j.log_order(1, OrderIntent("AAA", "buy", 3, "x", 50.0, notional=1732.0), "submitted")
    j.log_order(1, OrderIntent("BBB", "sell", 3, "x", 50.0), "submitted")
    j.log_order(1, OrderIntent("CCC", "buy", 3, "x", 50.0), "failed: nope")
    msgs = notify.build_messages(Config(), j, 1, {"action": "full_rebalance", "vetoes": ["ZZZ"], "llm_limit": True}, TUE)
    assert [m.title for m in msgs] == ["Fonds umgebaut", "Orders fehlgeschlagen", "KI-Limit erreicht"]
    assert "Gekauft: AAA" in msgs[0].body and "Verkauft: BBB" in msgs[0].body and "ZZZ" in msgs[0].body
    assert "CCC" not in msgs[0].body and "CCC" in msgs[1].body
    assert not any("1732" in m.body or "100" in m.body for m in msgs)


def test_trend_switch_and_research_warning():
    j = journal(("2026-12-15", 100_000))
    j.log_research(1, "MAS", "core", "pending_acquisition", False, "WARNUNG (gehalten): Zitat", "{}")
    msgs = notify.build_messages(Config(), j, 1, {"action": "trend_switch", "regime": "on", "warnings": ["MAS"]}, TUE)
    assert [m.title for m in msgs] == ["Trend gedreht: aufwärts", "KI-Warnsignal bei MAS"]
    assert "URTH" in msgs[0].body and "Zitat" in msgs[1].body and msgs[1].priority == notify.HIGH


def test_big_move_and_drawdown_only_once():
    j = journal(("2026-12-11", 100_000), ("2026-12-14", 78_000), ("2026-12-15", 74_000))
    assert titles(j, {}) == ["Starke Bewegung: -5,1 %", "Depot -26,0 % unter Höchststand"]
    assert titles(j, {}) == ["Starke Bewegung: -5,1 %"]


def test_weekly_summary_on_friday_even_if_market_closed():
    j = journal(("2026-12-11", 100_000), ("2026-12-14", 101_000), ("2026-12-18", 102_000))
    msgs = notify.build_messages(Config(), j, 1, {"status": "market_closed"}, FRI)
    assert [m.title for m in msgs] == ["Wochenbericht Fonds"] and "+2,0 %" in msgs[0].body


def test_send_failure_is_swallowed_and_topic_stays_out_of_the_log(monkeypatch):
    logs = []

    def boom(*a, **k):
        raise ConnectionError("https://ntfy.sh/geheim")
    monkeypatch.setenv("NTFY_TOPIC", "geheim")
    monkeypatch.setattr(notify.requests, "post", boom)
    j = journal(("2026-12-18", 100_000))
    assert notify.notify_run(Config(), j, 1, {}, FRI, logs.append) == 0
    assert logs and not any("geheim" in x for x in logs)


def test_no_topic_means_no_request(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    monkeypatch.setattr(notify.requests, "post", lambda *a, **k: 1 / 0)
    assert notify.notify_run(Config(), journal(("2026-12-18", 1.0)), 1, {}, FRI) == 0
