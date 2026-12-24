"""Synthetic provider only. Existing Python client and DeskBox CloudClient.cs wire protocol."""

import asyncio
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from websockets.asyncio.client import connect

from backend.auth import create_user
from backend.common import Config, init_control
from backend.main import create_app
from tests.native_lab import environment
from tests.test_trial import CHAT, ROOT, A, B, Provider, authorization, t


async def check():
    from native.windows.eco_cloud_window import login

    async with environment("127.0.0.1", shaped=False) as (
        _,
        url,
        ctx,
        password,
        other,
        _link,
    ):

        def eco():
            c, _ = login(url, "tester", password)
            c.request("POST", ROOT + "/enable")
            s = c.request("POST", ROOT + "/refresh")
            assert len(s["attempts"]) == 1
            for model in (A, B):
                route = t.PREFIX + model
                reply = c.request(
                    "POST",
                    CHAT,
                    data=dict(text=t.PROMPT, model=route, authorized_models=[route]),
                )
                assert reply["model"] == route and reply["text"] == "OK"
            frames = list(
                c.stream_chat(
                    t.PROMPT, model=t.PREFIX + A, authorized_models=[t.PREFIX + A]
                )
            )
            assert [e["type"] for e in frames] == ["delta", "delta", "done"] and frames[
                -1
            ]["text"] == "OK"
            c.logout()
            c.close()
            print(
                "PASS ECO native Python login + SDK HTTPS ordinary x2, WSS 2 deltas + done"
            )

        await asyncio.to_thread(eco)
        # Exercise exact contract from native/windows/CloudClient.cs. Not a Windows binary.
        async with httpx.AsyncClient(base_url=url, verify=ctx, trust_env=False) as api:
            auth = await api.post(
                "/api/v1/auth", json={"username": "tester", "password": password}
            )
            api.headers["Authorization"] = "Bearer " + auth.json()["access_token"]
            models = (await api.get("/api/v1/models")).json()["models"]
            selected = t.PREFIX + B
            assert any(
                m["id"] == selected
                and m["enabled"]
                and "streaming" in m["capabilities"]
                for m in models
            )
            async with connect(
                url.replace("https:", "wss:") + "/ws/v1/chat",
                ssl=ctx,
                proxy=None,
                additional_headers={"Authorization": api.headers["Authorization"]},
            ) as ws:
                assert json.loads(await ws.recv())["type"] == "ready"
                await ws.send(
                    json.dumps(
                        dict(
                            type="chat",
                            protocol="1.0",
                            text=t.PROMPT,
                            model=selected,
                            authorized_models=[selected],
                        )
                    )
                )
                answer = ""
                while True:
                    event = json.loads(await asyncio.wait_for(ws.recv(), 5))
                    assert event["type"] != "error"
                    if event["type"] == "delta":
                        answer += event["text"]
                    if event["type"] == "done":
                        assert (
                            event["mode"] == "external"
                            and event["model"] == selected
                            and answer == event["text"] == "OK"
                        )
                        break
            state = (await api.get(ROOT)).json()
            assert state["status"] == "complete" and len(state["attempts"]) == 5
            assert not other
            print("PASS DeskBox HTTPS + WSS message contract only, no Windows binary")
            print(
                "SIMULATED ONLY",
                [
                    {
                        name: r[name]
                        for name in (
                            "kind",
                            "model",
                            "http_status",
                            "status",
                            "input_tokens",
                            "output_tokens",
                            "first_ms",
                            "elapsed_ms",
                        )
                    }
                    for r in state["attempts"]
                ],
            )
            await api.post("/api/v1/auth/logout")


def host(directory):
    config = Config(data_dir=directory / "ui")
    init_control(config)
    create_user(config, "browser-operator", sys.stdin.readline().strip(), "admin")
    uvicorn.run(
        create_app(config),
        host="127.0.0.1",
        port=int(sys.argv[2]),
        log_level="error",
        access_log=False,
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        key = secrets.token_urlsafe(32)
        provider = Provider(key)
        with (
            patch.dict(os.environ, authorization(path, key)),
            patch.object(t, "transport", lambda: httpx.MockTransport(provider)),
        ):
            if sys.argv[1:2] == ["--ui"]:
                host(path)
            else:
                asyncio.run(check())
