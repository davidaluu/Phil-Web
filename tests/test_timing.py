# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import unittest
from unittest.mock import Mock

from phil_web.timing import run_timed


class RunTimedTests(unittest.TestCase):
    def test_reports_seconds_rounded_to_one_decimal_place(self) -> None:
        clock = Mock(side_effect=[1_000_000_000, 3_450_000_000])
        output = Mock()

        result = run_timed(lambda: "done", clock_ns=clock, output=output)

        self.assertEqual(result, "done")
        output.assert_called_once_with("Task completed in 2.5 seconds")

    def test_each_call_has_an_independent_measurement(self) -> None:
        clock = Mock(side_effect=[
            0, 700_000_000,
            4_000_000_000, 6_400_000_000,
        ])
        output = Mock()

        run_timed(lambda: None, clock_ns=clock, output=output)
        run_timed(lambda: None, clock_ns=clock, output=output)

        self.assertEqual(
            [call.args[0] for call in output.call_args_list],
            ["Task completed in 0.7 seconds", "Task completed in 2.4 seconds"],
        )

    def test_reports_time_and_reraises_the_original_exception(self) -> None:
        clock = Mock(side_effect=[10, 1_200_000_010])
        output = Mock()
        error = RuntimeError("original task failure")

        def fail():
            raise error

        with self.assertRaises(RuntimeError) as raised:
            run_timed(fail, clock_ns=clock, output=output)

        self.assertIs(raised.exception, error)
        output.assert_called_once_with("Task completed in 1.2 seconds")


if __name__ == "__main__":
    unittest.main()
