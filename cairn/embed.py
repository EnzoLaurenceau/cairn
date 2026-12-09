"""Local deterministic embedder: signed word hashing into 64 dimensions.

No API key, no download. Texts that share words get a high cosine similarity,
which is all Cairn needs to spot a near-duplicate or contradicting decision.
"""

from __future__ import annotations

import hashlib
import math
import re

DIM = 64
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset("a an the of to in on for and or with is are be by at as it its this that we".split())


def embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    for word in _WORD.findall(text.lower()):
        if word in _STOP:
            continue
        h = hashlib.blake2b(word.encode(), digest_size=8).digest()
        # signed hashing: one byte picks the slot, one bit picks the sign
        vec[h[0] % DIM] += 1.0 if h[1] & 1 else -1.0
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        return vec
    return [x / norm for x in vec]
