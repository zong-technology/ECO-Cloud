"""Offline structural replay of 9 and 10. No raw provider text is available."""
import hashlib
import json
import unittest

import httpx

from backend.common import ApiError
from backend.intelligence import trial
from backend.intelligence.registry import Catalog, Registry
from tests import test_trial_offline as lab
from tests.test_intelligence import profile


def recorded(number, mark):
    raw = (lab.EVIDENCE / "gateway-10.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != "34cd1e05c1ef51cc00402911c2aa165ca435fdb0948bbf04e70f97a76df23b00":
        raise ValueError("unexpected evidence")
    source = next(x for x in json.loads(raw)["frame_evidence"] if x["no"] == number)
    assert source["model"] == lab.A and source["content_check"] == "punctuation_mismatch"
    assert mark in (".", "。")
    # Substitute only the known echo, punctuation class and synthetic hidden content.
    expected = "OK" + mark
    offset = 0
    frames = []
    for seq, f in enumerate(source["frames"], 1):
        assert f["sequence"] == seq and f["model_match"] and f["choices_count"] == 1
        key = "delta" if source["stream"] else "message"
        schema = f["types"]["choices"][0][key]
        msg = {}
        if "content" in schema:
            length = f["content_chars"]
            msg["content"] = expected[offset:offset + length]
            offset += length
        if "role" in schema:
            msg["role"] = "assistant"
        if f.get("reasoning_present"):
            msg["reasoning_content"] = "synthetic-hidden"
        if schema.get("function_call") == "null":
            msg["function_call"] = None
        assert schema.keys() == msg.keys()
        choice = {"index": 0, key: msg, "finish_reason": None if f["finish"] == "null" else f["finish"]}
        if "logprobs" in f["types"]["choices"][0]:
            choice["logprobs"] = None
        frame = {"model": source["model"], "choices": [choice]}
        if f["types"].get("usage") == "null":
            frame["usage"] = None
        if "reported_usage" in f:
            counts = f["reported_usage"].copy()
            counts["completion_tokens_details"] = {"reasoning_tokens": counts.pop("reasoning_tokens")}
            frame["usage"] = counts
        frames.append(frame)
    assert offset == source["content_chars"] == 3
    return frames


def synthetic_end():
    # NOT recorded. Test completion after the 20 observed frames separately.
    return [
        dict(model=lab.A, choices=[dict(index=0, delta={}, finish_reason="stop")]),
        dict(model=lab.A, choices=[], usage=dict(prompt_tokens=10, completion_tokens=2, total_tokens=12)),
    ]


class Replay(lab.Exchange, unittest.IsolatedAsyncioTestCase):
    stream_model = lab.A

    async def test_09_ordinary(self):
        for mark in (".", "。"):
            with self.subTest(mark=mark):
                response = httpx.Response(200, json=recorded(9, mark)[0])
                self.assertEqual(await self.exchange(response, stream_mode=False), "OK")
                self.assertEqual((self.item.input_tokens, self.item.output_tokens), (39, 3))

    async def test_10_observed_prefix_still_requires_termination(self):
        frames = recorded(10, ".")
        self.assertEqual(len(frames), 20)
        with self.assertRaises(ValueError):
            await self.exchange(lab.stream(frames, end=b""), stream_mode=True)
        self.assertEqual(self.chunks, ["OK"])
        self.assertIsNone(self.item.input_tokens)
        self.assertIsNone(self.item.output_tokens)

    async def test_10_prefix_plus_synthetic_complete_tail(self):
        for mark in (".", "。"):
            with self.subTest(mark=mark):
                frames = recorded(10, mark) + synthetic_end()
                self.assertEqual(await self.exchange(lab.stream(frames)), "OK")
                self.assertEqual(self.chunks, ["OK"])
                self.assertEqual((self.item.input_tokens, self.item.output_tokens), (10, 2))

    async def test_split_echo_only_emits_visible_letters(self):
        frames = [dict(model=lab.A, choices=[dict(index=0, delta=dict(content=c))])
                  for c in (" " * 16, "O", "K", "。", "\r\n" * 8)]
        self.assertEqual(await self.exchange(lab.stream(frames + synthetic_end())), "OK")
        self.assertEqual(self.chunks, ["O", "K"])

    async def test_suffix_cannot_mask_extra_text_or_controls(self):
        for suffix in (".", "。", "!", " OK", " extra", "\x00", "\u200b", "\t" * 17):
            with self.subTest(suffix=repr(suffix)), self.assertRaises(ApiError) as cm:
                extra = dict(model=lab.A, choices=[dict(delta=dict(content=suffix))])
                await self.exchange(lab.stream(recorded(10, ".") + [extra] + synthetic_end()))
            self.assertEqual(cm.exception.code, "TRIAL_CONTENT")
            self.assertEqual(self.chunks, ["OK"])

    async def test_punctuation_cannot_bypass_order_finish_or_errors(self):
        frames = recorded(10, "。")
        stop, usage = synthetic_end()
        late = dict(model=lab.A, choices=[dict(delta=dict(content="."))])
        for tail in ([], [usage, stop], [stop], [stop, late, usage], [stop, usage, usage],
                     [dict(error={})], [dict(model=lab.A, choices=[dict(delta=dict(tool_calls=[]))])]):
            with self.subTest(tail=tail):
                await self.reject(frames + tail)
        await self.reject(frames + synthetic_end(), end=b"")
        await self.reject(frames + synthetic_end(), extra=b"data: {}\n")

    async def test_usage_bound_still_enforced(self):
        frames = recorded(10, ".") + synthetic_end()
        frames[-1]["usage"].update(completion_tokens=257, total_tokens=267)
        with self.assertRaises(ApiError) as cm:
            await self.exchange(lab.stream(frames))
        self.assertEqual(cm.exception.code, "TRIAL_USAGE")


class Routes(lab.Client, unittest.TestCase):
    def test_09_consent_then_rest(self):
        self.model = lab.A
        self.response = httpx.Response(200, json=recorded(9, ".")[0])
        request = self.body()
        denied = self.client.post(lab.CHAT, json=dict(request, authorized_models=[]))
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.requests, 0)
        self.assertEqual(self.client.post(lab.CHAT, json=request).json()["text"], "OK")
        self.assert_receipt((39, 3))

    def test_10_observed_ws_without_tail_must_not_complete(self):
        self.model = lab.A
        self.response = lab.stream(recorded(10, "."), end=b"")
        with self.client.websocket_connect("/ws/v1/chat") as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            ws.send_json(dict(type="chat", protocol="1.0", **self.body()))
            chunks = []
            for _ in range(10):
                event = ws.receive_json()
                if event["type"] == "delta":
                    chunks.append(event["text"])
                if event["type"] in ("done", "error"):
                    break
            self.assertEqual(chunks, ["OK"])
            self.assertEqual(event["type"], "error")
        state = self.client.get(lab.ROOT).json()
        self.assertEqual(state["status"], "halted")
        self.assertEqual((state["input_reserved"], state["output_reserved"]), (40, 256))
        row = state["attempts"][-1]
        self.assertEqual(row["status"], "TRIAL_INVALID")
        self.assertIsNone(row["output_tokens"])

    def test_10_ws_with_synthetic_tail(self):
        self.model = lab.A
        self.response = lab.stream(recorded(10, "。") + synthetic_end())
        self.check_stream((10, 2))

    def test_production_rest_and_ws_preserve_arbitrary_punctuation(self):
        state = self.client.app.state
        state.ai_registry = Registry(state.config.data_dir, Catalog(
            models=[profile("prose", capabilities=["text"]), profile("streaming")],
            daily_micro_usd=100000, monthly_micro_usd=100000))
        chunks = ["OK", ".", "。第二句？！…", "v1.2.3，3.14。"]
        text = "".join(chunks)
        calls = []

        def respond(request):
            data = json.loads(request.content)
            calls.append(data["model"])
            usage = dict(prompt_tokens=10, completion_tokens=25, total_tokens=35)
            if data.get("stream"):
                frames = [dict(choices=[dict(delta=dict(content=c))]) for c in chunks]
                frames.append(dict(choices=[dict(delta={}, finish_reason="stop")], usage=usage))
                return lab.stream(frames)
            return httpx.Response(200, json=dict(usage=usage, choices=[
                dict(message=dict(content=text), finish_reason="stop")]))

        state.ai_transport = httpx.MockTransport(respond)
        result = self.client.post(lab.CHAT, json=dict(text=trial.PROMPT, model="prose",
                                                     authorized_models=["prose"]))
        self.assertEqual(result.json()["text"], text)
        with self.client.websocket_connect("/ws/v1/chat") as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            ws.send_json(dict(type="chat", protocol="1.0", text=trial.PROMPT,
                              model="streaming", authorized_models=["streaming"]))
            received = []
            for _ in range(10):
                event = ws.receive_json()
                if event["type"] == "delta":
                    received.append(event["text"])
                if event["type"] in ("error", "done"):
                    break
            self.assertEqual(event["type"], "done")
            self.assertEqual(event["text"], text)
            self.assertEqual("".join(received), text)
        self.assertEqual(calls, ["prose", "streaming"])
        self.assertEqual(self.requests, 0)
