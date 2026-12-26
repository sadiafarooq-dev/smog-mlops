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

## Real sensors

The satellite-based data misses much of the smog on the ground. `smog/realair.py` forecasts what the
real PM2.5 sensors will show over the next 24 hours.

| 34,403 past forecasts, 25 cities, July 2025 to December 2026 | Average error (RMSE, µg/m³) |
|---|---|
| Our model | **19.9** |
| Same as today | 23.3 |
| Satellite-based data (CAMS) | 47.8 |

Each month was forecast by a model that learned only from earlier months. The likely range was built to
hold 80% of real values and held 81%. For a city whose own sensors are hidden from the model, the error is
31.5 (nearby average 35.0, CAMS 45.8). Most sensors are low-cost and small cities have only one or two.

- `smog/realtrain.py` new readings and a new model every day. It goes live only if it beats "same as today".
- `smog/realserve.py` live forecasts, checks against the sensors, and automatic rollback of a bad model.

## Shared queue and crash test

`smog/queue.py` is a work queue on S3: claim with a conditional write, heartbeat, take over from a silent
machine, and save every result once. `smog/cluster.py` shares the tests above between 5 cloud machines and
kills one of them on purpose. Run it with **Actions > Real air sensors and crash test > Run workflow**.

Sensor data: Pakistan Air Quality Initiative (hawanama.org, CC BY 4.0), US embassy monitors through AirNow,
OpenAQ, collected in the smog-replay archive (github.com/zulfkicar/smog-replay). Values are city medians.

## Does smog travel with the wind?

`smog/wind.py` tests it in two ways. Without machine learning: does tomorrow's air follow a nearby city more
strongly when the wind blows from it? With the forecast model: is the error smaller with the wind, and is it
worse again when the wind is turned around (the control)? The live model uses the wind only if the test shows
a clear gain. The test itself was checked on made-up worlds with and without travelling smog.

## Smog alerts

People press "Get smog alerts" on the website and choose a city. When unhealthy air (above 150) is expected, their
phone or laptop shows a message in the evening. It uses Web Push, a standard of the browsers, so nobody needs an app,
an account or a phone number. `smog/push.py` signs every message and stores only the push address, city and language.
On an iPhone the website must first be added to the Home Screen.

`smog/telegram.py` is an optional Telegram bot. It is switched off, because Telegram is blocked in Pakistan.
