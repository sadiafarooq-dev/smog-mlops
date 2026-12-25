"""Record every experiment in MLflow (hosted free on Databricks)."""
import os
import signal
import time

EXPERIMENT = "/Shared/smog-forecasting"
TIME_LIMIT = int(os.environ.get("TRACKING_TIME_LIMIT", 300))  # seconds


def _too_slow(*_):
    raise SystemExit("time limit reached")


def log_report(report):
    if not os.environ.get("DATABRICKS_TOKEN") and not os.environ.get("MLFLOW_TRACKING_URI"):
        print("::warning::MLflow tracking skipped: the DATABRICKS_TOKEN secret is not set.")
        return False
    signal.signal(signal.SIGALRM, _too_slow)
    signal.alarm(TIME_LIMIT)  # never let slow tracking block the training job
    try:
        _log(report)
        print("Recorded in MLflow.")
        return True
    except (Exception, SystemExit) as e:  # a tracking problem must not throw away a trained model
        print(f"::warning::MLflow tracking failed: {type(e).__name__}: {str(e)[:300]}")
        return False
    finally:
        signal.alarm(0)


def _log(r):
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "3")
    import mlflow

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "databricks"))
    for attempt in range(4):  # 10 machines may try to create it at the same moment
        try:
            mlflow.set_experiment(EXPERIMENT)
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))

    tags = {"city": r["city"], "git_commit": os.environ.get("GITHUB_SHA", "local")[:7],
            "github_run": os.environ.get("GITHUB_RUN_NUMBER", "local")}
    with mlflow.start_run(run_name=f"{r['city']}-best", tags={**tags, "kind": "best"}):
        mlflow.log_params({"model": r["best_model"], "rows": r["rows"],
                           "data_from": r["data_from"], "data_to": r["data_to"],
                           "workers": r["workers"], "decision": r["reason"]})
        m = {"test_rmse": r["test"]["rmse"], "test_mae": r["test"]["mae"],
             "baseline_rmse": r["baseline_test"]["rmse"],
             "improvement_percent": 100 * (1 - r["test"]["rmse"] / r["baseline_test"]["rmse"]),
             "promoted": int(r["promoted"]), "search_seconds": r["search_seconds"]}
        m["first_6_hours_rmse_before"] = r["calibration"]["first_6_hours_before"]
        m["first_6_hours_rmse_after"] = r["calibration"]["first_6_hours_after"]
        if r["champion_test"]:
            m["live_model_rmse"] = r["champion_test"]["rmse"]
        if r["test_without_forecast"]:
            m["rmse_without_forecast"] = r["test_without_forecast"]["rmse"]
        m.update({f"val_rmse_{c['model']}": c["rmse"] for c in r["all_models"]})  # all 18
        mlflow.log_metrics(m)
        for c in r["all_models"][:5]:  # the best 5 also get their own row
            with mlflow.start_run(run_name=f"{r['city']}-{c['model']}", nested=True,
                                  tags={**tags, "kind": "candidate"}):
                mlflow.log_param("model", c["model"])
                mlflow.log_metrics({"val_rmse": c["rmse"], "val_mae": c["mae"],
                                    "fit_seconds": c["seconds"]})
