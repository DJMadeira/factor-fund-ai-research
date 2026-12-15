"""Push-Nachrichten aufs Handy über ntfy (https://ntfy.sh, kostenlos, ohne Konto).

Aktiv, sobald NTFY_TOPIC in der .env steht. Der Topic-Name wirkt wie ein Passwort: Wer ihn kennt, kann mitlesen.
Deshalb stehen in den Nachrichten nur Prozentwerte und Aktienkürzel, keine Beträge und keine Kontodaten.

Gemeldet werden nur echte Ereignisse (Umbau, Trend-Wechsel, Veto, Warnsignal, Fehler, starke Schwankung)
und freitags ein Wochenbericht, der zugleich zeigt, dass der Server noch läuft. Einen Absturz des Laufs
meldet run_daily.sh, damit das auch bei kaputtem Python ankommt.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, timedelta

import requests

HIGH, NORMAL, LOW = 4, 3, 2


@dataclass
class Message:
    title: str
    body: str
    priority: int = NORMAL
    tags: list[str] = field(default_factory=list)


def send(msg: Message, log=print) -> bool:
    """Sendet eine Nachricht. Ein Fehler hier darf den Fonds nie stören."""
    topic = os.getenv("NTFY_TOPIC", "").strip()
    if not topic:
        return False
    server = os.getenv("NTFY_SERVER", "").strip() or "https://ntfy.sh"
    try:
        r = requests.post(server, timeout=15, json={
            "topic": topic, "title": msg.title, "message": msg.body[:3500],
            "priority": msg.priority, "tags": msg.tags})
        r.raise_for_status()
        return True
    except Exception as ex:
        # Nur die Fehlerart: Der volle Text könnte den Topic-Namen ins Log schreiben.
        log(f"[Hinweis] Handy-Nachricht nicht gesendet ({type(ex).__name__})")
        return False


def _pct(x: float) -> str:
    return f"{x * 100:+.1f} %".replace(".", ",")


def _orders(journal, run_id: int) -> tuple[list[str], list[str], list[str]]:
    buys, sells, failed = [], [], []
    for r in journal.query("SELECT symbol, side, status FROM orders WHERE run_id=? ORDER BY id", (run_id,)):
        if r["status"].startswith("failed"):
            failed.append(r["symbol"])
        else:
            (buys if r["side"] == "buy" else sells).append(r["symbol"])
    return buys, sells, failed


def build_messages(cfg, journal, run_id: int, summary: dict, today: date) -> list[Message]:
    """Übersetzt einen Lauf in Nachrichten. Ein ruhiger Tag ergibt keine."""
    nc, fc = cfg.notify, cfg.fund
    out: list[Message] = []
    buys, sells, failed = _orders(journal, run_id)
    trades = "\n".join(t for t in (f"Gekauft: {', '.join(buys)}" if buys else "",
                                   f"Verkauft: {', '.join(sells)}" if sells else "") if t)
    action = summary.get("action")
    if action == "full_rebalance":
        body = trades or "Keine Orders nötig."
        if summary.get("vetoes"):
            body += f"\nVon der KI blockiert: {', '.join(summary['vetoes'])}"
        out.append(Message("Fonds umgebaut", body, NORMAL, ["arrows_counterclockwise"]))
    elif action == "trend_switch":
        up = summary.get("regime") == "on"
        out.append(Message(f"Trend gedreht: {'aufwärts' if up else 'abwärts'}",
                           f"Trend-Schicht jetzt in {fc.trend.risk_on if up else fc.trend.risk_off}.\n{trades}".strip(),
                           NORMAL, ["chart_with_upwards_trend" if up else "chart_with_downwards_trend"]))
    elif trades:
        out.append(Message("Freies Geld angelegt", trades, LOW, ["moneybag"]))
    if failed:
        out.append(Message("Orders fehlgeschlagen", f"Betroffen: {', '.join(failed)}. Bitte ins Protokoll schauen.",
                           HIGH, ["warning"]))

    latest = journal.latest_research()
    for s in summary.get("warnings", []):
        out.append(Message(f"KI-Warnsignal bei {s}",
                           f"{latest[s]['summary'][:600]}\n\nDer Fonds verkauft nicht automatisch.", HIGH, ["warning"]))
    if summary.get("llm_limit") and action == "full_rebalance":
        out.append(Message("KI-Limit erreicht", "Ein Teil der Käufe lief ohne KI-Prüfung. Der Fonds holt sie nach.",
                           NORMAL, ["hourglass"]))

    series = [(date.fromisoformat(r["day"]), r["equity"]) for r in journal.equity_series()]
    if not series:
        return out
    now = series[-1][1]
    if len(series) >= 2 and series[-1][0] == today:
        move = now / series[-2][1] - 1
        if abs(move) >= nc.move_alert_pct:
            out.append(Message(f"Starke Bewegung: {_pct(move)}",
                               f"Veränderung seit dem letzten Lauf am {series[-2][0]:%d.%m.}.",
                               HIGH if move < 0 else NORMAL, ["rotating_light" if move < 0 else "rocket"]))

    drawdown = 1 - now / (journal.peak_equity() or now)
    if drawdown > fc.risk.drawdown_alert_pct:
        if not journal.get_state("drawdown_notified", False):     # nur einmal je Absturz melden
            out.append(Message(f"Depot {_pct(-drawdown)} unter Höchststand",
                               "Die Regeln laufen weiter, es gibt keine Zwangsverkäufe.", HIGH, ["rotating_light"]))
            journal.set_state("drawdown_notified", True)
    elif journal.get_state("drawdown_notified", False) and drawdown < fc.risk.drawdown_alert_pct / 2:
        journal.set_state("drawdown_notified", False)

    if nc.weekly_summary and today.weekday() == 4:
        monday = today - timedelta(days=4)
        before = [e for d, e in series if d < monday]
        base = before[-1] if before else series[0][1]
        open_ = sum(r["red_flag"] in ("unchecked", "error") for r in latest.values())
        body = (f"Diese Woche: {_pct(now / base - 1)}\nSeit Start: {_pct(now / series[0][1] - 1)}\n"
                f"Trend: {'aufwärts' if journal.get_state('regime') == 'on' else 'abwärts'}")
        if open_:
            body += f"\nOffene KI-Prüfungen: {open_}"
        out.append(Message("Wochenbericht Fonds", body, LOW, ["bar_chart"]))
    return out


def notify_run(cfg, journal, run_id: int, summary: dict, today: date | None = None, log=print) -> int:
    """Baut und sendet die Nachrichten eines Laufs. Gibt die Zahl der gesendeten zurück, wirft nie."""
    if not cfg.notify.enabled or not os.getenv("NTFY_TOPIC", "").strip():
        return 0
    try:
        msgs = build_messages(cfg, journal, run_id, summary, today or date.today())
    except Exception as ex:
        log(f"[Hinweis] Handy-Nachrichten nicht erstellt: {ex}")
        return 0
    sent = sum(send(m, log) for m in msgs)
    if msgs:
        log(f"Handy-Nachrichten: {sent} von {len(msgs)} gesendet")
    return sent
