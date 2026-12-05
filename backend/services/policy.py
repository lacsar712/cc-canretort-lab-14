# -*- coding: utf-8 -*-
"""杀菌釜状态策略（罐头杀菌语义，非冷链扣留/放行/渥堆同骨）。"""
from __future__ import annotations

from typing import Any

ALLOWED_STATUS = {
    "can_batch": {"草稿", "齐套", "已出库"},
    "vent_seal": {"试排", "正式排气"},
    "retort_curve": {"待开", "杀菌中", "已闭档"},
    "f0_total": {"未计", "未达", "已达标"},
    "cool_depress": {"降压中", "已稳温"},
    "qc_inspection": {"待抽", "未过", "已过"},
    "hold_incubation": {"进行中", "已通过", "失败"},
    "out_cert": {"草稿", "已签发", "作废"},
}

PAGE_HINTS = {
    "cans": "装罐草稿不得开排气封口。",
    "vents": "试排不得开杀菌曲线；正式排气定档后禁回试排。",
    "curves": "杀菌中禁改目标温度；未闭档不得计 F0。",
    "fzeros": "F0 未达禁开冷却减压。",
    "cools": "冷却未稳禁商检抽样。",
    "inspections": "商检未过禁开保温试验。",
    "incubations": "保温失败禁签发合格单。",
    "certificates": "草稿合格单不得冒充已签发。",
}

MIN_F0 = 12.0
MIN_COOL_HOURS = 6.0

# 定档正式排气后禁回试排（VENT-南糯04）。只挡正式档回改试排，其余流转不挡。
FORMAL_VENT = "正式排气"
TRIAL_VENT = "试排"
VENT_REVERT_BLOCKED = "正式排气已定档，禁回试排"


def validate_status(table: str, status: str) -> None:
    allowed = ALLOWED_STATUS.get(table)
    if not allowed:
        raise ValueError(f"未知表 {table}")
    if status not in allowed:
        raise ValueError(f"状态「{status}」非法，允许：{' / '.join(sorted(allowed))}")


def reject_reason(table: str, old: str | None, new: str) -> str | None:
    """工艺策略拒因：无拒因返回 None。"""
    if table == "vent_seal" and old == FORMAL_VENT and new == TRIAL_VENT:
        return VENT_REVERT_BLOCKED
    return None


def vent_row_reason(row: dict[str, Any]) -> str | None:
    """排气条只读拒因：正式排气档回试排被挡，试排档可升正式。"""
    if str(row.get("status") or "") == FORMAL_VENT:
        return VENT_REVERT_BLOCKED
    return None


def transition_note(table: str, old: str, new: str) -> str:
    return f"{table} 从 {old} 改为 {new}；杀菌釜联读须重算。"


def cert_gate_text() -> list[str]:
    return [
        "装罐须齐套",
        "排气须正式",
        "曲线须已闭档",
        "F0 须已达标",
        "冷却须已稳温",
        "商检须已过",
        "保温须已通过",
    ]


def policy_bundle() -> dict[str, Any]:
    return {
        "allowed_status": {k: sorted(v) for k, v in ALLOWED_STATUS.items()},
        "page_hints": [{"slug": k, "hint": v} for k, v in PAGE_HINTS.items()],
        "cert_gates": cert_gate_text(),
        "min_f0": MIN_F0,
        "min_cool_hours": MIN_COOL_HOURS,
        "note": "本釜台不使用扣留匣/齐套贯验/放行证/铅封交班/渥堆/轧染语义。",
    }