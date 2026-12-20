import sqlite3
from datetime import datetime

from feeder_monitor import Monitor
from prometheus_client import CollectorRegistry


def test_dispenses_are_events_not_status_snapshots(tmp_path):
    db = sqlite3.connect(tmp_path / "events.db")
    registry = CollectorRegistry()
    monitor = Monitor(db, [], registry)
    snapshot = {"14": 0, "15": 1}
    monitor.connect(snapshot, 1)
    assert registry.get_sample_value("feeder_dispensed_portions_total") == 0
    for second in [10, 10, 70]:
        monitor.report({"dps": {"15": 1}, "t": second}, second + 1)
    monitor.disconnect()
    assert registry.get_sample_value("feeder_online") == 0
    registry = CollectorRegistry()
    monitor = Monitor(db, [], registry)
    monitor.connect(snapshot, 80)
    monitor.report({"dps": {"14": 2}}, 81)
    assert registry.get_sample_value("feeder_faults") == 2
    assert registry.get_sample_value("feeder_dispensed_portions_total") == 2
    assert registry.get_sample_value("feeder_last_dispense_timestamp_seconds") == 71


def test_meal_coverage_and_grace_across_midnight(monkeypatch):
    due = datetime(2026, 12, 20, 23, 59).timestamp()
    monkeypatch.setattr("feeder_monitor.time.time", lambda: due - 300)
    db = sqlite3.connect(":memory:")
    registry = CollectorRegistry()
    meals = [(datetime.fromtimestamp(due).time(), 2)]
    monitor = Monitor(db, meals, registry)
    monitor.connect({"14": 0}, due - 300)
    monitor.report({"dps": {"15": 2}}, due + 14)
    monitor.check_meals(due + 90)
    assert not db.execute("SELECT * FROM meals").fetchall()
    monitor.check_meals(due + 121)
    due += 86400
    monitor.report({"dps": {"15": 1}}, due + 10)
    monitor.check_meals(due + 121)
    assert registry.get_sample_value("feeder_last_meal_missed") == 1
    due += 86400
    monitor.disconnect()
    monitor.connect({"14": 0, "15": 2}, due + 45)
    monitor.check_meals(due + 121)
    monitor.check_meals(due + 150)
    assert registry.get_sample_value("feeder_last_meal_missed") == 0
    assert registry.get_sample_value("feeder_last_meal_unobserved") == 1
    assert db.execute("SELECT outcome FROM meals ORDER BY scheduled").fetchall() == [
        ("observed",),
        ("missed",),
        ("unobserved",),
    ]
