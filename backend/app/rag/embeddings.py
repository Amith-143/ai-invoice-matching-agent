"""Pluggable embedding generation and tokenization for Stage 8 local RAG."""

from __future__ import annotations

import hashlib
import math
import re
import struct
from collections import Counter
from typing import Protocol

from app.core.config import Settings
from app.schemas.rag import RagError

TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._/-][a-z0-9]+)*|[₹$%]+|\d+(?:\.\d+)?")
STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "also",
        "am",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "done",
        "for",
        "from",
        "had",
        "has",
        "have",
        "having",
        "he",
        "how",
        "in",
        "is",
        "it",
        "its",
        "just",
        "may",
        "might",
        "more",
        "most",
        "must",
        "of",
        "on",
        "or",
        "shall",
        "should",
        "so",
        "such",
        "than",
        "that",
        "the",
        "then",
        "there",
        "these",
        "this",
        "those",
        "to",
        "very",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "would",
    }
)

# Domain-aligned query-side term expansions (applied strictly to queries to preserve corpus IDF purity)
DOMAIN_QUERY_EQUIVALENTS: dict[str, tuple[str, ...]] = {
    "waive": ("override", "cleared"),
    "unapproved": ("unsupported", "unlisted"),
    "roundoff": ("round",),
    "requisition": ("po",),
    "merchandise": ("item",),
}


def expand_query_terms(terms: list[str]) -> list[str]:
    """Expand recognized domain paraphrases on queries while retaining original order."""
    expanded = list(terms)
    for term in terms:
        if term in DOMAIN_QUERY_EQUIVALENTS:
            expanded.extend(DOMAIN_QUERY_EQUIVALENTS[term])
    return expanded


def tokenize_terms(text: str) -> list[str]:
    """Extract normalized domain-aware tokens (preserving INR amounts, codes, HSN, GSTIN terms)."""
    raw_tokens = TOKEN_RE.findall(text.lower().replace("₹", " inr "))
    cleaned: list[str] = []
    for tok in raw_tokens:
        if len(tok) <= 1 and not tok.isdigit():
            continue
        if tok in STOPWORDS:
            continue
        cleaned.append(tok)
        # Expand purely alphabetic hyphenated prose compounds (e.g. anti-self-approval -> self, approval)
        if "-" in tok and not any(c.isdigit() for c in tok):
            for part in tok.split("-"):
                if len(part) > 2 and part not in STOPWORDS:
                    cleaned.append(part)
    return cleaned


def _extract_hybrid_features(text: str) -> Counter[str]:
    """Build weighted unigram, word bigram, and character subword n-gram features."""
    terms = tokenize_terms(text)
    counts: Counter[str] = Counter()
    for term in terms:
        counts[f"w:{term}"] += 1.0
        # Subword char n-grams help match morphological variants (e.g., approve/approval, duplicate/duplicates)
        if len(term) >= 4 and not term.isdigit():
            padded = f"<{term}>"
            for n in (4,):
                for idx in range(len(padded) - n + 1):
                    counts[f"c:{padded[idx : idx + n]}"] += 0.35
    for idx in range(len(terms) - 1):
        counts[f"bg:{terms[idx]}_{terms[idx + 1]}"] += 0.85
    return counts


class EmbeddingProviderProtocol(Protocol):
    model_name: str
    dimension: int

    def embed_text(self, text: str, *, idf_weights: dict[str, float] | None = None) -> list[float]:
        ...


class LocalHybridFeatureEmbedder:
    """Zero-download, deterministic local L2-normalized dense feature embedder.

    Combines domain-aware unigrams, bigrams, and 4-char subword features via signed
    Murmur-style BLAKE2b feature hashing into float32-compatible L2-normalized vectors.
    """

    def __init__(self, *, dimension: int = 512) -> None:
        self.model_name = "local_hybrid_feature_512_v1"
        self.dimension = dimension

    @staticmethod
    def _bucket_and_sign(feature: str, dim: int) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        bucket_val, sign_val = struct.unpack("<II", digest)
        return bucket_val % dim, (1.0 if (sign_val & 1) == 0 else -1.0)

    def embed_text(self, text: str, *, idf_weights: dict[str, float] | None = None) -> list[float]:
        features = _extract_hybrid_features(text)
        vec = [0.0] * self.dimension
        for feat, tf in features.items():
            weight = 1.0 + math.log(max(tf, 1.0))
            if idf_weights and feat.startswith("w:"):
                term = feat[2:]
                weight *= idf_weights.get(term, 1.5)
            bucket, sign = self._bucket_and_sign(feat, self.dimension)
            vec[bucket] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            inv = 1.0 / norm
            vec = [round(v * inv, 7) for v in vec]
        return vec


def pack_vector(vec: list[float]) -> bytes:
    """Serialize float vector compactly as little-endian float32 bytes."""
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes, dimension: int) -> list[float]:
    return list(struct.unpack(f"<{dimension}f", blob))


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Dot product of already L2-normalized vectors, clamped to [0.0, 1.0] for scoring."""
    raw = sum(x * y for x, y in zip(a, b))
    return max(0.0, min(1.0, raw))


def build_embedding_provider(settings: Settings) -> LocalHybridFeatureEmbedder:
    """Instantiate the configured local embedding provider without downloading unapproved weights."""
    if settings.RAG_EMBEDDING_PROVIDER != "local_hybrid":
        raise RagError(
            501,
            "EMBEDDING_PROVIDER_NOT_AUTHORIZED",
            "External or neural embedding providers require explicit authorization and local setup.",
        )
    return LocalHybridFeatureEmbedder(dimension=settings.RAG_EMBEDDING_DIM)
