import argparse
import json
import logging
import sqlite3
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import tinytuya
from prometheus_client import CollectorRegistry, Counter, Gauge, start_http_server

log = logging.getLogger(__name__)


class Monitor:
    def __init__(self, db, meals, registry):
        self.db = db
        self.meals = meals
        self.connected_since = None
        self.faults = None
        db.executescript("""
            CREATE TABLE IF NOT EXISTS dispenses (
                received REAL PRIMARY KEY, device_time INTEGER, portions INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meals (
                scheduled INTEGER PRIMARY KEY, expected INTEGER NOT NULL, outcome TEXT NOT NULL
            );
        """)

        def gauge(name, help):
            return Gauge("feeder_" + name, help, registry=registry)

        self.online = gauge("online", "Authenticated LAN session is responsive.")
        self.fault_bitmap = gauge("faults", "Last reported fault bitmap (DP 14).")
        self.fault_bitmap.set(float("nan"))
        self.last_time = gauge(
            "last_dispense_timestamp_seconds",
            "Local receipt time of the last dispense report.",
        )
        self.last_size = gauge(
            "last_dispense_portions", "Portions in the last dispense report."
        )
        self.portions = Counter(
            "feeder_dispensed_portions",
            "Portions reported in observed dispense events.",
            registry=registry,
        )
        self.missed = Counter(
            "feeder_missed_meals",
            "Meals without a matching report despite coverage.",
            registry=registry,
        )
        self.last_meal = gauge(
            "last_meal_timestamp_seconds", "Due time of the last assessed meal."
        )
        self.missing = gauge(
            "last_meal_missed", "Last meal had no matching report despite coverage."
        )
        self.unknown = gauge(
            "last_meal_unobserved",
            "A monitoring gap prevented verification of the last meal.",
        )

        self.portions.inc(
            db.execute("SELECT total(portions) FROM dispenses").fetchone()[0]
        )
        self.missed.inc(
            db.execute("SELECT count(*) FROM meals WHERE outcome='missed'").fetchone()[
                0
            ]
        )
        self.last = db.execute(
            "SELECT * FROM dispenses ORDER BY received DESC LIMIT 1"
        ).fetchone()
        if self.last:
            self.last_time.set(self.last[0])
            self.last_size.set(self.last[2])
        row = db.execute(
            "SELECT scheduled, outcome FROM meals ORDER BY scheduled DESC LIMIT 1"
        ).fetchone()
        self.checked = row[0] if row else time.time() - 120
        if row:
            self.publish_meal(*row)

    def set_faults(self, data):
        if "14" in data and data["14"] != self.faults:
            self.faults = data["14"]
            self.fault_bitmap.set(self.faults)
            log.info("Fault bitmap: %s", self.faults)

    def connect(self, snapshot, now):
        # status() includes the previous feed, even after a reconnect.
        self.set_faults(snapshot)
        self.connected_since = now
        self.online.set(1)

    def disconnect(self):
        self.connected_since = None
        self.online.set(0)

    def report(self, packet, now):
        data = packet.get("dps", {})
        self.set_faults(data)
        portions = data.get("15", 0)
        if portions <= 0:
            return
        stamp = packet.get("t")
        # Repeated reports can share a timestamp. Equal portions alone aren't duplicates.
        if (
            stamp
            and self.last
            and self.last[1:] == (stamp, portions)
            and now - self.last[0] < 30
        ):
            return
        self.last = (now, stamp, portions)
        with self.db:
            self.db.execute("INSERT INTO dispenses VALUES (?, ?, ?)", self.last)
        self.portions.inc(portions)
        self.last_time.set(now)
        self.last_size.set(portions)
        log.info("Dispense report: %d portions, device time %s", portions, stamp)

    def publish_meal(self, due, outcome):
        self.last_meal.set(due)
        self.missing.set(int(outcome == "missed"))
        self.unknown.set(int(outcome == "unobserved"))

    def check_meals(self, now):
        # Use the host's local clock, not the feeder's potentially unsynced clock.
        today = datetime.fromtimestamp(now).date()
        for day in (today - timedelta(days=1), today):
            for at, portions in self.meals:
                due = int(datetime.combine(day, at).timestamp())
                if not self.checked < due <= now - 120:
                    continue
                seen = self.db.execute(
                    "SELECT 1 FROM dispenses WHERE received BETWEEN ? AND ? AND portions = ?",
                    (due - 30, due + 120, portions),
                ).fetchone()
                if seen:
                    outcome = "observed"
                elif self.connected_since is None or self.connected_since > due - 30:
                    outcome = "unobserved"
                else:
                    outcome = "missed"
                    self.missed.inc()
                with self.db:
                    self.db.execute(
                        "INSERT INTO meals VALUES (?, ?, ?)", (due, portions, outcome)
                    )
                self.checked = due
                self.publish_meal(due, outcome)
                log.info("Meal at %s (%d portions): %s", at, portions, outcome)


def listen(device, monitor):
    snapshot = device.status() or {}
    if "14" not in snapshot.get("dps", {}):
        raise ConnectionError("No initial feeder status")
    # Surface disconnects instead of silently reconnecting across a meal window.
    device.set_socketRetryLimit(0)
    monitor.connect(snapshot["dps"], time.time())
    log.info("Connected to feeder")
    beat = last_reply = time.monotonic()
    while True:
        if time.monotonic() - beat >= 10:
            if device.heartbeat(nowait=True):
                raise ConnectionError("Heartbeat send failed")
            beat = time.monotonic()
        packet = device.receive()
        if packet and ("Err" in packet or "Error" in packet):
            raise ConnectionError("Receive failed")
        # TinyTuya returns None for both an empty heartbeat ACK and a read timeout.
        if device.raw_recv:
            last_reply = time.monotonic()
        if time.monotonic() - last_reply > 25:
            raise TimeoutError("No heartbeat response")
        if packet:
            monitor.report(packet, time.time())
        monitor.check_meals(time.time())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--credentials", required=True, type=Path)
    parser.add_argument("--schedule", required=True, type=Path)
    parser.add_argument("--database", required=True)
    parser.add_argument("--address", required=True)
    parser.add_argument("--listen", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9817)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    credentials = json.loads(args.credentials.read_text())
    meals = sorted(
        (datetime.strptime(m["time"], "%H:%M").time(), m["portions"])
        for m in tomllib.loads(args.schedule.read_text())["meal"]
    )
    registry = CollectorRegistry()
    monitor = Monitor(sqlite3.connect(args.database), meals, registry)
    start_http_server(args.port, addr=args.listen, registry=registry)
    while True:
        device = tinytuya.Device(
            credentials["device_id"],
            args.address,
            credentials["local_key"],
            version=3.5,
            persist=True,
            connection_timeout=3,
            connection_retry_limit=1,
        )
        try:
            listen(device, monitor)
        except OSError as exc:
            log.warning("Feeder offline: %s", exc)
        finally:
            monitor.disconnect()
            device.close()
        monitor.check_meals(time.time())
        time.sleep(5)
