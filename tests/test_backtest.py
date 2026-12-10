import csv
import random

import backtest
import cnpj


def test_backtest_summary_and_outcome_blindness(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cnpj, "OFFLINE", True)
    path = str(tmp_path / "leads.csv")
    backtest.synthetic(path, n=40, seed=3)
    icp = __import__("json").load(open(path.replace(".csv", "_icp.json")))
    cache = path.replace(".csv", "_cache.json")
    out = backtest.run(path, icp, str(tmp_path / "r1.csv"), cache, use_llm=False, offline=True)
    printed = capsys.readouterr().out
    assert f"{out['ganhos_hot']} dos {out['ganhos']} negócios ganhos seriam HOT" in printed
    ranking = list(csv.DictReader(open(tmp_path / "r1.csv")))
    assert [float(r["score"]) for r in ranking] == sorted((float(r["score"]) for r in ranking), reverse=True)

    # Shuffle the outcome column: every score must stay the same.
    rows = list(csv.DictReader(open(path)))
    outcomes = [r["resultado"] for r in rows]
    random.Random(1).shuffle(outcomes)
    with open(tmp_path / "shuffled.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows({**r, "resultado": o} for r, o in zip(rows, outcomes))
    backtest.run(str(tmp_path / "shuffled.csv"), icp, str(tmp_path / "r2.csv"), cache, use_llm=False, offline=True)
    by_line = lambda p: {r["linha"]: r["score"] for r in csv.DictReader(open(p))}  # noqa: E731
    assert by_line(tmp_path / "r1.csv") == by_line(tmp_path / "r2.csv")


def test_outcome_parsing():
    assert backtest.outcome("Ganho") == "won" and backtest.outcome("closedlost") == "lost"
    assert backtest.outcome("em negociação") == "open"
