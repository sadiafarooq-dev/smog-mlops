"""A work queue shared by many cloud machines, built on AWS S3. No server is needed.

How machines share work safely:
  CLAIM      "Create this file ONLY IF it does not exist." S3 lets exactly one machine win.
  HEARTBEAT  While working, the owner rewrites its claim every few seconds: "still alive".
  TAKE OVER  A claim that has been silent for too long belongs to a dead machine. Another
             one replaces it with "write ONLY IF nobody changed it since I looked".
  FINISH     The result is also created "only if it does not exist". A slow machine that
             wakes up late can not save a second result.
"""
import json
import random
import threading
import time
from email.utils import parsedate_to_datetime

BEAT = 3          # seconds between "I am alive" messages
SILENT = 12       # after this long without a message, the owner counts as dead
LOOK = 5          # look for silent machines this often


class Queue:
    def __init__(self, s3, bucket, prefix, owner):
        self.s3, self.bucket, self.prefix, self.owner = s3, bucket, prefix.strip("/"), owner
        self.beats, self.looked_at = 0, 0
        self.finished, self.claims, self.free = {}, {}, []

    # ---- small helpers around S3
    def _put(self, key, value, **condition):
        """Returns the version (ETag), or None when the condition was not true."""
        from botocore.exceptions import ClientError
        try:
            r = self.s3.put_object(Bucket=self.bucket, Key=f"{self.prefix}/{key}",
                                   Body=json.dumps(value).encode(), **condition)
            return r["ETag"]
        except ClientError as e:
            status = e.response["ResponseMetadata"]["HTTPStatusCode"]
            if status in (409, 412):   # 412: someone else was first. 409: at the same moment
                return None
            raise

    def put(self, key, value):
        return self._put(key, value)

    def get(self, key):
        r = self.s3.get_object(Bucket=self.bucket, Key=f"{self.prefix}/{key}")
        return json.loads(r["Body"].read())

    def names(self, folder):
        """{name: (version, seconds since the last change)} using ONE clock: Amazon's."""
        out, token = {}, {}
        start = f"{self.prefix}/{folder}/"
        while True:
            r = self.s3.list_objects_v2(Bucket=self.bucket, Prefix=start, **token)
            now = parsedate_to_datetime(r["ResponseMetadata"]["HTTPHeaders"]["date"])
            for o in r.get("Contents", []):
                out[o["Key"][len(start):-5]] = (o["ETag"], (now - o["LastModified"]).total_seconds())
            if not r.get("IsTruncated"):
                return out
            token = {"ContinuationToken": r["NextContinuationToken"]}

    # ---- the queue
    def _claim(self, old_owner=None):
        self.beats += 1
        return {"owner": self.owner, "beat": self.beats, "at": time.time(), "from": old_owner}

    def take(self, tasks):
        """Get a task: (name, version, previous owner). ("wait",) or ("done",) otherwise.

        Lesson from our first test on real machines: when every worker tries the SAME next
        task, those with a slower connection always lose and stay idle. So every worker
        picks a RANDOM free task, and asks for a new list only when it needs one.
        """
        if time.time() - self.looked_at > LOOK:
            self._look(tasks)
        for _ in range(2):
            for t, (version, silent) in self.claims.items():   # rescue lost work first
                if t in tasks and t not in self.finished and silent > SILENT:
                    old = self.get(f"claims/{t}.json")["owner"]
                    version = self._put(f"claims/{t}.json", self._claim(old), IfMatch=version)
                    self.claims[t] = (version, 0)
                    if version:
                        return t, version, old
            while self.free:
                t = self.free.pop(random.randrange(len(self.free)))
                version = self._put(f"claims/{t}.json", self._claim(), IfNoneMatch="*")
                if version:
                    return t, version, None
                if time.time() - self.looked_at > 1:
                    break                       # our list is old, others were faster
            self._look(tasks)
            if all(t in self.finished for t in tasks):
                return ("done",)
        return ("wait",)

    def _look(self, tasks):
        self.finished, self.claims = self.names("done"), self.names("claims")
        self.free = [t for t in tasks if t not in self.finished and t not in self.claims]
        self.looked_at = time.time()

    def work(self, task, version, do):
        """Do the task while a second thread keeps saying "I am alive"."""
        stop, state = threading.Event(), {"version": version}

        def alive():
            while not stop.wait(BEAT):
                try:
                    v = self._put(f"claims/{task}.json", self._claim(), IfMatch=state["version"])
                except Exception:
                    continue               # a network problem: try again
                if v is None:
                    return                 # someone took this task over
                state["version"] = v
        beat = threading.Thread(target=alive, daemon=True)
        beat.start()
        try:
            return do(task)
        finally:
            stop.set()
            beat.join()

    def finish(self, task, result):
        """True only for the first machine that saves this task."""
        return self._put(f"done/{task}.json", result, IfNoneMatch="*") is not None
