# Smog Forecasting for Pakistan: parallel and distributed MLOps

Predicts the air quality index (US AQI) 24 hours ahead for 10 Pakistani cities.

## How it works
1. **Data:** downloads 3 years of hourly air and weather data per city (`smog/data.py`).
2. **Distributed training:** GitHub Actions gives each city its own cloud machine.
3. **Parallel training:** each machine trains 18 model settings across its CPUs (`smog/train.py`),
   including random forests, boosting and a neural network. Slow models start first to balance the load.
4. **Weather forecasts:** models see the forecast for tomorrow exactly as it was issued 24 hours
   earlier, never the real weather of tomorrow, because that would be cheating.
5. **Fair test:** the best model is tested on the newest 15% of data and compared
   with a simple baseline ("tomorrow will be the same as now").
6. **Quality gate:** a new model goes live only if it beats the baseline and is at least
   0.5% better than the live model on the same newest data.
7. **Experiment tracking:** every model is recorded in MLflow on Databricks (`smog/track.py`).
8. **Speed tests:** `smog/benchmark.py` measures 1, 2 and 4 workers on one machine.
   `smog/scaling.py` measures 1, 2, 5 and 10 machines. Both use made-up data of the
   same size, because they measure time, not accuracy.
9. **Live website on AWS:** a container on AWS Lambda serves the website and the API (`app/`).
   Models and predictions are kept in a private S3 bucket. AWS refreshes the predictions every hour.
10. **Safe deployment:** GitHub logs in to AWS with a short-lived token (OIDC), so no AWS password
   is stored. After each deployment the live website is tested automatically.
11. **Newest reading:** today's error of the model corrects the next few hours and then fades
   (`smog/calibrate.py`). How fast it fades is learned on validation data and tested on unseen data.

## Status
- [x] Part 1: data, parallel training, tests, daily automation
- [x] Part 2: forecasts, more models, experiment tracking, quality gate, multi-machine test
- [x] Part 3: prediction API and dashboard on AWS
- [ ] Part 4: drift monitoring

## Run
    pip install -r requirements.txt
    python -m pytest -q
    python -m smog.train --city lahore

Data: [Open-Meteo](https://open-meteo.com/) (CC BY 4.0), using CAMS air quality data.
These are model estimates, not readings from official ground stations. The models learn to
predict the CAMS estimate, so errors in CAMS itself are not measured here.
