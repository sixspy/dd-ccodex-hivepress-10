"""hivepress-10 · 总览假绿（影子充正式）

看板齐套假绿与定级影子假绿分册：
- 齐套灯只能由「正式证 + 已封存桶批」联查点亮；
- 定级分栏单独统计，不得用影子数补正式数；
- 禁止同构救绿（两者不得共用同一条绿色判定）。
"""
from __future__ import annotations


def _prep(client, auth):
    assert client.patch("/api/stubs/humid", headers=auth, json={"linked": True, "last_rh": 52}).status_code == 200
    assert client.patch("/api/stubs/optics", headers=auth, json={"linked": True, "last_brix": 81.5}).status_code == 200


def _scene(client, auth):
    _prep(client, auth)
    supers = client.get("/api/supers?colony_id=2", headers=auth).json()
    s = client.post(
        "/api/sessions",
        headers=auth,
        json={"session_code": "EX-MIRAGE", "colony_id": 2, "super_ids": [supers[0]["id"]], "note": ""},
    ).json()
    client.post(f"/api/sessions/{s['id']}/close", headers=auth)
    fill = client.post(
        "/api/fills",
        headers=auth,
        json={"fill_code": "F-MIRAGE", "session_id": s["id"], "drum_id": 1, "kg_filled": 20, "as_shadow": True},
    ).json()
    client.post(f"/api/fills/{fill['id']}/seal", headers=auth)
    ticket = client.post(
        "/api/grades",
        headers=auth,
        json={"ticket_code": "G-MIRAGE", "fill_id": fill["id"], "as_shadow": True},
    ).json()
    return fill, ticket


def test_overview_does_not_paint_shadow_as_formal_kit(client, auth):
    fill, _ = _scene(client, auth)
    dash = client.get("/api/dashboard", headers=auth).json()

    # 齐套分册：影子桶批不得点亮齐套
    kit = dash["kit"]
    assert kit["kit_light"] == "熄"
    assert kit["formal_kit_count"] == 0
    assert kit["shadow_only_kit_count"] == 1
    assert kit["shadow_masquerade"] == 0
    row = next(r for r in kit["rows"] if r["fill_id"] == fill["id"])
    assert row["kit_ready"] is False
    assert row["light"] == "熄"

    # 定级分册：影子单列，不得并入正式
    grades = dash["grades"]
    assert grades["formal_count"] == 0
    assert grades["shadow_count"] == 1
    assert grades["formal_light"] == "熄"

    # 审计口径：无影子假绿、无影子出库
    audit = dash["audit"]
    assert audit["clean"] is True
    assert audit["shadow_cut_count"] == 0
    assert audit["shadow_fake_green_count"] == 0


def test_overview_html_keeps_kit_and_grade_sections_separate(client):
    html = client.get("/").text
    assert "齐套对账" in html
    assert "影子证不计" in html
    assert "定级证分栏" in html
    # 不得把影子计入正式齐套的文案/字段
    assert "formal_kit_count" in html
    assert "shadow_only_kit_count" in html


def test_kit_light_off_when_formal_ticket_is_grade_out(client, auth):
    _prep(client, auth)
    supers = client.get("/api/supers?colony_id=2", headers=auth).json()
    s = client.post(
        "/api/sessions",
        headers=auth,
        json={"session_code": "EX-MIRAGE2", "colony_id": 2, "super_ids": [supers[0]["id"]], "note": ""},
    ).json()
    client.post(f"/api/sessions/{s['id']}/close", headers=auth)
    fill = client.post(
        "/api/fills",
        headers=auth,
        json={"fill_code": "F-MIRAGE2", "session_id": s["id"], "drum_id": 2, "kg_filled": 10, "as_shadow": False},
    ).json()
    client.post(f"/api/fills/{fill['id']}/seal", headers=auth)
    client.post("/api/samples", headers=auth, json={"fill_id": fill["id"], "moisture_pct": 25, "brix": 70})
    client.post(
        "/api/grades",
        headers=auth,
        json={"ticket_code": "G-MIRAGE2", "fill_id": fill["id"], "as_shadow": False},
    )
    dash = client.get("/api/dashboard", headers=auth).json()
    assert dash["grades"]["formal_count"] == 1  # 定级分册有证
    assert dash["grades"]["formal_light"] == "亮"
    assert dash["kit"]["kit_light"] == "熄"  # 齐套分册不得同构救绿
    assert dash["kit"]["formal_kit_count"] == 0
