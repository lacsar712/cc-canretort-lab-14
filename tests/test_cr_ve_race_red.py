# -*- coding: utf-8 -*-
"""VENT-南糯04 · 争用：同窗回改禁叠双试排（先红）。"""
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("CANRETORT_DATA", str(ROOT / ".testdata_vent"))

from db import connect, ensure_db  # noqa: E402
from services import vent_svc  # noqa: E402

BATCH = "BATCH-南糯04-丙"
VENT_NO = "VENT-南糯04-丙"


def _reset() -> None:
    ensure_db()
    with connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM vent_seal WHERE batch_no=?", (BATCH,)).fetchall()]
        if ids:
            marks = ",".join("?" for _ in ids)
            conn.execute("DELETE FROM audit_log WHERE table_name='vent_seal' AND row_id IN (" + marks + ")", ids)
        conn.execute("DELETE FROM vent_seal WHERE batch_no=?", (BATCH,))
        conn.commit()


def _make() -> dict:
    _reset()
    return vent_svc.create_item(
        {"vent_no": VENT_NO, "batch_no": BATCH, "seal_bar": 1.8, "status": "正式排气", "note": "争用夹具"},
        "工艺师甲",
    )


def _counts() -> tuple[int, int]:
    with connect() as conn:
        trial = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=? AND status='试排'", (BATCH,)
        ).fetchone()["c"]
        formal = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=? AND status='正式排气'", (BATCH,)
        ).fetchone()["c"]
    return int(trial), int(formal)


def test_race_two_crafters_revert_formal_to_trial():
    item = _make()
    before = _counts()
    barrier = threading.Barrier(3)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(actor: str) -> None:
        barrier.wait()
        try:
            vent_svc.update_status(item["id"], "试排", actor)
            res = "ok"
        except ValueError as exc:
            res = "rejected:" + str(exc)
        except Exception as exc:  # sqlite 争用不得静默放行
            res = "error:" + type(exc).__name__
        with lock:
            outcomes.append(res)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pool.submit(worker, "工艺师甲")
        pool.submit(worker, "工艺师乙")
        barrier.wait()

    assert all(o.startswith("rejected:") for o in outcomes), outcomes
    assert _counts() == before, "同窗回改不得叠出试排行，正式排气档不得退色"
    with connect() as conn:
        rejects = conn.execute(
            "SELECT * FROM audit_log WHERE table_name='vent_seal' AND row_id=? AND action='reject'",
            (item["id"],),
        ).fetchall()
        trial = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=? AND status='试排'", (BATCH,)
        ).fetchone()["c"]
    assert rejects, "每次拒回刷须进排气审计账册"
    assert all("禁回试排" in r["detail"] for r in rejects)
    assert trial == 0


def test_race_shadow_trial_write_vs_formal_revert():
    """争用：偷写试排影与回改同时抢，不得留下任一试排。"""
    item = _make()
    before = _counts()
    barrier = threading.Barrier(3)
    outcomes: list[str] = []
    lock = threading.Lock()

    def revert() -> None:
        barrier.wait()
        try:
            vent_svc.update_status(item["id"], "试排", "工艺师甲")
            res = "ok"
        except ValueError as exc:
            res = "rejected:" + str(exc)
        with lock:
            outcomes.append(res)

    def shadow() -> None:
        barrier.wait()
        try:
            vent_svc.create_item(
                {"vent_no": VENT_NO + "-影", "batch_no": BATCH, "seal_bar": 1.2, "status": "试排", "note": "偷影"},
                "工艺师乙",
            )
            res = "ok"
        except ValueError as exc:
            res = "rejected:" + str(exc)
        with lock:
            outcomes.append(res)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pool.submit(revert)
        pool.submit(shadow)
        barrier.wait()

    assert all(o.startswith("rejected:") for o in outcomes), outcomes
    assert _counts() == before
    assert vent_svc.get_item(item["id"])["status"] == "正式排气"
