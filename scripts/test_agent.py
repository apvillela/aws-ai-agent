"""
Live agent check on real public data: three leads whose expected tier is known.

    docker compose run --rm worker python scripts/test_agent.py          # no LLM, free
    docker compose run --rm worker python scripts/test_agent.py --llm    # agent writes the reason (≈3 Gemini calls per lead)

Needs network (registro.br, the companies' sites, BrasilAPI). The CI unit suite in tests/
covers the same paths offline.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from agent import MemoryBudget, enrich_lead  # noqa: E402

CASES = [
    ("contato-847b@totvs.com", "HOT", "software house, porte Demais, 40+ anos"),
    ("contato-02a0@wimol.com.br", "HOT", "indústria de molas, registro.br"),
    ("contato-797c@gmail.com", "COLD", "e-mail pessoal, sem CNPJ"),
]


def main() -> bool:
    use_llm = "--llm" in sys.argv
    budget = MemoryBudget(0.02)
    ok = True
    for email, expected, why in CASES:
        out = enrich_lead({"contact_email": email}, budget=budget, use_llm=use_llm)
        passed = out["tier"] == expected
        ok &= passed
        print(f"{'PASS' if passed else 'FAIL'} {email:28} {out['tier']:4} {out['score']:5.1f} (esperado {expected}: {why})")
        print(f"     tools={out['tools_called']} llm={out['llm_used']}\n     {out['summary'][:220]}")
    print(f"\nLLM: {budget.calls} chamadas, US$ {budget.spent:.5f}")
    print("All agent checks PASSED." if ok else "Some agent checks FAILED.")
    return ok


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
