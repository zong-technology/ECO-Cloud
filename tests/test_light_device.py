import secrets
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.auth import create_user
from backend.common import Config
from backend.main import create_app


class LightDeviceTests(unittest.TestCase):
    def test_pair_negotiate_reconnect_ack_isolation_and_revocation(self):
        with tempfile.TemporaryDirectory() as root, TestClient(create_app(Config(data_dir=Path(root)))) as client:
            def account(name):
                pw=secrets.token_urlsafe(24)
                create_user(client.app.state.config,name,pw)
                user=client.post("/api/v1/auth",json={"username":name,"password":pw}).json()
                return {"Authorization":"Bearer "+user["access_token"]}
            owner,other=account("lab"),account("other")
            url="/api/v1/devices"
            pair=client.post(url+"/pair",json={"kind":"device","name":"lite","profile":"esp8266"}).json()
            approved=client.post(url+"/pair/approve",headers=owner,json={"code":pair["code"]})
            self.assertEqual(approved.json()["profile"],"esp8266")
            token={"Authorization":"Bearer "+pair["token"]}
            telemetry=url+"/"+pair["id"]+"/telemetry"
            self.assertEqual(client.post(telemetry,headers=other).status_code,404)
            request=client.post(telemetry,headers=owner).json()["request_id"]
            self.assertEqual(client.post(telemetry,headers=owner).json()["request_id"],request)
            for attempt in range(2):
                with client.websocket_connect("/ws/v1/device",headers=token) as ws:
                    self.assertEqual(ws.receive_json()["type"],"ready")
                    ws.send_json({"type":"hello","protocol":"1.0","firmware":"esp8266-rc2"})
                    self.assertEqual(ws.receive_json()["capabilities"],["telemetry"])
                    command=ws.receive_json()
                    self.assertEqual(command["action"],"report_status")
                    self.assertEqual(command["id"],request)
                    if not attempt:
                        continue
                    for kind in ("start","capture"):
                        ws.send_json({"type":kind})
                        self.assertEqual(ws.receive_json()["code"],"DEVICE_SCOPE")
                    report={"type":"status","request_id":request,"uptime":500,"free_heap":24000,"rssi":-50}
                    for _ in range(2):
                        ws.send_json(report)
                        self.assertEqual(ws.receive_json()["id"],request)
                    status=client.get(telemetry,headers=owner).json()
                    self.assertEqual(status["rssi"],-50)
                    self.assertEqual(status["acknowledged"],request)
            result=client.delete(url+"/"+pair["id"],headers=owner)
            self.assertEqual(result.status_code,200)
            self.assertEqual(client.get(telemetry,headers=owner).status_code,404)
