"""
RAG test script — verifies that pgvector queries return semantically relevant results.

Usage:
    docker compose run --rm worker python scripts/test_rag.py

Runs 4 test queries covering VIP, HOT, COLD, and ambiguous scenarios.

Each case also pins the top match recorded against the previous Pinecone-backed index
(`baseline_top_id` / `baseline_similarity`). pgvector's `<=>` returns cosine *distance* where
Pinecone returned cosine *similarity*; if that conversion is ever dropped, similarities
stay well-formed floats and only the ranking silently inverts — these baselines are what
catches it.
"""

import os
import sys
import time

import numpy as np
from google import genai
from google.genai import types as genai_types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import db  # noqa: E402

# ── Config ────────────────────────────────────────────────────────────────────

GEMINI_API_KEY   = os.environ["GEMINI_API_KEY"]
EMBEDDING_MODEL  = "gemini-embedding-001"
EMBEDDING_DIM    = 1024
TOP_K            = 3
BASELINE_TOLERANCE = 0.02

# ── Test queries ──────────────────────────────────────────────────────────────

TEST_QUERIES = [
    {
        "label": "VIP Lead — Fintech, 150 employees, high budget",
        "query": "B2B fintech company 150 employees high budget CTO technical buyer cloud infrastructure",
        "expected_category": "positive or sector",
        "expected_min_similarity": 0.70,
        "baseline_top_id": "nua-003",
        "baseline_similarity": 0.7484,
    },
    {
        "label": "HOT Lead — HealthTech startup, 60 employees, medium budget",
        "query": "healthtech startup 60 employees Series A compliance patient data medium budget",
        "expected_category": "positive or sector",
        "expected_min_similarity": 0.65,
        "baseline_top_id": "sec-002",
        "baseline_similarity": 0.7871,
    },
    {
        "label": "COLD Lead — Unknown sector, 5 employees, no budget",
        "query": "small company 5 employees no budget non-technical buyer no cloud",
        "expected_category": "red_flag",
        "expected_min_similarity": 0.50,
        "baseline_top_id": "red-001",
        "baseline_similarity": 0.7563,
    },
    {
        "label": "Mid-tier Lead — RetailTech, 200 employees, high budget seasonal",
        "query": "retail technology ecommerce company 200 employees high budget VP engineering microservices",
        "expected_category": "sector",
        "expected_min_similarity": 0.65,
        "baseline_top_id": "sec-003",
        "baseline_similarity": 0.7815,
    },
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def embed_query(text: str) -> list[float]:
    client = genai.Client(api_key=GEMINI_API_KEY)
    result = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=text,
        config=genai_types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=EMBEDDING_DIM,
        ),
    )
    return list(result.embeddings[0].values)


def to_similarity(distance: float) -> float:
    """Mirrors agent.py:_to_similarity — pgvector returns cosine distance."""
    return max(0.0, min(1.0 - distance, 1.0))


def run_query(query_text: str, top_k: int = TOP_K) -> list[dict]:
    vector = np.array(embed_query(query_text), dtype=np.float32)
    return db.conn().execute(
        "SELECT id, text, category, sector, embedding <=> %s AS distance "
        "FROM profiles ORDER BY distance LIMIT %s",
        (vector, top_k),
    ).fetchall()


def format_match(match) -> dict:
    return {
        "id": match["id"],
        "score": round(to_similarity(match["distance"]), 4),
        "category": match["category"],
        "sector": match["sector"],
        "text_snippet": match["text"][:120] + "...",
    }


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    print("=== Sentinel RAG Test Script ===\n")

    print("Querying the pgvector `profiles` table\n")

    all_passed = True

    for i, test in enumerate(TEST_QUERIES):
        print(f"[Test {i+1}/{len(TEST_QUERIES)}] {test['label']}")
        print(f"  Query: {test['query']}")

        matches = run_query(test["query"])

        if not matches:
            print("  FAIL: No results returned! Run scripts/seed_vectors.py first.\n")
            all_passed = False
            continue

        top = format_match(matches[0])

        print(f"  Top {len(matches)} results:")
        for match in matches:
            m = format_match(match)
            print(f"    [{m['score']:.4f}] [{m['category']:10}] {m['id']:10} — {m['text_snippet']}")

        checks = [
            (
                top["score"] >= test["expected_min_similarity"],
                f"top similarity={top['score']:.4f} (expected ≥{test['expected_min_similarity']})",
            ),
            (
                top["id"] == test["baseline_top_id"],
                f"top match={top['id']} (Pinecone baseline was {test['baseline_top_id']})",
            ),
            (
                abs(top["score"] - test["baseline_similarity"]) <= BASELINE_TOLERANCE,
                f"drift vs baseline={abs(top['score'] - test['baseline_similarity']):.4f} "
                f"(baseline {test['baseline_similarity']}, tolerance {BASELINE_TOLERANCE})",
            ),
        ]

        for ok, detail in checks:
            print(f"  {'PASS' if ok else 'FAIL'}: {detail}")
            if not ok:
                all_passed = False
        print()

        time.sleep(0.5)  # avoid hammering the API

    print("=" * 50)
    if all_passed:
        print("All RAG tests PASSED. Index matches the pre-migration baseline.")
    else:
        print(
            "Some tests FAILED. A uniform ranking inversion points at the\n"
            "distance→similarity conversion; isolated drift points at the index contents."
        )
    print("=" * 50)


if __name__ == "__main__":
    main()
