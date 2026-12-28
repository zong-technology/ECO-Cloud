"""Only reconstructed cases. No provider credentials, no live ledger or network."""

import json
import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.auth import create_user
from backend.common import ApiError, Config
from backend.intelligence import trial
from backend.main import create_app
from tests.test_trial import A, B, CHAT, ROOT, authorization

EVIDENCE = Path(__file__).resolve().parents[1] / "docs/evidence/model-round1"


def usage(number, model, kind):
    # Reuse only measured dimensions. Original text and SSE bytes were not retained.
    receipt = json.loads((EVIDENCE / f"gateway-{number:02d}.json").read_bytes())
    row = next(r for r in receipt["attempts"] if (r["model"], r["kind"]) == (model, kind))
    assert row["status"] in ("TRIAL_CONTENT", "TRIAL_INVALID")
    a, b = row["input_tokens"], row["output_tokens"]
    return dict(prompt_tokens=a, completion_tokens=b, total_tokens=a + b)


def ordinary(text):
    return httpx.Response(200, json={
        "model": A, "usage": usage(5, A, "ordinary"),
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": text}}],
    })


def events(model=B):
    # Candidate shapes consistent with one content delta, stop and a usage record.
    placeholder = {"index": 0, "delta": {"content": ""}, "finish_reason": None}
    return [
        dict(model=model, choices=[dict(index=0, delta={"content": "OK"})]),
        dict(model=model, choices=[dict(index=0, delta={}, finish_reason="stop")]),
        dict(model=model, choices=[placeholder] if model == B else [],
             usage=usage(8 if model == B else 6, model, "stream")),
    ]


class Fragments(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


def stream(frames, end=b"data: [DONE]\r\n\r\n", extra=b""):
    data = b"".join(b"data: " + json.dumps(f).encode() + b"\r\n\r\n" for f in frames)
    # Force transport boundaries inside JSON, CRLF and the terminator.
    chunks = [data[i:i+13] for i in range(0, len(data), 13)]
    chunks.extend((end[:9], end[9:], extra))
    return httpx.Response(200, stream=Fragments(chunks),
                          headers={"Content-Type": "text/event-stream"})


class Offline:
    def isolate(self):
        for target in ("getaddrinfo", "socket.connect", "socket.connect_ex"):
            self.enterContext(patch("socket." + target, side_effect=AssertionError("network disabled")))
        self.enterContext(patch.object(trial, "transport", lambda: httpx.MockTransport(self.provider)))
        self.key = secrets.token_urlsafe(32)
        self.requests = 0

    def provider(self, request):
        self.assertEqual(request.headers["authorization"], "Bearer " + self.key)
        if request.method == "GET":
            self.assertEqual(str(request.url), trial.BASE + "/models")
            return httpx.Response(200, json={"data": [{"id": m} for m in trial.MODELS]})
        self.requests += 1
        self.assertEqual(str(request.url), trial.BASE + "/chat/completions")
        self.assertEqual(request.method, "POST")
        self.assertEqual(json.loads(request.content)["model"], self.model)
        return self.response


class Client(Offline):
    def setUp(self):
        self.isolate()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, authorization(root, self.key)))
        cfg = Config(data_dir=root / "state", storage_mode="local", database_url=None)
        self.client = self.enterContext(TestClient(create_app(cfg)))
        pw = secrets.token_urlsafe(32)
        create_user(cfg, "operator", pw, "admin")
        auth = self.client.post("/api/v1/auth", json={"username": "operator", "password": pw})
        self.client.headers["Authorization"] = "Bearer " + auth.json()["access_token"]
        for action in ("enable", "refresh"):
            self.assertEqual(self.client.post(ROOT + "/" + action).status_code, 200)

    def body(self):
        model = trial.PREFIX + self.model
        return dict(model=model, text=trial.PROMPT, authorized_models=[model])

    def assert_receipt(self, counts):
        row = self.client.get(ROOT).json()["attempts"][-1]
        self.assertEqual(self.requests, 1)
        self.assertEqual(row["status"], "ok")
        self.assertEqual((row["input_tokens"], row["output_tokens"]), counts)

    def check_stream(self, counts):
        with self.client.websocket_connect("/ws/v1/chat") as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            ws.send_json(dict(type="chat", protocol="1.0", **self.body()))
            chunks = []
            for _ in range(10):
                event = ws.receive_json()
                if event["type"] == "delta":
                    chunks.append(event["text"])
                if event["type"] in ("error", "done"):
                    break
            self.assertEqual(chunks, ["OK"])
            self.assertEqual(event["type"], "done", event.get("code"))
            self.assertEqual((event["text"], event["model"]), ("OK", self.body()["model"]))
        self.assert_receipt(counts)


class Gateway(Client, unittest.TestCase):
    def test_deepseek_ordinary_ascii_padding(self):
        self.model = A
        self.response = ordinary("\r\nOK\n")
        reply = self.client.post(CHAT, json=self.body())
        self.assertEqual(reply.status_code, 200, reply.json().get("code"))
        self.assertEqual(reply.json()["text"], "OK")
        self.assert_receipt((39, 20))

    def test_deepseek_stream_complete_marker_at_eof(self):
        self.model = A
        self.response = stream(events(A), end=b"data: [DONE]")
        self.check_stream((39, 16))

    def test_glm_stream_usage_choice_after_stop(self):
        self.model = B
        self.response = stream(events())
        self.check_stream((22, 3))

    def test_late_text_cannot_complete_or_release_reservation(self):
        self.model = B
        frames = events()
        frames[-1]["choices"][0]["delta"]["content"] = self.key
        self.response = stream(frames)
        with self.client.websocket_connect("/ws/v1/chat") as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            ws.send_json(dict(type="chat", protocol="1.0", **self.body()))
            chunks = []
            for _ in range(10):
                message = ws.receive_json()
                self.assertNotIn(self.key, json.dumps(message))
                if message["type"] == "delta":
                    chunks.append(message["text"])
                if message["type"] in ("done", "error"):
                    break
            self.assertEqual(chunks, ["OK"])
            self.assertEqual(message["type"], "error")
        state = self.client.get(ROOT).json()
        self.assertEqual(state["status"], "halted")
        self.assertEqual((state["input_reserved"], state["output_reserved"]), (40, 256))
        self.assertEqual(self.requests, 1)
        self.assertNotIn(self.key, json.dumps(state))


class Exchange(Offline):
    stream_model = B

    def setUp(self):
        self.isolate()

    async def exchange(self, response, *, stream_mode=True):
        self.model = self.stream_model if stream_mode else A
        self.response = response
        self.chunks = []
        self.item = trial.Entry(
            id="offline", actor="local", at="offline", status="pending", model=self.model,
            kind="stream" if stream_mode else "ordinary", input_bound=40,
            output_bound=256, reserved_micro_cny=10000,
        )

        async def emit(event):
            self.chunks.append(event["text"])

        return await trial.exchange(self.key, self.item, time.monotonic(), emit)

    async def reject(self, frames, **kwargs):
        count = self.requests
        with self.assertRaises((ApiError, ValueError)):
            await self.exchange(stream(frames, **kwargs))
        self.assertEqual(self.requests, count + 1)
        self.assertIn(self.chunks, ([], ["OK"]))


class Bounds(Exchange, unittest.IsolatedAsyncioTestCase):
    async def test_padding_cannot_hide_other_text_or_controls(self):
        for text in (" OK.. ", "OK.。", "OK. extra", "OK .", "ok", "O K", "O\nK", "OK\x00", "OK\u200b", "ＯＫ",
                     "OK\u00a0", " " * 17 + "OK", "OK\nsecret", "\t", "OKOK"):
            with self.subTest(text=repr(text)), self.assertRaises(ApiError) as caught:
                await self.exchange(ordinary(text), stream_mode=False)
            self.assertEqual(caught.exception.code, "TRIAL_CONTENT")
            self.assertEqual((self.item.input_tokens, self.item.output_tokens), (39, 20))
            self.assertFalse(self.chunks)

    async def test_padding_does_not_authorize_tools_or_non_text(self):
        for fields in ({"tool_calls": [{"id": "x"}]}, {"refusal": "no"},
                       {"function_call": {"name": "x"}}, {"role": "tool"},
                       {"content": ["OK"]}):
            obj = ordinary("\tOK ").json()
            obj["choices"][0]["message"].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                await self.exchange(httpx.Response(200, json=obj), stream_mode=False)

    async def test_stop_with_usage_placeholder_emits_nothing_extra(self):
        frames = events()
        frames[-1]["choices"][0].update(
            finish_reason="stop", delta={"role": "assistant", "content": None}
        )
        self.assertEqual(await self.exchange(stream(frames)), "OK")
        self.assertEqual(self.chunks, ["OK"])
        self.assertEqual((self.item.input_tokens, self.item.output_tokens), (22, 3))

    async def test_trailer_rejects_content_and_tool_channels(self):
        for name, value in (("content", " "), ("content", False),
                            ("reasoning_content", "x"), ("tool_calls", [{}]),
                            ("function_call", {}), ("refusal", "x"), ("audio", {}),
                            ("role", "user"), ("unknown", None)):
            with self.subTest(name=name):
                frames = events()
                frames[-1]["choices"][0]["delta"][name] = value
                await self.reject(frames)

    async def test_trailer_rejects_ambiguous_choice(self):
        for fields in ({"index": 1}, {"index": False}, {"finish_reason": "length"},
                       {"message": {"content": "x"}}, {"logprobs": {}}, {"delta": []}):
            with self.subTest(fields=fields):
                frames = events()
                frames[-1]["choices"][0].update(fields)
                await self.reject(frames)
        frames = events()
        frames[-1]["choices"] *= 2
        await self.reject(frames)

    async def test_trailer_cannot_replace_stop_or_change_model(self):
        frames = events()
        await self.reject(frames[:1] + frames[2:])
        frames[-1]["model"] = A
        await self.reject(frames)

    async def test_trailer_requires_single_final_usage(self):
        frames = events()
        await self.reject(frames + frames[-1:])
        frames[-1].pop("usage")
        await self.reject(frames)
        await self.reject(frames + events()[-1:])

    async def test_trailer_cannot_bypass_metering(self):
        for fields in ({"total_tokens": 0}, {"completion_tokens": True},
                       {"prompt_tokens": 41, "total_tokens": 44},
                       {"completion_tokens": 257, "total_tokens": 279},
                       {"completion_tokens_details": {"reasoning_tokens": 4}},
                       {"fee": 1}, {"cost": "unknown"}):
            with self.subTest(fields=fields):
                frames = events()
                frames[-1]["usage"].update(fields)
                await self.reject(frames)

    async def test_truncated_or_forged_final_marker(self):
        for end in (b"", b"data: [DON", b"data: [DONE]x", b"data: [DONE]\x00",
                    b"data: [DONE]\n\ndata: {}\n"):
            with self.subTest(end=end):
                await self.reject(events(), end=end)

    async def test_later_transport_chunk_cannot_hide_data_after_done(self):
        for extra in (b"data: {}\r\n", b"data: [DONE]\n\n", b"\x00"):
            with self.subTest(extra=extra):
                await self.reject(events(), extra=extra)


class DeepSeekTrailer(Offline, unittest.IsolatedAsyncioTestCase):
    async def test_shared_stop_shape_does_not_emit_reasoning(self):
        # Alternative explanation for the same ValueError. No original frames exist.
        self.isolate()
        self.model = A
        frames = events(A)
        frames.insert(0, dict(model=A, choices=[{
            "index": 0, "delta": {"reasoning_content": "internal", "content": None}
        }]))
        frames[-1]["choices"] = [dict(index=0, finish_reason="stop",
                                      delta={"reasoning_content": None, "content": ""})]
        self.response = stream(frames)
        item = trial.Entry(
            id="offline", actor="local", at="offline", status="pending", model=A,
            kind="stream", input_bound=40, output_bound=256, reserved_micro_cny=10000,
        )
        chunks = []

        async def emit(event):
            chunks.append(event["text"])

        answer = await trial.exchange(self.key, item, time.monotonic(), emit)
        self.assertEqual((answer, chunks, self.requests), ("OK", ["OK"], 1))
        self.assertEqual((item.input_tokens, item.output_tokens), (39, 16))


class UsageTypes(unittest.TestCase):
    def setUp(self):
        self.item = trial.Entry(
            id="offline", actor="local", at="offline", model=A, kind="ordinary",
            status="pending", input_bound=1, output_bound=1, reserved_micro_cny=1,
        )
        self.usage = dict(prompt_tokens=1, completion_tokens=1, total_tokens=2)

    def test_metering_requires_exact_integers_and_never_partially_writes(self):
        class DerivedInt(int):
            pass

        for field in (*self.usage, "reasoning_tokens"):
            value = self.usage.get(field, 1)
            for invalid in (float(value), str(value), DerivedInt(value), True, False, None):
                with self.subTest(field=field, kind=type(invalid).__name__):
                    usage = self.usage.copy()
                    if field == "reasoning_tokens":
                        usage["completion_tokens_details"] = {field: invalid}
                    else:
                        usage[field] = invalid
                    with self.assertRaises(ApiError) as error:
                        trial._record_usage(self.item, usage)
                    self.assertEqual((error.exception.status, error.exception.code), (502, "TRIAL_USAGE"))
                    self.assertIsNone(self.item.input_tokens)
                    self.assertIsNone(self.item.output_tokens)

    def test_exact_bounds_and_optional_reasoning_counts(self):
        for details in ({}, {"reasoning_tokens": 0}, {"reasoning_tokens": 1}):
            with self.subTest(details=details):
                item = self.item.model_copy()
                trial._record_usage(item, dict(self.usage, completion_tokens_details=details))
                self.assertEqual((item.input_tokens, item.output_tokens), (1, 1))
