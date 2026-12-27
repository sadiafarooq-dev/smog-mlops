# ClearSky Pakistan

**Fault-Tolerant Parallel and Distributed Smog Forecasting**

COMSATS University Islamabad, Parallel and Distributed Computing, section SP23-BCS-B.
Submitted to Sir Gohar Liaqat.

By Sadia Farooq, Laiba Batool, Ameema Fatima, Ramish Noor and Noor Fatima.

Forecasts the air quality of 30 cities in Pakistan, 24 hours ahead. The website runs on AWS, in English and Urdu.
An Android app shows the same live website.

- Website: https://g7g3zzradi4fj3hotia74jwv3a0pxrlq.lambda-url.ap-southeast-2.on.aws/
- Code on GitHub: https://github.com/sadiafarooq-dev/smog-mlops

## Where to find what

| Course topic | File |
|---|---|
| Distributed training, 10 machines | `.github/workflows/train.yml` |
| Parallel training, 4 workers in each machine | `smog/train.py` (function `search`) |
| Shared queue: claim, heartbeat, take over, save once | `smog/queue.py` |
| Crash test on 5 machines | `smog/cluster.py` |
| Speedup with 1, 2, 5 and 10 machines | `smog/scaling.py` |
| Speedup with 1, 2 and 4 workers | `smog/benchmark.py` |

| Folder | Content |
|---|---|
| `smog/` | Data, models, parallel work, queue, monitoring |
| `app/` | The website, the hourly work on AWS Lambda, and the finished Android app (`clearsky.apk`) |
| `android/` | Source code of the Android app |
| `aws/` | Setup and deployment on AWS |
| `tests/` | 73 automatic tests |
| `data/` | Readings of the real sensors |
| `.github/workflows/` | The daily automatic jobs |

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
Needs Python 3.13. We ran it on Linux, the same system as the cloud machines.

    pip install -r requirements.txt
    python -m pytest -q                             # all 73 tests, about 2 minutes
    python -m smog.benchmark --workers 1 2 4        # parallel speedup, about 2 minutes, made-up data
    python -m smog.train --city lahore              # trains 18 models for Lahore, needs internet

The times and the speedup depend on the computer. The results in the report come from the cloud machines.
The parts for 5 and 10 machines run on GitHub Actions and need the project's AWS storage.

## Real sensors

The satellite-based data misses much of the smog on the ground. `smog/realair.py` forecasts what the
real PM2.5 sensors will show over the next 24 hours.

| 35,632 past forecasts, 26 cities, July 2025 to December 2026 | Average error (RMSE, µg/m³) |
|---|---|
| Our model | **20.7** |
| Same as today | 24.4 |
| Satellite-based data (CAMS) | 48.4 |

Each month was forecast by a model that learned only from earlier months. The likely range was built to
hold 80% of real values and held 81%. For a city whose own sensors are hidden from the model, the average
error is 32.0. Most sensors are low-cost and small cities have only one or two.

- `smog/realtrain.py` new readings and a new model every day. It goes live only if it beats "same as today".
- When a sensor report arrives incomplete, `smog/realserve.py` asks for it again. A city also works alone when all others are silent.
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

## Android app

`android/` is a small app without extra libraries. It opens the live website in full screen and adds a start screen,
the back button and a message in English and Urdu when there is no internet. Links to other websites open in the browser.
It is not a separate native app, and it has no smog alerts. `android/build.sh` builds it without Android Studio.
The website offers it under "ClearSky on your phone". It needs Android 7 or newer.

## Smog alerts

People press "Get smog alerts" on the website and choose a city. When unhealthy air (above 150) is expected, their
phone or laptop shows a message in the evening. It uses Web Push, a standard of the browsers, so nobody needs an app,
an account or a phone number. `smog/push.py` signs every message and stores only the push address, city and language.
On an iPhone the website must first be added to the Home Screen.

`smog/telegram.py` is an optional Telegram bot. It is switched off, because Telegram is blocked in Pakistan.
