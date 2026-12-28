"""Difficulty-based model routing + Anthropic protocol adapter (E223, preservation).

L1-L5 difficulty classification, lowest-sufficient tier selection, budget/quota
guard, fallback chain, selection reason + metering record. Anthropic adapter
converts OpenAI-style chat/tool_calls to Anthropic Messages shape and back
(simulated upstream; no real keys, keys never enter records/logs).
"""

from __future__ import annotations
import re
from dataclasses import dataclass, field

CODE_HINTS = re.compile(r"(```|def |class |function|bug|debug|refactor|代码|调试|重构)", re.I)
HARD_HINTS = re.compile(r"(architecture|design|proof|research|架构|设计|证明|研究|多步|规划)", re.I)


def classify_difficulty(text, *, tools=False, explicit=None):
    if explicit is not None:
        if not 1 <= explicit <= 5:
            raise ValueError("difficulty must be L1-L5")
        return explicit, "explicit"
    n = len(text or "")
    level, reasons = 1, []
    if n > 400:
        level = max(level, 2)
        reasons.append("long")
    if n > 2000:
        level = max(level, 3)
        reasons.append("very_long")
    if CODE_HINTS.search(text or ""):
        level = max(level, 3)
        reasons.append("code")
    if tools:
        level = max(level, 3)
        reasons.append("tools")
    if HARD_HINTS.search(text or ""):
        level = max(level, 4)
        reasons.append("hard")
    if n > 8000 and HARD_HINTS.search(text or ""):
        level = 5
        reasons.append("extreme")
    return level, ",".join(reasons) or "simple"


@dataclass
class ModelTier:
    name: str
    level: int
    cost_micro: int  # estimated cost per request


@dataclass
class RouteDecision:
    model: str
    level: int
    reason: str
    estimated_cost_micro: int
    fallback: list = field(default_factory=list)

    def metering(self):
        return {
            "model": self.model,
            "level": self.level,
            "reason": self.reason,
            "estimated_cost_micro": self.estimated_cost_micro,
            "fallback": list(self.fallback),
        }


class QuotaExceeded(ValueError):
    pass


class DifficultyRouter:
    def __init__(self, tiers, *, budget_micro=None):
        self.tiers = sorted(tiers, key=lambda t: (t.level, t.cost_micro))
        self.budget_micro = budget_micro
        self.spent_micro = 0
        self.records = []

    def candidates(self, level):
        """Online callers use this ordering with the persistent reservation ledger."""
        return [t for t in self.tiers if t.level >= level]

    def route(self, text, *, tools=False, explicit=None):
        level, why = classify_difficulty(text, tools=tools, explicit=explicit)
        candidates = self.candidates(level)
        if not candidates:
            raise QuotaExceeded("no model tier for difficulty")
        chosen = candidates[0]
        if (
            self.budget_micro is not None
            and self.spent_micro + chosen.cost_micro > self.budget_micro
        ):
            cheaper = [
                t for t in self.tiers if self.spent_micro + t.cost_micro <= self.budget_micro
            ]
            if not cheaper:
                raise QuotaExceeded("budget/quota exceeded")
            chosen = cheaper[-1]
            why += ";downgraded_budget"
        decision = RouteDecision(
            chosen.name, level, why, chosen.cost_micro, [t.name for t in candidates[1:]]
        )
        self.spent_micro += chosen.cost_micro
        self.records.append(decision.metering())
        return decision


# --- Anthropic adapter (simulated upstream) ---
def openai_to_anthropic(payload):
    system = "\n".join(
        m["content"] for m in payload.get("messages", []) if m.get("role") == "system"
    )
    messages = []
    for m in payload.get("messages", []):
        if m.get("role") == "system":
            continue
        content = m.get("content", "")
        if m.get("tool_calls"):
            content = [
                {
                    "type": "tool_use",
                    "id": c.get("id", "call_1"),
                    "name": c["function"]["name"],
                    "input": __import__("json").loads(c["function"].get("arguments") or "{}"),
                }
                for c in m["tool_calls"]
            ]
        messages.append({"role": m["role"], "content": content})
    out = {
        "model": payload["model"],
        "messages": messages,
        "max_tokens": payload.get("max_tokens", 1024),
    }
    if system:
        out["system"] = system
    if payload.get("tools"):
        out["tools"] = [
            {
                "name": t["function"]["name"],
                "description": t["function"].get("description", ""),
                "input_schema": t["function"].get("parameters", {}),
            }
            for t in payload["tools"]
        ]
    return out


def anthropic_to_openai(payload):
    text, tool_calls = "", []
    for block in payload.get("content", []):
        if block.get("type") == "text":
            text += block.get("text", "")
        elif block.get("type") == "tool_use":
            tool_calls.append(
                {
                    "id": block.get("id", "call_1"),
                    "type": "function",
                    "function": {
                        "name": block["name"],
                        "arguments": __import__("json").dumps(block.get("input", {})),
                    },
                }
            )
    msg = {"role": "assistant", "content": text}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {
        "choices": [{"message": msg, "finish_reason": payload.get("stop_reason", "stop")}],
        "usage": payload.get("usage", {}),
    }


def anthropic_stream_event(event):
    """Convert one Anthropic SSE event dict to OpenAI chunk shape."""
    if event.get("type") == "content_block_delta":
        return {"choices": [{"delta": {"content": event.get("delta", {}).get("text", "")}}]}
    if event.get("type") == "message_stop":
        return {"choices": [{"delta": {}, "finish_reason": "stop"}]}
    return {"choices": [{"delta": {}}]}
