# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from phil_web.actions import Action, ActionExecutor
from phil_web.browser import Browser, ScrollOutcome
from phil_web.screen import ScreenTracker


class BrowserScrollTests(unittest.TestCase):
    def make_browser(self) -> Browser:
        browser = Browser.__new__(Browser)
        browser.settings = SimpleNamespace(action_timeout=5)
        return browser

    def test_found_offscreen_target_is_scrolled_into_view_before_incremental_scroll(self) -> None:
        browser = self.make_browser()
        frame = Mock()
        locator = Mock()
        browser._capture_scroll_state = Mock(side_effect=[
            [{"root": {"top": 0}, "nested": []}],
            [{"root": {"top": 640}, "nested": []}],
        ])
        browser._find_target_locator = Mock(return_value=(frame, locator))
        browser._scroll_candidates = Mock()

        result = browser.scroll(None, 0.5, True, target="Continue")

        self.assertTrue(result.moved)
        self.assertTrue(result.target_found)
        locator.evaluate.assert_called_once_with(
            "(el) => el.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'})"
        )
        browser._scroll_candidates.assert_not_called()

    def test_boundary_in_requested_container_falls_back_to_another_container(self) -> None:
        browser = self.make_browser()
        frame = Mock()
        requested = Mock()
        nested = Mock()
        browser._capture_scroll_state = Mock(return_value=[{"root": {"top": 0}, "nested": []}])
        browser._find_target_locator = Mock(return_value=None)
        browser._scroll_candidates = Mock(return_value=[
            (frame, requested, "requested container m1_1"),
            (frame, None, "page"),
            (frame, nested, "nested container m1_2"),
        ])
        browser._scroll_candidate = Mock(side_effect=[
            {"before": 300, "after": 300, "max": 300, "requested": 500},
            {"before": 0, "after": 0, "max": 0, "requested": 500},
            {"before": 0, "after": 500, "max": 1200, "requested": 500},
        ])

        result = browser.scroll("m1_1", 0.5, True)

        self.assertTrue(result.moved)
        self.assertIn("Requested container was at its boundary", result.message)
        self.assertIn("nested container m1_2", result.message)
        self.assertAlmostEqual(browser._scroll_candidate.call_args_list[0].args[3], 0.775)

    def test_no_movement_reports_a_boundary_after_all_candidates_are_checked(self) -> None:
        browser = self.make_browser()
        frame = Mock()
        browser._capture_scroll_state = Mock(return_value=[{"root": {"top": 0}, "nested": []}])
        browser._find_target_locator = Mock(return_value=None)
        browser._scroll_candidates = Mock(return_value=[
            (frame, None, "page"),
            (frame, Mock(), "nested container m1_2"),
        ])
        browser._scroll_candidate = Mock(return_value={
            "before": 100,
            "after": 100,
            "max": 100,
            "requested": 500,
        })

        result = browser.scroll(None, 0.5, True)

        self.assertFalse(result.moved)
        self.assertTrue(result.boundary)
        self.assertIn("checked page, nested container m1_2", result.message)

    def test_action_executor_searches_for_an_unseen_target(self) -> None:
        browser = Mock()
        browser.scroll.return_value = ScrollOutcome(
            moved=True,
            target_found=True,
            boundary=False,
            message="Target found in the page DOM and scrolled into view.",
        )
        tracker = Mock()
        tracker.find.return_value = None

        result = ActionExecutor(browser, tracker).execute(
            Action("scroll_forward", target="Continue")
        )

        browser.scroll.assert_called_once_with(None, 1.0, True, target="Continue")
        self.assertTrue(result.progressed)


class ScrollObservationTests(unittest.TestCase):
    def test_scroll_position_change_uses_a_compact_diff_when_dom_is_unchanged(self) -> None:
        tracker = ScreenTracker()
        raw = {
            "nodes": [{
                "ref": "m1_1",
                "tag": "button",
                "role": "button",
                "text": "Next",
                "x": 0,
                "y": 0,
                "w": 80,
                "h": 30,
                "clickable": True,
                "parent": -1,
            }],
        }
        tracker.update(raw, origin="https://example.com", header="Scroll: 0/1000px")

        state = tracker.update(raw, origin="https://example.com", header="Scroll: 700/1000px")

        self.assertTrue(state.changed)
        self.assertEqual(state.mode, "diff")
        self.assertIn("Scroll: 700/1000px", state.prompt_text)
        self.assertNotIn("Current UI Tree", state.prompt_text)


class BrowserScrollIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from playwright.sync_api import sync_playwright

        probe = sync_playwright().start()
        try:
            if not Path(probe.chromium.executable_path).is_file():
                raise unittest.SkipTest("Playwright Chromium is not installed")
        finally:
            probe.stop()

        cls.browser = Browser(SimpleNamespace(
            headless=True,
            browser_profile_dir="",
            viewport_width=800,
            viewport_height=600,
            allow_downloads=False,
            action_timeout=5,
            page_timeout=5,
            allowed_domains="",
            blocked_domains="",
        ))
        cls.browser.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()

    def test_targeted_nested_and_document_scrolls_use_real_chromium_positions(self) -> None:
        self.browser._page.set_content(
            "<style>body{margin:0}#feed{height:150px;width:300px;overflow-y:auto}</style>"
            "<div id='feed' role='region' aria-label='Activity feed'>"
            + "".join(f"<div style='height:40px'>Row {index}</div>" for index in range(20))
            + "<button>Read more</button></div>"
        )
        self.browser.snapshot()

        targeted = self.browser.scroll(None, 0.5, True, target="Read more")

        self.assertTrue(targeted.moved)
        self.assertTrue(targeted.target_found)
        self.assertGreater(
            self.browser._page.locator("#feed").evaluate("(el) => el.scrollTop"),
            0,
        )

        self.browser._page.locator("#feed").evaluate("(el) => el.scrollTop = 0")
        snapshot = self.browser.snapshot()
        feed = next(node for node in snapshot["nodes"] if node["dom_id"] == "feed")
        nested = self.browser.scroll(feed["ref"], 0.5, True)

        self.assertTrue(nested.moved)
        self.assertIn("container", nested.message)

        self.browser._page.set_content("<div style='height:3000px'>Long document</div>")
        self.browser.snapshot()
        page = self.browser.scroll(None, 0.5, True)

        self.assertTrue(page.moved)
        self.assertGreater(self.browser._page.evaluate("window.scrollY"), 0)


if __name__ == "__main__":
    unittest.main()
