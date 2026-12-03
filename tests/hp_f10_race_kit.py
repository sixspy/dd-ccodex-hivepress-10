"""hivepress-10 · 影子齐套令牌争用

双请求争用同一桶批的齐套令牌。败方不得写正式行：
正式齐套计数不抬、齐套灯不得因败方点亮。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor


def _prep(client, auth):
    assert client.patch("/api/stubs/humid", headers=auth, json={"linked": True, "last_rh": 52}).status_code == 200
    assert client.patch("/api/stubs/optics", headers=auth, json={"linked": True, "last_brix": 81.5}).status_code == 200


def _scene(client, auth):
    _prep(client, auth)
    supers = client.get("/api/supers?colony_id=2", headers=auth).json()
    s = client.post(
        "/api/sessions",
        headers=auth,
        json={"session_code": "EX-RACE", "colony_id": 2, "super_ids": [supers[0]["id"]], "note": ""},
    ).json()
    client.post(f"/api/sessions/{s['id']}/close", headers=auth)
    fill = client.post(
        "/api/fills",
        headers=auth,
        json={"fill_code": "F-RACE", "session_id": s["id"], "drum_id": 1, "kg_filled": 20, "as_shadow": True},
    ).json()
    client.post(f"/api/fills/{fill['id']}/seal", headers=auth)
    t1 = client.post(
        "/api/grades",
        headers=auth,
        json={"ticket_code": "G-RACE-1", "fill_id": fill["id"], "as_shadow": True},
    ).json()
    t2 = client.post(
        "/api/grades",
        headers=auth,
        json={"ticket_code": "G-RACE-2", "fill_id": fill["id"], "as_shadow": True},
    ).json()
    return fill, t1, t2


def test_race_shadow_kit_token_one_winner_no_inflation(client, auth):
    fill, t1, t2 = _scene(client, auth)
    before = client.get("/api/recon/kit", headers=auth).json()
    assert before["formal_kit_count"] == 0
    assert before["kit_light"] == "熄"

    barrier = threading.Barrier(2)

    def _promote(ticket_id):
        barrier.wait()
        r = client.post(f"/api/grades/{ticket_id}/promote", headers=auth)
        return ticket_id, r

    with ThreadPoolExecutor(max_workers=2) as ex:
        results = list(ex.map(_promote, [t1["id"], t2["id"]]))

    winners = [(tid, r) for tid, r in results if r.status_code == 200]
    losers = [(tid, r) for tid, r in results if r.status_code != 200]
    assert len(winners) == 1, [r.text for _, r in results]
    assert len(losers) == 1, [r.text for _, r in results]

    lose_tid, lose_res = losers[0]
    assert lose_res.status_code == 409
    detail = lose_res.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["promoted"] is False
    # 败方自身的齐套灯须熄；它没有抬升齐套计数
    assert detail["light"] == "熄"

    # 败方仍是影子行，不得写正式
    tickets = client.get("/api/grades", headers=auth).json()
    loser = next(t for t in tickets if t["id"] == lose_tid)
    assert loser["is_shadow"] == 1
    assert loser["status"] == "影子"

    # 正式齐套计数只抬 1，不因争用抬成 2
    after = client.get("/api/recon/kit", headers=auth).json()
    row = next(r for r in after["rows"] if r["fill_id"] == fill["id"])
    assert row["formal_ticket_count"] == 1
    assert row["kit_ready"] is True
    assert after["formal_kit_count"] == 1
    assert after["shadow_masquerade"] == 0
    assert sum(1 for t in tickets if not t["is_shadow"] and t["status"] == "正式") == 1
    assert client.get("/api/audit", headers=auth).json()["duplicate_formal_count"] == 0
