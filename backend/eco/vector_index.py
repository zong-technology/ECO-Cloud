"""Hybrid vector retrieval for Aveia Cloud memories (minimal integration).

Token TF-IDF + char-bigram TF-IDF + declared synonym-concept vectors.
This is a local lightweight semantic proxy, not a neural embedding model;
synonym concepts must be declared in SYNONYMS. Permission filtering happens
before ranking so unauthorized documents cannot leak via scores or counts.
"""
import hashlib
import math
import re
from collections import Counter

TOKEN_RE = re.compile(r"[a-z0-9]+")
TOP_K = 5

SYNONYMS = {
    "pump": ["pump", "booster", "circulator"],
    "valve": ["valve", "gate", "shutoff"],
    "sensor": ["sensor", "detector", "probe"],
    "alarm": ["alarm", "alert", "warning"],
    "batch": ["batch", "lot", "production run"],
    "backup": ["backup", "snapshot", "archive copy"],
    "restore": ["restore", "recovery", "rollback"],
    "permission": ["permission", "authorization", "access rights"],
    "notification": ["notification", "notice", "reminder"],
    "firmware": ["firmware", "embedded software", "device software"],
    "temperature": ["temperature", "thermal reading", "heat level"],
    "pressure": ["pressure", "line pressure", "psi reading"],
    "calibration": ["calibration", "tuning", "adjustment"],
    "maintenance": ["maintenance", "servicing", "upkeep"],
    "offline": ["offline", "disconnected", "air-gapped"],
    "migration": ["migration", "transfer", "move-over"],
    "credential": ["credential", "secret key", "access token"],
    "schedule": ["schedule", "timetable", "planned run"],
    "inspection": ["inspection", "checkup", "review"],
    "failure": ["failure", "fault", "breakdown"],
}
CONCEPT_PATTERNS = []
for concept, forms in SYNONYMS.items():
    for form in forms:
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(form) + r"(?![a-z0-9])")
        CONCEPT_PATTERNS.append((pattern, concept))


def tokens(text):
    return TOKEN_RE.findall(text.lower())


def char_bigrams(text):
    t = re.sub(r"\s+", " ", text.lower())
    return [t[i:i+2] for i in range(len(t) - 1)]


def concept_features(text):
    low = " ".join(text.lower().split())
    return [f"concept:{concept}" for pattern, concept in CONCEPT_PATTERNS if pattern.search(low)]


class TfidfIndex:
    def __init__(self, docs, feature_fn):
        self.feature_fn = feature_fn
        self.groups = {}
        for doc in docs:
            group = doc.get("group")
            if isinstance(group, str) and group.strip():
                features = Counter(feature_fn(doc["text"]))
                self.groups.setdefault(group, []).append((doc["id"], features))

    @staticmethod
    def _vec(feats, idf):
        vec = {f: (1 + math.log(c)) * idf.get(f, 1.0) for f, c in feats.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {f: v / norm for f, v in vec.items()}

    def search(self, query, allowed_groups, top_k=TOP_K):
        if top_k <= 0 or not query.strip() or not isinstance(allowed_groups, (set, frozenset, list, tuple)):
            return []
        groups = {g for g in allowed_groups if isinstance(g, str) and g.strip()}
        # Both document frequency and vector norms must use the same authorized corpus.
        rows = [row for g in groups for row in self.groups.get(g, ())]
        if not rows:
            return []
        df = Counter(feature for _, feats in rows for feature in feats)
        idf = {f: math.log((len(rows) + 1) / (c + 1)) + 1.0 for f, c in df.items()}
        qvec = self._vec(Counter(self.feature_fn(query)), idf)
        scored = []
        for doc_id, feats in rows:
            if feats.keys().isdisjoint(qvec):
                continue
            dvec = self._vec(feats, idf)
            score = sum(qv * dvec.get(f, 0.0) for f, qv in qvec.items())
            scored.append((score, doc_id))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return scored[:top_k]


def hybrid_features(text):
    # Keep two-letter words distinct from bigrams within unrelated words.
    return (concept_features(text) * 3
            + ["word:" + token for token in tokens(text)] * 2
            + ["pair:" + pair for pair in char_bigrams(text)])


def embedding_reference(text: str) -> str:
    """Stable reference stored on the memory document at write time."""
    return "vec:" + hashlib.sha256(text.encode()).hexdigest()[:16]


class MemoryVectorIndex:
    """Index caller-scoped rows with id, text/content and an explicit group."""

    def __init__(self, docs):
        normalized = [
            {"id": d["id"], "text": d.get("text") or d.get("content", ""),
             "group": d.get("group")}
            for d in docs
        ]
        self._index = TfidfIndex(normalized, hybrid_features)
        self._lexical = TfidfIndex(normalized, tokens)

    def search(self, query, allowed_groups, top_k=TOP_K):
        return self._index.search(query, allowed_groups, top_k)

    def search_lexical(self, query, allowed_groups, top_k=TOP_K):
        return self._lexical.search(query, allowed_groups, top_k)
