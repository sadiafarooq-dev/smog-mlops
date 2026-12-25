# Smog Forecasting for Pakistan: parallel and distributed MLOps

Predicts the air quality index (US AQI) 24 hours ahead for 10 Pakistani cities.

## How it works
1. **Data:** downloads 3 years of hourly air and weather data per city (`smog/data.py`).
2. **Distributed training:** GitHub Actions gives each city its own cloud machine.
3. **Parallel training:** each machine trains 10 model settings across its CPUs (`smog/train.py`).
4. **Fair test:** the best model is tested on the newest 15% of data and compared
   with a simple baseline ("tomorrow will be the same as now").
5. **Speedup:** `smog/benchmark.py` measures speedup, efficiency and serial fraction.
   It uses made-up data of the same size, because it measures time, not accuracy.

## Status
- [x] Part 1: data, parallel training, tests, daily automation
- [ ] Part 2: experiment tracking, keep a new model only if it is better
- [ ] Part 3: prediction API and dashboard on AWS
- [ ] Part 4: drift monitoring

## Run
    pip install -r requirements.txt
    python -m pytest -q
    python -m smog.train --city lahore

Data: [Open-Meteo](https://open-meteo.com/) (CC BY 4.0), using CAMS air quality data.
These are model estimates, not readings from official ground stations.
