from __future__ import annotations

import logging
import time


class CollectorService:
    def __init__(self, config, engine, logger: logging.Logger | None = None) -> None:
        self.config = config
        self.engine = engine
        self.logger = logger or logging.getLogger(__name__)

    def run_once(self, jobs: list | None = None) -> list:
        selected_jobs = jobs or self.config.jobs
        return [self.engine.execute_job(job) for job in selected_jobs]

    def run_forever(self, jobs: list | None = None) -> None:
        selected_jobs = jobs or self.config.jobs
        next_run = {job.name: 0.0 for job in selected_jobs}

        while True:
            current = time.monotonic()
            due_jobs = [job for job in selected_jobs if current >= next_run[job.name]]
            if not due_jobs:
                sleep_for = min(
                    self.config.runtime.sleep_seconds,
                    max(min(next_run.values()) - current, 0.1),
                )
                time.sleep(sleep_for)
                continue

            for job in due_jobs:
                try:
                    self.engine.execute_job(job)
                except Exception:
                    self.logger.exception("Job '%s' failed.", job.name)
                finally:
                    next_run[job.name] = time.monotonic() + job.interval_seconds
