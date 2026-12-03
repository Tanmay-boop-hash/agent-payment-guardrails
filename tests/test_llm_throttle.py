import threading, time
from src.payguard import llm

def test_throttle_spaces_calls_across_threads(monkeypatch):
    monkeypatch.setattr(llm, "MIN_INTERVAL", 0.2)
    monkeypatch.setattr(llm, "_next_slot", 0.0)
    stamps = []

    def worker():
        llm._wait_for_slot()
        stamps.append(time.monotonic())

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()

    stamps.sort()
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert all(gap >= 0.15 for gap in gaps) 