"""hivepress-10 · 影子证 / 齐套（甲口径）

能力主链：仅影子定级证禁作出库依据。
齐套统计与正式定级联查同事务口径，影子行不得抬升正式齐套计数；
写口失败时正式齐套计数零脏增。
"""
from __future__ import annotations

import pytest


def _prep(client, auth):
    assert client.patch("/api/stubs/humid", headers=auth, json={"linked": True, "last_rh": 52}).status_code == 200
    assert client.patch("/api/stubs/optics", headers=auth, json={"linked": True, "last_brix": 81.5}).status_code == 200


def _closed_session(client, auth, code="EX-K"):
    _prep(client, auth)
    supers = client.get("/api/supers?colony_id=2", headers=auth).json()
    r = client.post(
        "/api/sessions",
        headers=auth,
        json={"session_code": code, "colony_id": 2, "super_ids": [supers[0]["id"]], "note": ""},
    )
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert client.post(f"/api/sessions/{sid}/close", headers=auth).status_code == 200
    return sid


def _fill(client, auth, *, code, session_id, drum_id, kg, shadow):
    r = client.post(
        "/api/fills",
        headers=auth,
        json={
            "fill_code": code,
            "session_id": session_id,
            "drum_id": drum_id,
            "kg_filled": kg,
            "as_shadow": shadow,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def _seal(client, auth, fill_id):
    assert client.post(f"/api/fills/{fill_id}/seal", headers=auth).status_code == 200


def _ticket(client, auth, *, code, fill_id, shadow):
    r = client.post(
        "/api/grades",
        headers=auth,
        json={"ticket_code": code, "fill_id": fill_id, "as_shadow": shadow},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _kit(client, auth):
    r = client.get("/api/recon/kit", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def _kit_row(body, fill_id):
    return next(row for row in body["rows"] if row["fill_id"] == fill_id)


# --------------------------------------------------------------------------
# 复现夹具：桶内只有影子证所代表的蜜（影子桶批 30kg），
# 冷库却按另一张正式证把整桶 40kg 的余量扣走——影子蜜被当成正式余量出库。
# 修复前该扣余请求成功（事故可复现），修复后必须拒写。
# --------------------------------------------------------------------------
def test_repro_shadow_grade_stock_is_not_outbound_basis(client, auth):
    sid = _closed_session(client, auth, "EX-REPRO")
    formal = _fill(client, auth, code="F-K-FORMAL", session_id=sid, drum_id=1, kg=10, shadow=False)
    shadow = _fill(client, auth, code="F-K-SHADOW", session_id=sid, drum_id=1, kg=30, shadow=True)
    _seal(client, auth, formal["id"])
    _seal(client, auth, shadow["id"])
    assert client.post(
        "/api/samples",
        headers=auth,
        json={"fill_id": formal["id"], "moisture_pct": 17.5, "brix": 81.0},
    ).status_code == 200
    t_formal = _ticket(client, auth, code="G-K-FORMAL", fill_id=formal["id"], shadow=False)
    t_shadow = _ticket(client, auth, code="G-K-SHADOW", fill_id=shadow["id"], shadow=True)

    body = _kit(client, auth)
    assert _kit_row(body, formal["id"])["kit_ready"] is True
    row = _kit_row(body, shadow["id"])
    assert row["kit_ready"] is False
    assert row["light"] == "熄"
    assert row["shadow_ticket_count"] == 1
    assert row["formal_ticket_count"] == 0
    # 总览口径：正式齐套计数只认正式证
    assert body["formal_kit_count"] == 1
    assert body["shadow_only_kit_count"] == 1

    # 事故动作：拿正式证去扣整桶 40kg，把影子证所代表的 30kg 一并扣走
    cut = client.post(
        "/api/outbound",
        headers=auth,
        json={"cut_code": "OUT-REPRO", "drum_id": 1, "ticket_id": t_formal["id"], "kg_out": 40},
    )
    assert cut.status_code == 400, cut.text
    assert "未扣余量" in cut.json()["detail"] or "影子" in cut.json()["detail"]

    # 正式证只能扣自己桶批的 10kg
    ok = client.post(
        "/api/outbound",
        headers=auth,
        json={"cut_code": "OUT-REPRO-OK", "drum_id": 1, "ticket_id": t_formal["id"], "kg_out": 10},
    )
    assert ok.status_code == 200, ok.text
    drums = client.get("/api/drums", headers=auth).json()
    assert next(d for d in drums if d["id"] == 1)["residual_kg"] == 30.0
    # 影子证本身仍不得直接作出库依据
    bad = client.post(
        "/api/outbound",
        headers=auth,
        json={"cut_code": "OUT-REPRO-SHADOW", "drum_id": 1, "ticket_id": t_shadow["id"], "kg_out": 5},
    )
    assert bad.status_code == 400
    assert "影子" in bad.json()["detail"] or "正式" in bad.json()["detail"]


def test_shadow_only_kit_light_off_and_formal_count_zero(client, auth):
    sid = _closed_session(client, auth, "EX-SHADOW")
    fill = _fill(client, auth, code="F-K-ONLY", session_id=sid, drum_id=2, kg=20, shadow=True)
    _seal(client, auth, fill["id"])
    ticket = _ticket(client, auth, code="G-K-ONLY", fill_id=fill["id"], shadow=True)

    body = _kit(client, auth)
    row = _kit_row(body, fill["id"])
    assert row["kit_ready"] is False
    assert row["light"] == "熄"
    assert row["shadow_ticket_count"] == 1
    assert body["formal_kit_count"] == 0
    assert body["kit_light"] == "熄"
    assert body["shadow_masquerade"] == 0

    dash = client.get("/api/dashboard", headers=auth).json()
    assert dash["grades"]["formal_count"] == 0
    assert dash["grades"]["shadow_count"] == 1
    assert dash["kit"]["formal_kit_count"] == 0
    assert dash["kit"]["kit_light"] == "熄"
    assert dash["audit"]["clean"] is True

    cut = client.post(
        "/api/outbound",
        headers=auth,
        json={"cut_code": "OUT-SHADOW", "drum_id": 2, "ticket_id": ticket["id"], "kg_out": 5},
    )
    assert cut.status_code == 400
    assert "影子" in cut.json()["detail"] or "正式" in cut.json()["detail"]


def test_promotion_lights_kit_atomically(client, auth):
    sid = _closed_session(client, auth, "EX-PROMOTE")
    fill = _fill(client, auth, code="F-K-PROMOTE", session_id=sid, drum_id=3, kg=20, shadow=True)
    _seal(client, auth, fill["id"])
    shadow = _ticket(client, auth, code="G-K-PROMOTE", fill_id=fill["id"], shadow=True)

    # 升正前：只有影子行，灯熄、正式计数 0
    before = _kit(client, auth)
    assert _kit_row(before, fill["id"])["light"] == "熄"
    assert before["formal_kit_count"] == 0

    r = client.post(f"/api/grades/{shadow['id']}/promote", headers=auth)
    assert r.status_code == 200, r.text

    after = _kit(client, auth)
    row = _kit_row(after, fill["id"])
    assert row["kit_ready"] is True
    assert row["light"] == "亮"
    assert row["formal_ticket_count"] == 1
    assert row["shadow_ticket_count"] == 0
    assert after["formal_kit_count"] == 1
    tiers = client.get("/api/grades", headers=auth).json()
    assert sum(1 for t in tiers if not t["is_shadow"] and t["status"] == "正式") == 1
    assert sum(1 for t in tiers if t["is_shadow"]) == 0


def test_formal_grade_cannot_double_issue_for_same_fill(client, auth):
    sid = _closed_session(client, auth, "EX-DUP")
    fill = _fill(client, auth, code="F-K-DUP", session_id=sid, drum_id=1, kg=10, shadow=False)
    _seal(client, auth, fill["id"])
    assert client.post(
        "/api/samples", headers=auth, json={"fill_id": fill["id"], "moisture_pct": 17.5, "brix": 81.0}
    ).status_code == 200
    _ticket(client, auth, code="G-K-DUP-1", fill_id=fill["id"], shadow=False)
    dup = client.post(
        "/api/grades", headers=auth, json={"ticket_code": "G-K-DUP-2", "fill_id": fill["id"], "as_shadow": False}
    )
    assert dup.status_code in (400, 409)
    assert "重复" in dup.json()["detail"]
    body = _kit(client, auth)
    assert _kit_row(body, fill["id"])["formal_ticket_count"] == 1
    assert body["formal_kit_count"] == 1
    assert client.get("/api/audit", headers=auth).json()["duplicate_formal_count"] == 0


@pytest.mark.parametrize("grade", ["等外"])
def test_shadow_never_counts_even_when_formal_is_rejected(client, auth, grade):
    """正式证等外时齐套也须熄，影子行不得借正式计数救绿。"""
    sid = _closed_session(client, auth, "EX-OUT")
    fill = _fill(client, auth, code="F-K-OUT", session_id=sid, drum_id=2, kg=10, shadow=False)
    _seal(client, auth, fill["id"])
    assert client.post(
        "/api/samples", headers=auth, json={"fill_id": fill["id"], "moisture_pct": 25.0, "brix": 70.0}
    ).status_code == 200
    ticket = _ticket(client, auth, code="G-K-OUT", fill_id=fill["id"], shadow=False)
    assert ticket["grade"] == grade
    shadow = _ticket(client, auth, code="G-K-OUT-SHADOW", fill_id=fill["id"], shadow=True)
    body = _kit(client, auth)
    row = _kit_row(body, fill["id"])
    # 齐套只认合格正式证；等外正式证已出具但不得计齐套
    assert row["formal_ticket_count"] == 0
    assert row["grade_out_count"] == 1
    assert row["shadow_ticket_count"] == 1
    assert row["kit_ready"] is False
    assert row["light"] == "熄"
    assert body["formal_kit_count"] == 0
    cut = client.post(
        "/api/outbound",
        headers=auth,
        json={"cut_code": "OUT-OUT", "drum_id": 2, "ticket_id": ticket["id"], "kg_out": 5},
    )
    assert cut.status_code == 400
    assert cut.status_code != 200
    # 影子证同样不得救绿
    assert client.post(
        "/api/outbound",
        headers=auth,
        json={"cut_code": "OUT-OUT-SHADOW", "drum_id": 2, "ticket_id": shadow["id"], "kg_out": 5},
    ).status_code == 400
