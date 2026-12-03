"""并发双请求脚本：同桶批影子证升正争用影子齐套令牌。

用法：
    HIVEPRESS_DB=/tmp/hp_race.db python scripts/race_hp_f10_kit.py

跑完后打印每位参战者的状态码与齐套口径，校验恰好一方胜出、
正式齐套计数不因争用而抬升。
"""
from __future__ import annotations

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import app as app_mod  # noqa: E402


def main() -> int:
    with TestClient(app_mod.app) as client:
        token = client.post(
            "/api/login", json={"login_name": "keeper", "password": "hive-demo"}
        ).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}
        client.patch("/api/stubs/humid", headers=auth, json={"linked": True, "last_rh": 52})
        client.patch("/api/stubs/optics", headers=auth, json={"linked": True, "last_brix": 81.5})
        supers = client.get("/api/supers?colony_id=2", headers=auth).json()
        sess = client.post(
            "/api/sessions",
            headers=auth,
            json={"session_code": "EX-RACE-SCRIPT", "colony_id": 2,
                  "super_ids": [supers[0]["id"]], "note": ""},
        ).json()
        client.post(f"/api/sessions/{sess['id']}/close", headers=auth)
        fill = client.post(
            "/api/fills",
            headers=auth,
            json={"fill_code": "F-RACE-SCRIPT", "session_id": sess["id"],
                  "drum_id": 1, "kg_filled": 20, "as_shadow": True},
        ).json()
        client.post(f"/api/fills/{fill['id']}/seal", headers=auth)
        tid1 = client.post(
            "/api/grades", headers=auth,
            json={"ticket_code": "G-RACE-S1", "fill_id": fill["id"], "as_shadow": True},
        ).json()["id"]
        tid2 = client.post(
            "/api/grades", headers=auth,
            json={"ticket_code": "G-RACE-S2", "fill_id": fill["id"], "as_shadow": True},
        ).json()["id"]

        barrier = threading.Barrier(2)

        def fire(tid: int):
            barrier.wait()
            res = client.post(f"/api/grades/{tid}/promote", headers=auth)
            return tid, res

        with ThreadPoolExecutor(max_workers=2) as ex:
            results = list(ex.map(fire, [tid1, tid2]))

        ok = True
        for tid, res in results:
            body = res.json()
            print(f"ticket {tid}: status={res.status_code} body={body}")
        winners = [r for _, r in results if r.status_code == 200]
        losers = [r for _, r in results if r.status_code == 409]
        ok = ok and len(winners) == 1 and len(losers) == 1
        for r in losers:
            detail = r.json()["detail"]
            ok = ok and isinstance(detail, dict) and detail.get("light") == "熄"
            ok = ok and detail.get("promoted") is False
        kit = client.get("/api/recon/kit", headers=auth).json()
        print("kit after race:", {"kit_light": kit["kit_light"],
                                   "formal_kit_count": kit["formal_kit_count"],
                                   "shadow_masquerade": kit["shadow_masquerade"]})
        ok = ok and kit["formal_kit_count"] == 1 and kit["shadow_masquerade"] == 0
        audit = client.get("/api/audit", headers=auth).json()
        print("audit:", audit)
        ok = ok and audit["duplicate_formal_count"] == 0
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
