"""Integrasi Log aktivitas di Creative Request (mode log; Yang baru tetap changelog app)."""
import os

os.environ.setdefault("USE_MOCK_DB", "true")
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402


def test_login_logged_and_access():
    with TestClient(server.app) as c:
        c.portal.call(server.db.users.insert_one, {"id": "d1", "name": "Desi", "role": "Designer", "active": True,
                                                   "pinHash": server.hash_pin("1111")})
        c.portal.call(server.db.users.insert_one, {"id": "l1", "name": "Lia", "role": "Creative Lead", "active": True,
                                                   "pinHash": server.hash_pin("2222")})
        assert c.post("/api/auth/login", json={"userId": "d1", "pin": "0000"}).status_code == 400
        dt = c.post("/api/auth/login", json={"userId": "d1", "pin": "1111"}).json()["token"]
        lt = c.post("/api/auth/login", json={"userId": "l1", "pin": "2222"}).json()["token"]
        dh, lh = {"Authorization": "Bearer " + dt}, {"Authorization": "Bearer " + lt}
        assert c.get("/api/crk/activity", headers=dh).status_code == 403
        rows = c.get("/api/crk/activity", headers=lh).json()
        assert {("Desi", "gagal masuk"), ("Desi", "masuk"), ("Lia", "masuk")} <= {(r["user"], r["kind"]) for r in rows}
        assert all("ip" not in r for r in rows)  # IP hanya Admin
        cfg = c.get("/api/crk/config", headers=lh).json()
        assert cfg["mode"] == "log" and cfg["can_view_log"]
        assert c.get("/api/crk/updates", headers=dh).json()["popup"] == []
