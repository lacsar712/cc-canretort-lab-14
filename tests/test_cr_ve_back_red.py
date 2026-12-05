# -*- coding: utf-8 -*-
"""VENT-南糯04 · 定档正式排气禁回试排（先红）。"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("CANRETORT_DATA", str(ROOT / ".testdata_vent"))

import pytest  # noqa: E402

from db import connect, ensure_db  # noqa: E402
from services import policy, vent_svc  # noqa: E402

BATCH = "BATCH-南糯04-甲"
VENT_NO = "VENT-南糯04"


def _reset(batch_no: str) -> None:
    ensure_db()
    with connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM vent_seal WHERE batch_no=?", (batch_no,)).fetchall()]
        if ids:
            marks = ",".join("?" for _ in ids)
            conn.execute("DELETE FROM audit_log WHERE table_name='vent_seal' AND row_id IN (" + marks + ")", ids)
        conn.execute("DELETE FROM vent_seal WHERE batch_no=?", (batch_no,))
        conn.commit()


def _make(status: str = "正式排气", batch_no: str = BATCH) -> dict:
    _reset(batch_no)
    return vent_svc.create_item(
        {
            "vent_no": VENT_NO,
            "batch_no": batch_no,
            "seal_bar": 1.8,
            "status": status,
            "note": "定档夹具",
        },
        "工艺师甲",
    )


def _trial_rows(batch_no: str) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=? AND status='试排'", (batch_no,)
        ).fetchone()["c"]


def test_back_formal_to_trial_must_be_rejected():
    """失败测甲：定档正式排气若仍写出试排，此测必红。"""
    item = _make("正式排气")
    before = _trial_rows(BATCH)

    with pytest.raises(ValueError) as exc:
        vent_svc.update_status(item["id"], "试排", "工艺师乙")

    assert "禁回试排" in str(exc.value)
    after = vent_svc.get_item(item["id"])
    assert after is not None
    assert after["status"] == "正式排气"  # 正式排气档不退色
    assert _trial_rows(BATCH) == before     # 试排行不增

    by_status = vent_svc.summarize()["by_status"]
    assert by_status.get("正式排气", 0) >= 1


def test_back_reject_is_written_into_vent_audit_ledger():
    """定档排气键捺进排气审计账册，当场拒回刷。"""
    item = _make("正式排气")
    with pytest.raises(ValueError):
        vent_svc.update_status(item["id"], "试排", "工艺师乙")

    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log WHERE table_name='vent_seal' AND row_id=? AND action='reject'",
            (item["id"],),
        ).fetchall()
    assert rows, "拒回刷必须落入排气审计账册"
    assert "禁回试排" in rows[-1]["detail"]


def test_back_trial_row_cannot_be_written_as_shadow_of_formal():
    """定档后不得另写试排影：正式排气批次上新建试排行须拒。"""
    item = _make("正式排气")
    before = _trial_rows(BATCH)

    with pytest.raises(ValueError) as exc:
        vent_svc.create_item(
            {
                "vent_no": "VENT-南糯04-影",
                "batch_no": BATCH,
                "seal_bar": 1.2,
                "status": "试排",
                "note": "偷写试排影",
            },
            "工艺师乙",
        )

    assert "禁回试排" in str(exc.value)
    assert _trial_rows(BATCH) == before
    assert vent_svc.get_item(item["id"])["status"] == "正式排气"


def test_back_policy_blocks_only_formal_to_trial():
    """工艺席只挡正式档回改试排。"""
    assert policy.reject_reason("vent_seal", "正式排气", "试排")
    assert policy.reject_reason("vent_seal", "试排", "正式排气") is None

    trial = _make("试排")
    got = vent_svc.update_status(trial["id"], "正式排气", "工艺师甲")
    assert got["status"] == "正式排气"
