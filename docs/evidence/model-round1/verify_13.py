"""离线检查脱敏回执链、实际报告用量和第 12、13 次的终止与审计记录。"""
import hashlib
import json
from pathlib import Path

if not __debug__:
    raise SystemExit("请勿使用 -O 或 PYTHONOPTIMIZE")
root = Path(__file__).parent
count = 3
known = held_in = held_out = 84
missing = []
previous = None
for n in (5, 6, 8, 10, 11, 13):
    raw = (root / f"gateway-{n:02}.json").read_bytes()
    receipt = json.loads(raw)
    prior = receipt["prior"]
    if previous:
        assert prior["sha256"] == previous
    previous = hashlib.sha256(raw).hexdigest()
    assert prior["requests"] == count
    assert prior.get("known_tokens", prior.get("total_tokens")) == known
    assert prior.get("missing_usage", []) == missing
    assert (prior["input_hold"], prior["output_hold"]) == (held_in, held_out)
    for row in receipt["attempts"]:
        count += 1
        held_in += row["input_bound"]
        held_out += row["output_bound"]
        if row["kind"] == "list":
            continue
        a, b = row["input_tokens"], row["output_tokens"]
        if a is None or b is None:
            missing.append(count)
        else:
            known += a + b
    assert n == count == receipt["total_requests"]
assert previous == "2b44b83ba7e06dbd0944f3e315a6c3daa6437c1e0d5f200677b6f4266cebc8cb"
assert (known, missing, held_in, held_out) == (413, [10], 10000, 1748)
r = receipt
assert r["provider_attempts"] == 2 and r["retries"] == 0 and not r["redirects"]
assert r["login_http"] == 200 and r["config_readback"]
assert r["gateway_key_cleared"] and r["injection_closed"] and r["ledger_status"] == "complete"
assert r["models"] == ["deepseek-v4.1-flash"]
for i, kind in enumerate(("ordinary", "stream")):
    t, c, a, x = (r[k][i] for k in ("frame_evidence", "client_checks", "audit_checks", "attempts"))
    assert t["model"] == c["model"] == x["model"] == r["models"][0]
    assert x["kind"] == a["kind"] == c["kind"] == kind
    assert x["status"] == a["status"] == "ok" and c["ok"] and a["ledger_readback"]
    assert x["http_status"] == t["http_status"] == 200 and t["no"] == 12+i
    assert x["input_bound"] == 94 and x["output_bound"] == t["max_tokens"] == 128
    assert t["eof"] and t["content_check"] == "punctuation_OK" and t["content_chars"] == 3
    frames = t["frames"]
    assert [f["sequence"] for f in frames] == list(range(1, len(frames)+1))
    assert [f["sequence"] for f in frames if f.get("finish") == "stop"] == [a["stop"]]
    assert [f["sequence"] for f in frames if "reported_usage" in f] == [a["usage_frame"]]
    u = frames[a["usage_frame"]-1]["reported_usage"]
    assert u["prompt_tokens"] == x["input_tokens"] == 39
    assert u["completion_tokens"] == x["output_tokens"] == (3, 17)[i]
    assert u["total_tokens"] == x["input_tokens"] + x["output_tokens"]
    assert u["reasoning_tokens"] == (0, 14)[i]
    if i:
        assert (a["stop"], a["usage_frame"], a["done"], len(frames)) == (21, 22, [23], 23)
        assert frames[-1]["event"] == "DONE" and c["terminal"] == "done" and c["deltas"] == 1
    else:
        assert a["rest_system_audit_match"] and c["http"] == 200
        assert len(frames) == a["stop"] == a["usage_frame"] == 1
    print("PASS", t["no"], kind, u["total_tokens"], "tokens")
print("PASS offline receipt chain", count, "requests", known, "known tokens, missing", missing,
      "reserved", held_in, held_out)
