"""The background worker: one thread inside the server, so a single press of play (or one
container) runs everything. Each job runs on its own schedule; a failing job is logged and
retried next time, never stopping the others."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .config import Settings

log = logging.getLogger("members.worker")


@dataclass
class Job:
    name: str
    every: float  # seconds
    run: Callable[[Settings], None]
    last: float = 0.0


# Features add their jobs here.
JOBS: list[Job] = []


class Worker:
    def __init__(self, settings: Settings, tick: float = 5.0) -> None:
        self.settings = settings
        self.tick = tick
        self.jobs = [Job(j.name, j.every, j.run) for j in JOBS]

    def run_due(self, moment: float | None = None) -> None:
        moment = time.monotonic() if moment is None else moment
        for job in self.jobs:
            if moment - job.last >= job.every:
                job.last = moment
                try:
                    job.run(self.settings)
                except Exception:
                    log.exception("Job %s failed", job.name)

    def run(self, stop: threading.Event) -> None:
        log.info("Worker started with %d jobs", len(self.jobs))
        while not stop.is_set():
            self.run_due()
            stop.wait(self.tick)
