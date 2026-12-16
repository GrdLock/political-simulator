"""Deterministic, order-independent random streams."""

import hashlib

import numpy as np


def rng_for(seed: int, stream: str, month: int = 0) -> np.random.Generator:
    h = hashlib.blake2b(stream.encode(), digest_size=8).digest()
    words = [seed & 0xFFFFFFFF, int.from_bytes(h[:4]), int.from_bytes(h[4:]), month]
    return np.random.default_rng(np.random.SeedSequence(words))
