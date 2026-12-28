"""Standalone E452 algorithms use synthetic inputs, outside the v1 gateway."""
import json
import unittest

from backend.eco.vector_index import MemoryVectorIndex
from backend.intelligence.routing import (
    DifficultyRouter, ModelTier, QuotaExceeded, anthropic_stream_event,
    anthropic_to_openai, classify_difficulty, openai_to_anthropic,
)


class GroupSearch(unittest.TestCase):
    docs = [
        {"id": "b", "text": "pump failure", "group": "ops"},
        {"id": "a", "content": "pump failure", "group": "ops"},
        {"id": "v", "text": "valve maintenance", "group": "ops"},
        {"id": "s", "text": "sensor", "group": "ops"},
    ]

    def test_hidden_rows_cannot_change_scores_or_order(self):
        visible = MemoryVectorIndex(self.docs)
        mixed = MemoryVectorIndex(self.docs + [
            {"id": "hidden", "text": "pump booster fault", "group": "other"},
            {"id": "missing", "text": "pump failure"},
        ])
        # Only hybrid search matches the "ai" bigram in failure and maintenance.
        for name, ids in (("search", ["a", "b", "v"]), ("search_lexical", ["a", "b"])):
            with self.subTest(name=name):
                expected = getattr(visible, name)("pump failure", ["ops"])
                self.assertEqual([key for _, key in expected], ids)
                search = getattr(mixed, name)
                self.assertEqual(search("pump failure", ["ops"]), expected)
                self.assertEqual(search("pump failure", ["ops"], 1), expected[:1])
                for groups in (None, [], "ops", ["", 1]):
                    self.assertEqual(search("pump", groups), [])

    def test_synonyms_are_separate_from_literal_matches(self):
        index = MemoryVectorIndex(self.docs)
        self.assertEqual(index.search_lexical("booster fault", {"ops"}), [])
        hits = index.search("booster fault", {"ops"}, top_k=2)
        self.assertEqual([key for _, key in hits], ["a", "b"])
        self.assertEqual(index.search("pump", ["ops"], 0), [])


class OfflineRouting(unittest.TestCase):
    def test_difficulty_and_explicit_override(self):
        self.assertEqual(classify_difficulty("hi")[0], 1)
        self.assertEqual(classify_difficulty("x" * 401)[0], 2)
        self.assertEqual(classify_difficulty("hi", tools=True)[0], 3)
        self.assertEqual(classify_difficulty("架构设计")[0], 4)
        self.assertEqual(classify_difficulty("research" + "x" * 8000)[0], 5)
        self.assertEqual(classify_difficulty("debug", explicit=2), (2, "explicit"))
        with self.assertRaises(ValueError):
            classify_difficulty("hi", explicit=6)

    def test_budget_downgrade_and_reject_without_recording(self):
        tiers = [ModelTier("big", 5, 300), ModelTier("small", 1, 100)]
        router = DifficultyRouter(tiers, budget_micro=400)
        self.assertEqual(router.route("debug").model, "big")
        decision = router.route("debug")
        self.assertEqual(decision.model, "small")
        self.assertIn("downgraded_budget", decision.reason)
        with self.assertRaises(QuotaExceeded):
            router.route("hi")
        self.assertEqual((router.spent_micro, len(router.records)), (400, 2))

    def test_tool_arguments_and_stream_shape(self):
        function = {"name": "read", "arguments": '{"id": 7}'}
        request = openai_to_anthropic({
            "model": "fixture",
            "messages": [
                {"role": "system", "content": "offline"},
                {"role": "assistant", "tool_calls": [{"id": "c", "function": function}]},
            ],
            "tools": [{"function": {"name": "read", "parameters": {"type": "object"}}}],
        })
        self.assertEqual(request["system"], "offline")
        self.assertEqual(request["tools"][0]["input_schema"], {"type": "object"})
        blocks = request["messages"][0]["content"]
        self.assertEqual(blocks[0]["input"], {"id": 7})
        response = anthropic_to_openai({"content": [{"type": "text", "text": "ok"}, *blocks]})
        message = response["choices"][0]["message"]
        self.assertEqual(message["content"], "ok")
        call = message["tool_calls"][0]
        self.assertEqual((call["id"], call["function"]["name"]), ("c", "read"))
        self.assertEqual(json.loads(call["function"]["arguments"]), {"id": 7})
        event = anthropic_stream_event({"type": "content_block_delta", "delta": {"text": "ok"}})
        self.assertEqual(event["choices"][0]["delta"], {"content": "ok"})
        stop = anthropic_stream_event({"type": "message_stop"})
        self.assertEqual(stop["choices"][0]["finish_reason"], "stop")
