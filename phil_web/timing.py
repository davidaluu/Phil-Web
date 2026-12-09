# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import time
from collections.abc import Callable
from typing import TypeVar

Result = TypeVar("Result")


def run_timed(
    task: Callable[[], Result],
    clock_ns: Callable[[], int] = time.perf_counter_ns,
    output: Callable[[str], None] = print,
    waiting_seconds: Callable[[], float] | None = None,
) -> Result:
    started_ns = clock_ns()
    try:
        return task()
    finally:
        elapsed_ns = clock_ns() - started_ns
        if waiting_seconds is None:
            output(f"Task completed in {elapsed_ns / 1_000_000_000:.1f} seconds")
        else:
            waiting_ns = round(max(0.0, waiting_seconds()) * 1_000_000_000)
            waiting_ns = min(elapsed_ns, waiting_ns)
            active_ns = max(0, elapsed_ns - waiting_ns)
            output(
                f"Task completed in {active_ns / 1_000_000_000:.1f} seconds "
                f"({waiting_ns / 1_000_000_000:.1f} seconds waiting for you)"
            )
