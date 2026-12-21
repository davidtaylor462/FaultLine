import hashlib
import math
import re

from app.models.knowledge import EMBEDDING_DIM

_TOKEN = re.compile(r"[a-z0-9][a-z0-9_\-]*")


def hash_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Deterministic, offline bag-of-words embedding (feature hashing, L2-normalised).

    Stand-in for a real model so seeding and demos work without credentials; the LLM gateway
    (Phase 4) supplies real embeddings. Texts sharing vocabulary have high cosine similarity.
    """
    v = [0.0] * dim
    for tok in _TOKEN.findall(text.lower()):
        h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=4).digest(), "big")
        v[h % dim] += 1.0
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]
