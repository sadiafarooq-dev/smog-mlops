"""Collect the models that passed the quality gate, ready to go live."""
import json
import shutil
from pathlib import Path

out = Path("release")
out.mkdir(exist_ok=True)
for f in sorted(Path("artifacts").rglob("metrics.json")):
    r = json.loads(f.read_text())
    if r["promoted"]:
        shutil.copy(f.parent / "model.joblib", out / f"{r['city']}.joblib")
        shutil.copy(f, out / f"{r['city']}.json")
        print("going live:", r["city"], r["best_model"])
