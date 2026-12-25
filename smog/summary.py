"""Print one table for all cities (shown on the GitHub Actions page)."""
import json
from pathlib import Path

rows = [json.loads(f.read_text()) for f in sorted(Path("artifacts").rglob("metrics.json"))]


def rmse(r, key):
    return r[key]["rmse"] if r.get(key) else "-"


print("| City | Best model | RMSE | Without forecast | Baseline | Error lower by | Live model | Decision |")
print("|---|---|---|---|---|---|---|---|")
gains = []
for r in rows:
    gain = 100 * (1 - r["test"]["rmse"] / r["baseline_test"]["rmse"])
    gains.append(gain)
    print(f"| {r['city'].title()} | {r['best_model']} | {r['test']['rmse']} | "
          f"{rmse(r, 'test_without_forecast')} | {rmse(r, 'baseline_test')} | {gain:.1f}% | "
          f"{rmse(r, 'champion_test')} | "
          f"{'**Promoted**' if r['promoted'] else 'Kept old'}: {r['reason']} |")
if gains:
    print(f"\nAverage error reduction over {len(gains)} cities: **{sum(gains) / len(gains):.1f}%**")
