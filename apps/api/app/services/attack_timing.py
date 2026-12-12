from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import wraps
from threading import Lock
from time import perf_counter, process_time


_active = ContextVar('attack_timing', default=None)


class _Timings:
    def __init__(self):
        self.samples = defaultdict(list)
        self.lock = Lock()

    def record(self, key, elapsed, failed):
        with self.lock:
            self.samples[key].append((elapsed * 1000, failed))

    def report(self):
        with self.lock:
            return {key: _summary(samples) for key, samples in sorted(self.samples.items())}


def _summary(samples):
    times = sorted(elapsed for elapsed, _ in samples)
    return {'calls': len(times), 'errors': sum(failed for _, failed in samples),
            'total_ms': round(sum(times)), 'p50_ms': round(times[(len(times) - 1) // 2]),
            'p95_ms': round(times[(len(times) - 1) * 95 // 100])}


def profile_attack(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        timings = _Timings()
        started = process_time()
        token = _active.set(timings)
        try:
            result = function(*args, **kwargs)
            return {**result, 'io_metrics': timings.report(), 'recommend_cpu_ms': round((process_time() - started) * 1000)}
        finally:
            _active.reset(token)
    return wrapped


@contextmanager
def measure(key, clock=perf_counter):
    timings = _active.get()
    if timings is None:
        yield
        return
    started = clock()
    failed = True
    try:
        yield
        failed = False
    finally:
        timings.record(key, clock() - started, failed)


def submit_profiled(pool, function, *args, **kwargs):
    return pool.submit(copy_context().run, function, *args, **kwargs)
