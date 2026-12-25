"""Print one table for all cities (shown on the GitHub Actions page)."""
import json
from pathlib import Path

rows = [json.loads(f.read_text()) for f in sorted(Path("artifacts").rglob("metrics.json"))]
print("| City | Best model | RMSE | Baseline RMSE | Beats baseline? | Search time (s) |")
print("|---|---|---|---|---|---|")
for r in rows:
    print(f"| {r['city'].title()} | {r['best_model']} | {r['test']['rmse']} | "
          f"{r['baseline_test']['rmse']} | {'Yes' if r['beats_baseline'] else 'No'} | "
          f"{r['search_seconds']} |")
