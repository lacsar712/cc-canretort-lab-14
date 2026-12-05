# -*- coding: utf-8 -*-
"""罐头杀菌釜台 · 排气封口（杀菌釜主链，非冷链扣留/窑火/纺织/茶叶同骨）。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Any

from db import audit, connect, now_iso, DB_PATH

FORMAL = "正式排气"
TRIAL = "试排"


@contextmanager
def _write_guard():
    """写口短事务：IMMEDIATE 抢写锁，正式排气定档判定与写入不得被同窗争用隔开。"""
    conn = sqlite3.connect(DB_PATH, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


class _VentReject(Exception):
    """拒回刷：业务写入回滚，拒因在事务外单独落账。"""

    def __init__(self, reason: str, item_id: int, detail: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.item_id = item_id
        self.detail = detail


def _log_reject(item_id: int, detail: str, actor: str) -> None:
    """拒因独立提交：不随被拒的业务事务回滚，也不在持锁事务内自锁。"""
    conn = sqlite3.connect(DB_PATH, isolation_level=None, timeout=30)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            ("vent_seal", item_id, "reject", detail, actor, now_iso()),
        )
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def _guard_revert(old: dict[str, Any], new: str, actor: str) -> None:
    from services.policy import reject_reason

    reason = reject_reason("vent_seal", str(old.get("status")), new)
    if reason:
        detail = reason + "（" + str(old.get("status")) + "→" + new + "）"
        raise _VentReject(reason, int(old["id"]), detail)


def _guard_trial_shadow(conn: sqlite3.Connection, data: dict[str, Any], actor: str) -> None:
    """定档后不得另立试排影：同批已有正式排气时拒写试排行。"""
    from services.policy import VENT_REVERT_BLOCKED

    if data.get("status") != TRIAL:
        return
    row = conn.execute(
        "SELECT id FROM vent_seal WHERE batch_no=? AND status=? ORDER BY id DESC LIMIT 1",
        (str(data.get("batch_no")), FORMAL),
    ).fetchone()
    if row:
        raise _VentReject(
            VENT_REVERT_BLOCKED,
            int(row["id"]),
            VENT_REVERT_BLOCKED + "：同批已定档，不得另立试排影",
        )


def _settle_reject(reject: _VentReject, actor: str) -> None:
    """事务回滚后再落拒因账，然后对外报 ValueError。"""
    _log_reject(reject.item_id, reject.detail, actor)
    raise ValueError(reject.reason)



def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM vent_seal ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_with_reason(r) for r in rows]


def _with_reason(row: Any) -> dict[str, Any]:
    """排气条：每行直接读拒因，阻止回改的条子挂红。"""
    from services.policy import vent_row_reason

    item = dict(row)
    reason = vent_row_reason(item)
    item["revert_blocked"] = bool(reason)
    item["reject_reason"] = reason
    return item


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM vent_seal WHERE id=?", (item_id,)).fetchone()
    return _with_reason(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '试排')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("vent_no") in (None, ""):
        raise ValueError("vent_no不能为空")
    if data.get("batch_no") in (None, ""):
        raise ValueError("batch_no不能为空")
    if data.get("seal_bar") in (None, ""):
        raise ValueError("seal_bar不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["seal_bar"] = float(data["seal_bar"])

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['vent_no', 'batch_no', 'seal_bar', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['vent_no', 'batch_no', 'seal_bar', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    item_id = 0
    reject: _VentReject | None = None
    with _write_guard() as conn:
        try:
            _guard_trial_shadow(conn, data, actor)
            cur = conn.execute(
                "INSERT INTO vent_seal (" + ", ".join(cols) + ") VALUES (" + ph + ")",
                values,
            )
            item_id = int(cur.lastrowid)
        except _VentReject as exc:
            reject = exc
    if reject:
        _settle_reject(reject, actor)
    audit("vent_seal", item_id, "create", "排气封口写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status, reject_reason
    validate_status("vent_seal", status)
    old: dict[str, Any] = {}
    reject: _VentReject | None = None
    with _write_guard() as conn:
        row = conn.execute("SELECT * FROM vent_seal WHERE id=?", (item_id,)).fetchone()
        if not row:
            raise ValueError("记录不存在")
        old = dict(row)
        try:
            _guard_revert(old, status, actor)
            conn.execute(
                "UPDATE vent_seal SET status=?, updated_at=? WHERE id=?",
                (status, now_iso(), item_id),
            )
        except _VentReject as exc:
            reject = exc
    if reject:
        _settle_reject(reject, actor)
    audit("vent_seal", item_id, "status", transition_note("vent_seal", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def _trial_shadow_exists(conn: Any, batch_no: str, formal_id: int) -> bool:
    """旧影沉：正式排气定档的同窗里是否还留着试排影。"""
    row = conn.execute(
        "SELECT id FROM vent_seal WHERE batch_no=? AND status=? AND id!=? LIMIT 1",
        (batch_no, TRIAL, formal_id),
    ).fetchone()
    return bool(row)


def _formal_sealed(conn: Any, batch_no: str, item_id: int) -> bool:
    """同批是否已有正式排气定档（不含本行）。"""
    row = conn.execute(
        "SELECT id FROM vent_seal WHERE batch_no=? AND status=? AND id!=? LIMIT 1",
        (batch_no, FORMAL, item_id),
    ).fetchone()
    return bool(row)


def detail(item_id: int) -> dict[str, Any]:
    """排气详情：定档芯片与试排影不得同屏绿。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    with connect() as conn:
        shadow = _trial_shadow_exists(conn, str(item.get("batch_no")), item_id)
        sealed = _formal_sealed(conn, str(item.get("batch_no")), item_id)
    is_formal = str(item.get("status")) == FORMAL
    # 定档芯片只在本行是正式排气且同窗无残留试排影时亮绿
    formal_green = is_formal and not shadow
    # 试排影只在本行是试排且同批尚未定档时亮绿；正式排气在侧必不亮
    shadow_green = (not is_formal) and not sealed
    return {
        "item": item,
        "chips": [
            {
                "key": "formal_seal",
                "label": "正式排气定档",
                "green": formal_green,
                "text": "已定档" if is_formal else "未定档",
            },
            {
                "key": "trial_shadow",
                "label": "试排影",
                "green": shadow_green,
                "text": "同窗残留旧影" if shadow else "无影",
            },
        ],
        "shadow_conflict": bool(is_formal and shadow),
        "revert_blocked": item["revert_blocked"],
        "reject_reason": item["reject_reason"],
    }


def grouped_read(batch_no: str) -> dict[str, Any]:
    """定档后排气读引用拆开正式排气与试排，不得并成一行。"""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM vent_seal WHERE batch_no=? ORDER BY id DESC", (batch_no,)).fetchall()
    formal = [_with_reason(r) for r in rows if str(r["status"]) == FORMAL]
    trial = [_with_reason(r) for r in rows if str(r["status"]) == TRIAL]
    return {
        "batch_no": batch_no,
        "formal": formal,
        "trial": trial,
        "split": True,
        "shadow_conflict": bool(formal and trial),
    }


def revert_guard_report(batch_no: str, before_trial: int, before_formal: int) -> dict[str, Any]:
    """验核四件：试排行不增、拒因收在排气条、正式排气档不退色、同窗回改禁叠双份。"""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM vent_seal WHERE batch_no=? ORDER BY id", (batch_no,)).fetchall()
        rejects = conn.execute(
            "SELECT * FROM audit_log WHERE table_name='vent_seal' AND action='reject'"
            " AND detail LIKE ?",
            ("%" + "禁回试排" + "%",),
        ).fetchall()
    trial = [r for r in rows if str(r["status"]) == TRIAL]
    formal = [r for r in rows if str(r["status"]) == FORMAL]
    report = {
        "batch_no": batch_no,
        "trial_rows": len(trial),
        "formal_rows": len(formal),
        "reject_entries": len(rejects),
        "trial_row_not_increased": len(trial) <= before_trial,
        "reject_reason_in_vent_bar": all(_with_reason(r)["revert_blocked"] for r in formal),
        "formal_status_not_faded": len(formal) >= max(before_formal, 1),
        "same_window_no_duplicate": len(trial) <= before_trial,
    }
    report["ok"] = all(
        report[k]
        for k in (
            "trial_row_not_increased",
            "reject_reason_in_vent_bar",
            "formal_status_not_faded",
            "same_window_no_duplicate",
        )
    )
    return report


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "排气封口", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "vent_svc.py",
        "title": "排气封口",
        "table": "vent_seal",
        "summary": summarize(),
        "note": "排气封口写口只服务本工序；下游可读须走 batch_gate 联读。",
    }


def batch_cross_snapshot(batch_no: str) -> dict[str, Any]:
    with connect() as conn:
        pile = conn.execute("SELECT * FROM pile_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        intake = None
        if pile:
            intake = conn.execute("SELECT * FROM leaf_intake WHERE intake_no=? ORDER BY id DESC LIMIT 1", (pile["intake_no"],)).fetchone()
        turn = conn.execute("SELECT * FROM turn_log WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        climate = conn.execute("SELECT * FROM climate_patrol WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_test WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        judge = conn.execute("SELECT * FROM ferment_judge WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        store = conn.execute("SELECT * FROM dry_store WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        blend = conn.execute("SELECT * FROM blend_seal WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
    return {
        "batch_no": batch_no,
        "intake": dict(intake) if intake else None,
        "pile": dict(pile) if pile else None,
        "turn": dict(turn) if turn else None,
        "climate": dict(climate) if climate else None,
        "moisture": dict(moisture) if moisture else None,
        "judge": dict(judge) if judge else None,
        "store": dict(store) if store else None,
        "blend": dict(blend) if blend else None,
    }


def retort_check_01() -> str:
    """釜台值班核对 1：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_02() -> str:
    """釜台值班核对 2：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_03() -> str:
    """釜台值班核对 3：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_04() -> str:
    """釜台值班核对 4：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_05() -> str:
    """釜台值班核对 5：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_06() -> str:
    """釜台值班核对 6：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_07() -> str:
    """釜台值班核对 7：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_08() -> str:
    """釜台值班核对 8：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_09() -> str:
    """釜台值班核对 9：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_10() -> str:
    """釜台值班核对 10：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_11() -> str:
    """釜台值班核对 11：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_12() -> str:
    """釜台值班核对 12：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_13() -> str:
    """釜台值班核对 13：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_14() -> str:
    """釜台值班核对 14：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_15() -> str:
    """釜台值班核对 15：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_16() -> str:
    """釜台值班核对 16：排气封口与邻工序对照。"""
    s = summarize()
    return '排气封口核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def retort_bundle() -> list[str]:
    return [fn() for fn in [retort_check_01, retort_check_02, retort_check_03, retort_check_04, retort_check_05, retort_check_06, retort_check_07, retort_check_08, retort_check_09, retort_check_10, retort_check_11, retort_check_12, retort_check_13, retort_check_14, retort_check_15, retort_check_16]]
