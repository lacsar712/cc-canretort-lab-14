# -*- coding: utf-8 -*-
"""VENT-南糯04 · 试排影/旁证分屏读（先红）。"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("CANRETORT_DATA", str(ROOT / ".testdata_vent"))

import pytest  # noqa: E402

from db import connect, ensure_db, now_iso  # noqa: E402
from services import curve_svc, vent_svc  # noqa: E402

BATCH = "BATCH-南糯04-乙"
VENT_NO = "VENT-南糯04-乙"


def _reset(batch_no: str = BATCH) -> None:
    ensure_db()
    with connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM vent_seal WHERE batch_no=?", (batch_no,)).fetchall()]
        if ids:
            marks = ",".join("?" for _ in ids)
            conn.execute("DELETE FROM audit_log WHERE table_name='vent_seal' AND row_id IN (" + marks + ")", ids)
        conn.execute("DELETE FROM vent_seal WHERE batch_no=?", (batch_no,))
        cids = [r["id"] for r in conn.execute("SELECT id FROM retort_curve WHERE batch_no=?", (batch_no,)).fetchall()]
        if cids:
            marks = ",".join("?" for _ in cids)
            conn.execute("DELETE FROM audit_log WHERE table_name='retort_curve' AND row_id IN (" + marks + ")", cids)
        conn.execute("DELETE FROM retort_curve WHERE batch_no=?", (batch_no,))
        conn.commit()


def _make(status: str = "正式排气", batch_no: str = BATCH) -> dict:
    _reset(batch_no)
    return vent_svc.create_item(
        {"vent_no": VENT_NO, "batch_no": batch_no, "seal_bar": 1.8, "status": status, "note": "夹具"},
        "工艺师甲",
    )


def _insert_legacy_trial(batch_no: str = BATCH) -> None:
    ts = now_iso()
    with connect() as conn:
        conn.execute(
            "INSERT INTO vent_seal(vent_no, batch_no, seal_bar, status, note, actor, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (VENT_NO + "-影", batch_no, 1.2, "试排", "旧影", "工艺师乙", ts, ts),
        )
        conn.commit()


def _counts(batch_no: str = BATCH) -> tuple[int, int]:
    with connect() as conn:
        trial = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=? AND status='试排'", (batch_no,)
        ).fetchone()["c"]
        formal = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=? AND status='正式排气'", (batch_no,)
        ).fetchone()["c"]
    return int(trial), int(formal)


def test_trial_list_reads_reject_reason_on_formal_row():
    """拒因收在排气条：列表每行直接读拒因。"""
    item = _make("正式排气")
    rows = vent_svc.list_items(500)
    row = next(r for r in rows if r["id"] == item["id"])
    assert row["revert_blocked"] is True
    assert row["reject_reason"] and "禁回试排" in row["reject_reason"]

    _reset()
    trial = _make("试排")
    rows = vent_svc.list_items(500)
    row = next(r for r in rows if r["id"] == trial["id"])
    assert row["revert_blocked"] is False
    assert row["reject_reason"] in (None, "")


def test_trial_detail_chips_never_both_green():
    """定档芯片与试排影不得同屏绿。"""
    item = _make("正式排气")
    _insert_legacy_trial()
    d = vent_svc.detail(item["id"])
    chips = {c["key"]: c for c in d["chips"]}
    assert chips["formal_seal"]["green"] is False
    assert chips["trial_shadow"]["green"] is False
    assert d["shadow_conflict"] is True


def test_trial_grouped_read_keeps_formal_and_trial_apart():
    """定档后排气读引用拆开正式排气与试排，不得并成一行。"""
    item = _make("正式排气")
    _insert_legacy_trial()
    g = vent_svc.grouped_read(BATCH)
    formal_ids = {r["id"] for r in g["formal"]}
    trial_ids = {r["id"] for r in g["trial"]}
    assert item["id"] in formal_ids
    assert trial_ids
    assert formal_ids.isdisjoint(trial_ids)
    assert g["shadow_conflict"] is True
    assert g["split"] is True


def test_trial_guard_report_four_checks():
    """验核只看试排行不增、拒因收在排气条、正式排气档不退色、同窗禁叠双份。"""
    item = _make("正式排气")
    before_trial, before_formal = _counts()
    with pytest.raises(ValueError):
        vent_svc.update_status(item["id"], "试排", "工艺师乙")
    report = vent_svc.revert_guard_report(BATCH, before_trial, before_formal)
    assert report["trial_row_not_increased"] is True
    assert report["reject_reason_in_vent_bar"] is True
    assert report["formal_status_not_faded"] is True
    assert report["same_window_no_duplicate"] is True
    assert report["ok"] is True


def test_trial_two_workers_same_window_revert_do_not_stack_shadows():
    """双工艺同窗回改不得叠出双试排。"""
    item = _make("正式排气")
    before_trial, _ = _counts()
    for actor in ("工艺师甲", "工艺师乙"):
        with pytest.raises(ValueError):
            vent_svc.update_status(item["id"], "试排", actor)
    after_trial, after_formal = _counts()
    assert after_trial == before_trial
    assert after_formal >= 1
    with connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) c FROM audit_log WHERE table_name='vent_seal' AND row_id=? AND action='reject'",
            (item["id"],),
        ).fetchone()["c"]
    assert n >= 1


def test_trial_curve_side_evidence_split_and_trial_blocks_curve():
    """曲线旁证分屏读：正式排气与试排分开；试排禁开杀菌曲线。"""
    _reset()
    vent_svc.create_item(
        {"vent_no": VENT_NO, "batch_no": BATCH, "seal_bar": 0.6, "status": "试排", "note": "试排夹具"},
        "工艺师甲",
    )
    curve = curve_svc.create_item(
        {"curve_no": "CV-南糯04-乙", "batch_no": BATCH, "target_c": 121.0, "status": "待开", "note": ""},
        "工艺师甲",
    )
    ref = curve_svc.vent_reference(BATCH)
    assert ref["split"] is True
    assert ref["formal"] == []
    assert len(ref["trial"]) == 1
    assert ref["formal_locked"] is False
    with pytest.raises(ValueError) as exc:
        curve_svc.update_status(curve["id"], "杀菌中", "工艺师乙")
    assert "试排禁开杀菌曲线" in str(exc.value)

    vent_svc.create_item(
        {"vent_no": VENT_NO, "batch_no": BATCH, "seal_bar": 1.8, "status": "正式排气", "note": "定档"},
        "工艺师甲",
    )
    ref = curve_svc.vent_reference(BATCH)
    assert len(ref["formal"]) == 1
    assert ref["formal_locked"] is True
    assert {r["id"] for r in ref["formal"]}.isdisjoint({r["id"] for r in ref["trial"]})
    got = curve_svc.update_status(curve["id"], "杀菌中", "工艺师甲")
    assert got["status"] == "杀菌中"
