"""The queue must be correct when machines race each other, crash or wake up late."""
import multiprocessing as mp
import time

import boto3
import pytest

import smog.cluster as cluster
import smog.queue as queue

moto_server = pytest.importorskip("moto.server")


@pytest.fixture
def s3(monkeypatch):
    server = moto_server.ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    for k, v in {"AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "x", "AWS_DEFAULT_REGION": "us-east-1",
                 "AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}", "BUCKET": "test-bucket", "NO_PROXY": "127.0.0.1"}.items():
        monkeypatch.setenv(k, v)
    c = boto3.client("s3")
    c.create_bucket(Bucket="test-bucket")
    yield c
    server.stop()


def test_only_one_machine_gets_a_task(s3):
    a, b = queue.Queue(s3, "test-bucket", "q1", "a"), queue.Queue(s3, "test-bucket", "q1", "b")
    assert a.take(["t"])[0] == "t"
    assert b.take(["t"]) == ("wait",)
    assert a.finish("t", 1) and not b.finish("t", 2)     # the first result stays
    assert a.get("done/t.json") == 1
    assert b.take(["t"]) == ("done",)


def test_silent_machine_loses_its_task(s3, monkeypatch):
    monkeypatch.setattr(queue, "SILENT", 1)
    a, b, c = (queue.Queue(s3, "test-bucket", "q2", n) for n in "abc")
    _, old, _ = a.take(["t"])
    time.sleep(2.5)
    name, new, owner = b.take(["t"])
    assert (name, owner) == ("t", "a") and new != old
    assert c.take(["t"]) == ("wait",)                    # b is alive, c must wait
    assert a._put("claims/t.json", {}, IfMatch=old) is None   # a wakes up: too late


def test_working_machine_keeps_a_long_task(s3, monkeypatch):
    monkeypatch.setattr(queue, "SILENT", 2)
    monkeypatch.setattr(queue, "BEAT", 0.3)
    a, b = queue.Queue(s3, "test-bucket", "q3", "a"), queue.Queue(s3, "test-bucket", "q3", "b")
    _, version, _ = a.take(["t"])
    seen = []

    def slow(_):
        for _ in range(5):
            time.sleep(1)
            seen.append(b.take(["t"]))
    a.work("t", version, slow)
    assert seen == [("wait",)] * 5


def test_a_free_task_never_hides_lost_work(s3, monkeypatch):
    monkeypatch.setattr(queue, "SILENT", 1)
    a, b = queue.Queue(s3, "test-bucket", "rescue", "a"), queue.Queue(s3, "test-bucket", "rescue", "b")
    a.take(["lost"])
    time.sleep(2.5)
    assert b.take(["lost", *[f"free{i}" for i in range(20)]])[::2] == ("lost", "a")


def test_answers_are_compared_fairly():
    row = ["2026-01-01T00", "lahore", 100.0]
    one = {"t": ("intel", [[*row, 90.0]]), "u": ("intel", [[*row, 80.0]])}
    two = {"t": ("intel", [[*row, 90.0]]), "u": ("amd", [[*row, 80.4]])}
    r = cluster.compare(one, two)
    assert (r["same_cpu"], r["same_cpu_equal"], r["changed"], r["largest"]) == (1, 1, 1, 0.4)


def slow_square(task, table, weather):
    time.sleep(0.5)
    return [[task, int(task[1:]) ** 2]]


def machine(mode, number, tasks):
    queue.BEAT, queue.SILENT = 0.5, 3
    cluster.phase(mode, "models/queue/test/1", number, 3, 2, tasks, (None, None), slow_square)


@pytest.mark.parametrize("mode", ["fixed", "queue", "fixed_crash", "queue_crash"])
def test_three_machines_and_a_crash(s3, mode):
    tasks = [f"t{i}" for i in range(30)]
    team = [mp.get_context("spawn").Process(target=machine, args=(mode, i, tasks)) for i in range(3)]
    for p in team:
        p.start()
    for p in team:
        p.join(120)
        assert p.exitcode == 0
    r, answers = cluster.collect(queue.Queue(s3, "test-bucket", f"models/queue/test/1/{mode}", "x"), mode, tasks)
    if mode == "fixed_crash":
        assert r["crash"]["never_done"] > 0 and r["finished"] == 30 - r["crash"]["never_done"]
        return
    assert r["finished"] == 30 and {t: rows for t, (_, rows) in answers.items()} == {t: [[t, int(t[1:]) ** 2]] for t in tasks}
    if mode == "queue_crash":
        c = r["crash"]
        assert c["machine"] == 2 and c["interrupted"] >= 1 and c["never_done"] == 0
        assert 0 < c["noticed_after"] <= c["recovered_after"] < 30
