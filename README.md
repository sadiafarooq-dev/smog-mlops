# Tomorrow's air in Pakistan: parallel and distributed MLOps

Predicts the air quality index (US AQI) for 30 cities in Pakistan, 24 hours ahead.
The website is live on AWS, in English and Urdu.

## Parallel and distributed computing
- **Distributed:** 10 cloud machines share 30 cities, 3 cities each (`.github/workflows/train.yml`).
- **Parallel:** each machine trains 18 model settings per city on all its CPUs (`smog/train.py`).
  Slow models start first, which balances the load.
- **Recorded:** every training run saves when each worker trained which model.
  The Parallel lab page draws it (`smog/publish.py`).
- **Found with the recording:** machines spent most of their time waiting for data, not training.
  Saving earlier downloads removes that wait.
- **Measured:** 1, 2 and 4 workers on one machine (`smog/benchmark.py`), and 1, 2, 5 and 10
  machines, three times each (`smog/scaling.py`). These tests use made-up data of the same size,
  because they measure time, not accuracy.

## MLOps
- **Data:** 3 years of hourly air and weather data per city, plus the weather forecasts as they
  were issued 24 hours earlier. The real weather of tomorrow is never used (`smog/data.py`).
  Earlier downloads are kept, so each run fetches only the new days.
- **Fair test:** the newest 15% of the data, compared with "tomorrow will be the same as now".
- **Tracking:** every experiment is recorded in MLflow on Databricks (`smog/track.py`).
- **Quality gate:** a new model goes live only if it beats the baseline and is at least 0.5%
  better than the live model on the same newest data.
- **Newest reading:** the current error corrects the next few hours, then fades (`smog/calibrate.py`).
- **Monitoring:** every hour, old forecasts are compared with what happened. A city gets a warning
  when its live error is more than 1.5 times the tested error, or when its inputs are outside
  the range the model learned from (`smog/monitor.py`).
- **Deployment:** a container on AWS Lambda serves the site (`app/`). GitHub logs in to AWS with a
  short-lived token, so no AWS password is stored. The live site is tested after each deployment.

## Explanations
`smog/explain.py` calculates Shapley values for groups of inputs. They show how the model reached
its answer, not what causes smog.

## Limits
- Data is from [Open-Meteo](https://open-meteo.com/) (CC BY 4.0) and CAMS. These are model
  estimates, not official station readings. Errors in CAMS itself are not measured here.
- CAMS has a coarse grid, so cities close to each other can have similar values.
- The outdoor advice follows the US AQI groups and is not medical advice.

## Run
    pip install -r requirements.txt
    python -m pytest -q
    python -m smog.train --city lahore
