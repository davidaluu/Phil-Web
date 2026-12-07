# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from phil_web.browser import Browser


class BrowserLifecycleTests(unittest.TestCase):
    def test_start_brings_an_open_browser_to_the_front_without_relaunching(self) -> None:
        page = Mock()
        context = Mock()
        context.pages = [page]
        browser = Browser.__new__(Browser)
        browser._context = context
        browser._page = page
        browser._sync_playwright = Mock()

        browser.start()

        page.bring_to_front.assert_called_once_with()
        browser._sync_playwright.assert_not_called()

    def test_start_relaunches_chromium_after_its_window_was_closed(self) -> None:
        old_context = Mock()
        old_context.pages = []
        old_browser = Mock()
        old_playwright = Mock()
        page = Mock()
        new_context = Mock()
        new_context.pages = []
        new_context.new_page.return_value = page
        launched_browser = Mock()
        launched_browser.new_context.return_value = new_context
        new_playwright = Mock()
        new_playwright.chromium.launch.return_value = launched_browser
        playwright_manager = Mock()
        playwright_manager.start.return_value = new_playwright

        browser = Browser.__new__(Browser)
        browser.settings = SimpleNamespace(
            headless=False,
            browser_profile_dir="",
            viewport_width=1280,
            viewport_height=800,
            allow_downloads=False,
            action_timeout=10,
            page_timeout=30,
            allowed_domains="",
            blocked_domains="",
        )
        browser.logger = None
        browser._sync_playwright = Mock(return_value=playwright_manager)
        browser._playwright = old_playwright
        browser._browser = old_browser
        browser._context = old_context
        browser._pages = []
        browser._page = Mock()
        browser.notes = []
        browser.policy = Mock()

        browser.start()

        old_context.close.assert_called_once_with()
        old_browser.close.assert_called_once_with()
        old_playwright.stop.assert_called_once_with()
        new_playwright.chromium.launch.assert_called_once()
        self.assertIs(browser._context, new_context)
        self.assertIs(browser._page, page)
        page.bring_to_front.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
