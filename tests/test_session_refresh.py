"""Token families across transactions, process restarts and live channels."""

import secrets
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.auth import REFRESH_TTL, SESSION_TTL, create_user, digest
from backend.common import Config, control
from backend.main import create_app

AUTH = "/api/v1/auth"


def headers(session):
    return {"Authorization": "Bearer " + session["access_token"]}


class RefreshTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.cfg = Config(data_dir=Path(root))
        self.app = create_app(self.cfg)
        self.client = self.enterContext(TestClient(self.app))
        self.password = secrets.token_urlsafe(24)
        self.uid = create_user(self.cfg, "reader", self.password)["id"]

    def login(self, name="reader", **fields):
        result = self.client.post(
            AUTH,
            json={
                "username": name,
                "password": self.password,
                "refreshable": True,
                **fields,
            },
        )
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result.headers["cache-control"])
        return result.json()

    def refresh(self, session, status=200, client=None):
        result = (client or self.client).post(
            AUTH + "/refresh", json={"refresh_token": session["refresh_token"]}
        )
        self.assertEqual(result.status_code, status)
        self.assertIn("no-store", result.headers["cache-control"])
        if status == 401:
            self.assertEqual(result.json()["code"], "INVALID_REFRESH")
        return result.json()

    def status(self, session, expected):
        self.assertEqual(
            self.client.get("/api/v1/status", headers=headers(session)).status_code,
            expected,
        )

    def test_opt_in_only_and_credential_separation(self):
        old = self.login(refreshable=False)
        self.assertEqual(set(old), {"access_token", "expires_in", "user"})
        invalid = self.client.post(
            AUTH,
            json={
                "username": "reader",
                "password": self.password,
                "refreshable": "true",
            },
        )
        self.assertEqual(invalid.status_code, 422)
        self.refresh({"refresh_token": old["access_token"]}, 401)
        self.status(old, 200)
        new = self.login()
        self.status({"access_token": new["refresh_token"]}, 401)
        device = self.client.post(
            "/api/v1/devices",
            headers=headers(new),
            json={"name": "fixture", "kind": "device"},
        ).json()
        self.refresh({"refresh_token": device["token"]}, 401)
        self.refresh({"refresh_token": "short"}, 422)
        self.status(new, 200)

    def test_refresh_after_access_cleanup_restart_and_absolute_deadline(self):
        start = int(time.time())
        with patch("backend.auth.time.time", return_value=start):
            first = self.login()
        self.assertEqual(first["refresh_expires_in"], REFRESH_TTL)
        with patch("backend.auth.time.time", return_value=start + SESSION_TTL):
            self.login(refreshable=False)  # Removes expired access rows
            self.status(first, 401)
            with TestClient(create_app(self.cfg)) as restarted:
                second = self.refresh(first, client=restarted)
        self.assertEqual(second["refresh_expires_in"], REFRESH_TTL - SESSION_TTL)
        with patch("backend.auth.time.time", return_value=start + REFRESH_TTL - 9):
            last = self.refresh(second)
            self.assertEqual((last["expires_in"], last["refresh_expires_in"]), (9, 9))
        with patch("backend.auth.time.time", return_value=start + REFRESH_TTL):
            self.status(last, 401)
            self.refresh(last, 401)
            self.login(refreshable=False)
            with control(self.cfg) as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM refresh_tokens").fetchone()[0], 0
                )

    def test_rotation_and_old_generation_replay_disconnect_sockets(self):
        first, independent = self.login(), self.login()
        with self.client.websocket_connect("/ws/v1/chat", headers=headers(first)) as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            second = self.refresh(first)
            ws.send_json({"type": "ping"})
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()
        self.assertNotEqual(first["refresh_token"], second["refresh_token"])
        self.assertNotEqual(first["access_token"], second["access_token"])
        self.status(first, 401)
        self.status(second, 200)
        third = self.refresh(second)
        with self.client.websocket_connect(
            "/ws/v1/events", headers=headers(third)
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            self.refresh(first, 401)
            ws.send_json({"type": "ping"})
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()
        self.status(third, 401)
        self.refresh(third, 401)
        self.status(independent, 200)
        self.refresh(independent)
        with control(self.cfg) as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM audit WHERE action='session.reuse'"
                ).fetchone()[0],
                1,
            )

    def test_concurrent_refresh_one_winner_and_family_revoked(self):
        first = self.login()
        gate = threading.Barrier(2, timeout=5)

        def rotate():
            gate.wait()
            return self.client.post(
                AUTH + "/refresh", json={"refresh_token": first["refresh_token"]}
            )

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: rotate(), range(2)))
        self.assertEqual(sorted(r.status_code for r in results), [200, 401])
        winner = next(r.json() for r in results if r.status_code == 200)
        self.status(first, 401)
        self.status(winner, 401)
        self.refresh(winner, 401)

    def test_logout_disable_reenable_and_live_role(self):
        create_user(self.cfg, "admin", self.password, "admin")
        admin = self.login("admin", refreshable=False)
        original, other = self.login(), self.login()
        current = self.refresh(original)
        result = self.client.post(AUTH + "/logout", headers=headers(current))
        self.assertEqual(result.status_code, 200)
        self.refresh(current, 401)
        self.status(current, 401)
        self.status(other, 200)

        def update(role, enabled):
            result = self.client.patch(
                "/api/v1/users/" + self.uid,
                headers=headers(admin),
                json={"role": role, "enabled": enabled},
            )
            self.assertEqual(result.status_code, 200)

        update("admin", True)
        changed = self.refresh(other)
        self.assertEqual(changed["user"]["role"], "admin")
        update("member", False)
        update("member", True)
        self.status(changed, 401)
        self.refresh(changed, 401)
        self.status(admin, 200)

    def test_only_digests_stored_and_no_credential_in_audit(self):
        first = self.login()
        second = self.refresh(first)
        with control(self.cfg) as db:
            rows = [tuple(r) for r in db.execute("SELECT * FROM refresh_tokens")]
            audit = [tuple(r) for r in db.execute("SELECT * FROM audit")]
        self.assertEqual(len(rows), 2)
        for session in (first, second):
            for field in ("access_token", "refresh_token"):
                self.assertNotIn(session[field], repr((rows, audit)))
                self.assertIn(digest(session[field]), repr(rows))
                self.assertNotIn(digest(session[field]), repr(audit))

    def test_refresh_uses_login_rate_limit(self):
        for _ in range(24):
            self.refresh({"refresh_token": secrets.token_urlsafe(36)}, 401)
        self.assertEqual(
            self.refresh({"refresh_token": secrets.token_urlsafe(36)}, 429)["code"],
            "RATE_LIMIT",
        )
