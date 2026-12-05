# -*- coding: utf-8 -*-
"""VENT-南糯04 · 页面/API 联读冒烟（五页抽屉 + 分屏读）。"""
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("CANRETORT_DATA", str(ROOT / ".testdata_vent_api"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from app_factory import create_app  # noqa: E402
from services import vent_svc  # noqa: E402

BATCH = "BATCH-南糯04-丁"


def _reset() -> None:
    from db import connect, ensure_db

    ensure_db()
    with connect() as conn:
        conn.execute("DELETE FROM vent_seal WHERE batch_no=?", (BATCH,))
        conn.execute("DELETE FROM retort_curve WHERE batch_no=?", (BATCH,))
        conn.commit()


def _client() -> TestClient:
    return TestClient(TestServer(create_app()))


async def _login(c: TestClient) -> dict:
    r = await c.post("/api/login", json={"username": "dispatcher", "password": "canretort"})
    data = await r.json()
    return {"X-Canretort-Token": data["token"]}


async def _run() -> None:
    _reset()
    async with _client() as c:
        h = await _login(c)
        formal = vent_svc.create_item(
            {"vent_no": "VENT-南糯04-丁", "batch_no": BATCH, "seal_bar": 1.8, "status": "正式排气", "note": ""},
            "工艺师甲",
        )
        r = await c.post(f"/api/vents/{formal['id']}/status", json={"status": "试排"}, headers=h)
        assert r.status == 400, r.status
        body = __import__("json").loads(await r.text())
        assert "禁回试排" in body["error"]

        rows = (await (await c.get("/api/vents", headers=h)).json())["items"]
        row = next(x for x in rows if x["id"] == formal["id"])
        assert row["revert_blocked"] is True

        d = await (await c.get(f"/api/vents/{formal['id']}/detail", headers=h)).json()
        assert {c["key"]: c["green"] for c in d["chips"]} == {"formal_seal": True, "trial_shadow": False}

        g = await (await c.get("/api/vents/grouped", params={"batch_no": BATCH}, headers=h)).json()
        assert len(g["formal"]) == 1 and g["trial"] == []

        rep = await (
            await c.get(
                "/api/vents/guard-report",
                params={"batch_no": BATCH, "before_trial": 0, "before_formal": 1},
                headers=h,
            )
        ).json()
        assert rep["ok"] is True

        ref = await (await c.get("/api/curves/vent-ref", params={"batch_no": BATCH}, headers=h)).json()
        assert ref["formal_locked"] is True and ref["trial_blocks_curve"] is False

        snap = await (await c.get("/api/gate/snapshot", params={"batch_no": BATCH}, headers=h)).json()
        assert snap["vent_split"] is True
        assert snap["vent"]["vent_no"] == "VENT-南糯04-丁"

        # 五页抽屉：装罐批 → 排气封口 → 曲线 → F0 → 出库合格单均可登录打开
        for slug in ("cans", "vents", "curves", "fzeros", "certificates"):
            page = await c.get(f"/{slug}.html", headers=h)
            assert page.status == 200, slug
            html = await page.text()
            assert "杀菌釜台" in html and slug + ".js" in html


def test_vent_revert_api_and_five_pages():
    asyncio.run(_run())
