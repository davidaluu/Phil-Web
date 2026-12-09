# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from .safety import NavigationPolicy, host_of, origin_of, strip_query


class BrowserError(Exception):
    def __init__(self, message: str, fatal: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal


@dataclass
class PageInfo:
    url: str
    title: str
    tab_index: int
    tab_count: int
    scroll_percent: int
    tab_titles: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    scroll_y: int = 0
    scroll_max: int = 0
    scroll_details: str = ""

    @property
    def origin(self) -> str:
        return origin_of(self.url) if self.url else ""

    @property
    def location(self) -> str:
        if not self.url or self.url in {"about:blank", ""}:
            return "about:blank"
        return strip_query(self.url)

    def header(self) -> str:
        lines = [
            f"Page title: {self.title}",
            f"URL: {self.location}",
            (
                f"Tab {self.tab_index} of {self.tab_count} | Scroll: "
                f"{self.scroll_percent}% ({self.scroll_y}/{self.scroll_max}px)"
            ),
        ]
        if self.scroll_details:
            lines.append(f"Other scroll positions: {self.scroll_details}")
        if self.tab_count > 1:
            names = []
            for index, title in enumerate(self.tab_titles, 1):
                marker = "*" if index == self.tab_index else ""
                names.append(f"{index}) {title}{marker}")
            lines.append("  Tabs: " + " | ".join(names))
        if self.notes:
            lines.append("Notes:")
            lines.extend(f"- {note}" for note in self.notes)
        return "\n".join(lines)

    def log_line(self) -> str:
        return f"{self.title} | {self.location} | tab {self.tab_index}/{self.tab_count} | scroll {self.scroll_percent}%"


@dataclass(frozen=True)
class ScrollOutcome:
    moved: bool
    target_found: bool
    boundary: bool
    message: str


_SCROLL_STATE_SCRIPT = """() => {
  const root = document.scrollingElement || document.documentElement;
  const nested = Array.from(document.querySelectorAll('[data-phil-ref]')).filter(el => {
    const style = getComputedStyle(el);
    return el !== root && /(auto|scroll|overlay)/.test(style.overflowY) &&
      el.scrollHeight > el.clientHeight + 4;
  }).slice(0, 32).map(el => ({
    top: Math.round(el.scrollTop),
    max: Math.max(0, el.scrollHeight - el.clientHeight),
    visible: (() => {
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0 &&
        rect.right > 0 && rect.bottom > 0 &&
        rect.left < innerWidth && rect.top < innerHeight;
    })()
  }));
  return {
    root: {
      top: Math.round(root.scrollTop || window.scrollY),
      max: Math.max(0, root.scrollHeight - root.clientHeight),
      height: root.clientHeight || innerHeight
    },
    nested
  };
}"""

_SCROLL_CANDIDATES_SCRIPT = """elements => elements.map(el => {
  const style = getComputedStyle(el);
  const rect = el.getBoundingClientRect();
  const max = Math.max(0, el.scrollHeight - el.clientHeight);
  return {
    ref: el.getAttribute("data-phil-ref"),
    max,
    area: Math.max(0, rect.width) * Math.max(0, rect.height),
    visible: /(auto|scroll|overlay)/.test(style.overflowY) && max > 4 &&
      rect.width > 0 && rect.height > 0 &&
      rect.right > 0 && rect.bottom > 0 &&
      rect.left < innerWidth && rect.top < innerHeight
  };
}).filter(item => item.visible).sort((a, b) => b.area - a.area)"""

_SCROLL_ELEMENT_SCRIPT = """(el, args) => {
  const before = Math.round(el.scrollTop);
  const max = Math.max(0, el.scrollHeight - el.clientHeight);
  const height = el.clientHeight;
  const requested = Math.max(1, Math.round(height * args.fraction));
  const available = args.direction > 0 ? max - before : before;
  if (available <= 1) return {before, after: before, max, requested};
  const after = Math.max(0, Math.min(max, before + args.direction * requested));
  el.scrollTo({top: after, behavior: "instant"});
  return {before, after: Math.round(el.scrollTop), max, requested};
}"""

_SCROLL_PAGE_SCRIPT = """(args) => {
  const el = document.scrollingElement || document.documentElement;
  const before = Math.round(el.scrollTop || window.scrollY);
  const max = Math.max(0, el.scrollHeight - el.clientHeight);
  const height = el.clientHeight || innerHeight;
  const requested = Math.max(1, Math.round(height * args.fraction));
  const available = args.direction > 0 ? max - before : before;
  if (available <= 1) return {before, after: before, max, requested};
  const after = Math.max(0, Math.min(max, before + args.direction * requested));
  el.scrollTo({top: after, behavior: "instant"});
  return {before, after: Math.round(el.scrollTop || window.scrollY), max, requested};
}"""


class Browser:
    def __init__(self, settings, logger=None) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserError("Playwright is not installed. Run: uv sync", fatal=True) from exc
        self.settings = settings
        self.logger = logger
        self.policy = NavigationPolicy(settings.allowed_domains, settings.blocked_domains)
        self._sync_playwright = sync_playwright
        self._playwright = None
        self._browser = None
        self._context = None
        self._pages = []
        self._page = None
        self.notes: list[str] = []
        self.sequence = 0
        self.ref_prefixes: dict[str, object] = {}
        self.snapshot_script = (Path(__file__).with_name("snapshot.js")).read_text(encoding="utf-8")

    @property
    def headless(self) -> bool:
        return self.settings.headless

    def __enter__(self) -> "Browser":
        self.start()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def _friendly_error(self, exc: Exception) -> BrowserError:
        text = str(exc)
        low = text.lower()
        if "executable doesn't exist" in low or "browser type chromium" in low:
            return BrowserError("Chromium is not installed. Run: uv run playwright install chromium", fatal=False)
        if "profile" in low and ("use" in low or "lock" in low):
            return BrowserError("The browser profile folder is already in use by another browser.")
        if "display" in low or "missing x server" in low:
            return BrowserError("No display available for a visible window. Set HEADLESS=true.")
        if "target closed" in low or "browser has been closed" in low or "page closed" in low:
            return BrowserError("The browser window was closed.", fatal=True)
        if "crash" in low:
            return BrowserError("The page crashed.", fatal=True)
        if "dns" in low or "name_not_resolved" in low:
            return BrowserError("DNS failure: the site name could not be resolved.")
        if "connection refused" in low:
            return BrowserError("Connection refused by the server.")
        if "timed out" in low or "timeout" in low:
            return BrowserError("The page timed out.")
        if "internet" in low or "network" in low:
            return BrowserError("No internet connection or the network could not reach the site.")
        if "ssl" in low or "certificate" in low:
            return BrowserError("SSL certificate problem.")
        if "too many redirects" in low:
            return BrowserError("Too many redirects.")
        return BrowserError(text or "A browser operation failed.")

    @contextmanager
    def _convert(self):
        try:
            yield
        except BrowserError:
            raise
        except Exception as exc:
            raise self._friendly_error(exc) from exc

    def start(self) -> None:
        if self._context is not None:
            try:
                open_pages = list(self._context.pages)
            except Exception:
                open_pages = []
            if open_pages:
                try:
                    self._pages = open_pages
                    if self._page not in open_pages:
                        self._page = open_pages[-1]
                    self._page.bring_to_front()
                    return
                except Exception:
                    pass
            if self.logger:
                self.logger.warning("The browser window was closed; restarting Chromium.")
            self.close()

        try:
            self._playwright = self._sync_playwright().start()
            args = []
            if self.settings.headless:
                args.append("--headless=new")
            profile = self.settings.browser_profile_dir
            if profile:
                Path(profile).mkdir(parents=True, exist_ok=True)
                self._context = self._playwright.chromium.launch_persistent_context(
                    profile,
                    headless=self.settings.headless,
                    viewport={"width": self.settings.viewport_width, "height": self.settings.viewport_height},
                    accept_downloads=self.settings.allow_downloads,
                )
                self._browser = None
                self._pages = list(self._context.pages)
                self._page = self._pages[0] if self._pages else self._context.new_page()
            else:
                self._browser = self._playwright.chromium.launch(
                    headless=self.settings.headless,
                    args=args,
                )
                self._context = self._browser.new_context(
                    viewport={"width": self.settings.viewport_width, "height": self.settings.viewport_height},
                    accept_downloads=self.settings.allow_downloads,
                )
                self._page = self._context.new_page()
                self._pages = [self._page]
            self._context.set_default_timeout(self.settings.action_timeout * 1000)
            self._context.set_default_navigation_timeout(self.settings.page_timeout * 1000)
            self._install_dialog_handler()
            self._install_download_handler()
            if self.settings.allowed_domains or self.settings.blocked_domains:
                self._context.route("**/*", self._domain_route)
            self._page.bring_to_front()
        except Exception as exc:
            if isinstance(exc, BrowserError):
                raise
            raise self._friendly_error(exc) from exc

    def _install_dialog_handler(self) -> None:
        for page in self._pages:
            page.on("dialog", lambda dialog: self._handle_dialog(dialog))

    def _handle_dialog(self, dialog) -> None:
        kind = dialog.type
        message = dialog.message
        if kind in {"alert", "beforeunload"}:
            dialog.accept()
            if kind == "alert":
                self.notes.append(f'A JavaScript alert dialog appeared and was accepted: "{message}"')
        else:
            dialog.dismiss()
            self.notes.append(f'A JavaScript {kind} dialog appeared and was dismissed: "{message}"')

    def _install_download_handler(self) -> None:
        def on_download(download):
            if not self.settings.allow_downloads:
                download.cancel()
                self.notes.append(f'Download blocked: "{download.suggested_filename}"')
            else:
                target = Path(self.settings.downloads_dir) / Path(download.suggested_filename).name
                target.parent.mkdir(parents=True, exist_ok=True)
                download.save_as(str(target))
                self.notes.append(f'Download saved: "{target.name}"')
        self._context.on("download", on_download)

    def _domain_route(self, route, request) -> None:
        url = request.url
        if request.resource_type == "document" and url.startswith(("http://", "https://")):
            try:
                self.policy.check(url)
                route.continue_()
            except ValueError as exc:
                self.notes.append(f"Blocked navigation: {host_of(url)}")
                route.abort("blockedbyclient")
        else:
            route.continue_()

    def close(self) -> None:
        try:
            if self._context:
                self._context.close()
        except Exception:
            pass
        try:
            if self._browser:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._playwright:
                self._playwright.stop()
        except Exception:
            pass
        self._context = None
        self._browser = None
        self._playwright = None

    def _take_notes(self) -> list[str]:
        result = list(self.notes)
        self.notes = []
        return result

    def page_info(self) -> PageInfo:
        with self._convert():
            titles = [page.title() for page in self._pages]
            index = self._pages.index(self._page) + 1
            scroll_states = self._capture_scroll_state()
            scroll_state = scroll_states[0]
            root = scroll_state["root"]
            scroll_y = int(root["top"])
            scroll_max = int(root["max"])
            scroll = round(scroll_y / scroll_max * 100) if scroll_max else 0
            details = []
            for frame_index, state in enumerate(scroll_states):
                if frame_index and state["root"]["max"] > 4:
                    details.append(
                        f"frame {frame_index} page={state['root']['top']}/{state['root']['max']}px"
                    )
                for container_index, item in enumerate(state["nested"], 1):
                    if item["visible"]:
                        label = f"frame {frame_index} " if frame_index else ""
                        details.append(
                            f"{label}container {container_index}={item['top']}/{item['max']}px"
                        )
                    if len(details) >= 8:
                        break
                if len(details) >= 8:
                    break
            return PageInfo(self._page.url, self._page.title(), index, len(self._pages),
                            scroll, titles, self._take_notes(), scroll_y, scroll_max,
                            "; ".join(details))

    def snapshot(self) -> dict:
        self.sequence += 1
        prefix = f"m{self.sequence}_"
        self.ref_prefixes = {prefix: self._page.main_frame}
        for attempt in range(3):
            try:
                result = self._page.evaluate(self.snapshot_script,
                                             {"prefix": prefix, "maxNodes": 2000, "maxText": 500})
                main_nodes = result.get("nodes", [])
                offset = len(main_nodes)
                frames = list(self._page.frames)[1:6]
                for frame_number, frame in enumerate(frames, 1):
                    try:
                        iframe = None
                        for candidate in self._page.query_selector_all("iframe"):
                            try:
                                if candidate.content_frame == frame:
                                    iframe = candidate
                                    break
                            except Exception:
                                continue
                        if iframe:
                            box = iframe.bounding_box()
                        else:
                            box = None
                        child_prefix = f"f{frame_number}_{self.sequence}_"
                        child = frame.evaluate(self.snapshot_script,
                                               {"prefix": child_prefix, "maxNodes": 2000 - len(main_nodes),
                                                "maxText": 500})
                        self.ref_prefixes[child_prefix] = frame
                        for item in child.get("nodes", []):
                            item["id"] = offset + int(item["id"])
                            item["parent"] = -1 if item["parent"] == -1 else offset + int(item["parent"])
                            if box:
                                item["x"] += round(box["x"])
                                item["y"] += round(box["y"])
                            main_nodes.append(item)
                            offset += 1
                            if len(main_nodes) >= 2000:
                                break
                    except Exception:
                        continue
                return {"nodes": main_nodes[:2000], "truncated": len(main_nodes) >= 2000 or result.get("truncated", False)}
            except Exception as exc:
                if "execution context was destroyed" in str(exc).lower() and attempt < 2:
                    time.sleep(0.5)
                    continue
                raise BrowserError(f"Could not read the page: {exc}")

    def goto(self, url: str) -> str:
        try:
            url = self.policy.check(url)
            with self._convert():
                response = self._page.goto(url, wait_until="domcontentloaded",
                                           timeout=self.settings.page_timeout * 1000)
            if not self._page.url.startswith(("http://", "https://")):
                self._page.go_back()
                raise BrowserError("The page could not be opened.")
            return f"Opened {host_of(url)}."
        except ValueError as exc:
            raise BrowserError(str(exc)) from exc

    def back(self) -> str:
        with self._convert():
            self._page.go_back(wait_until="domcontentloaded", timeout=self.settings.page_timeout * 1000)
        return "Navigated back."

    def forward(self) -> str:
        with self._convert():
            self._page.go_forward(wait_until="domcontentloaded", timeout=self.settings.page_timeout * 1000)
        return "Navigated forward."

    def reload(self) -> str:
        with self._convert():
            self._page.reload(wait_until="domcontentloaded", timeout=self.settings.page_timeout * 1000)
        return "Reloaded the page."

    def _locate_frame_and_locator(self, ref: str):
        if not re_match(ref):
            raise BrowserError("That element is from an older view of the page. Look at the page again.")
        prefix = ref.rsplit("_", 1)[0] + "_"
        frame = self.ref_prefixes.get(prefix)
        if frame is None:
            raise BrowserError("That element is from an older view of the page. Look at the page again.")
        return frame, frame.locator(f'[data-phil-ref="{ref}"]')

    def click(self, ref: str) -> str:
        frame, locator = self._locate_frame_and_locator(ref)
        with self._convert():
            try:
                locator.click(timeout=self.settings.action_timeout * 1000)
                method = "element click"
            except Exception:
                box = locator.bounding_box()
                if not box:
                    raise BrowserError("Element not found.")
                self._page.mouse.click(box["x"] + box["width"] / 2,
                                       box["y"] + box["height"] / 2)
                method = "coordinate click"
        self._switch_to_popup_if_needed()
        self._check_post_navigation()
        return f"Clicked '{ref}' ({method})."

    def double_click(self, ref: str) -> str:
        frame, locator = self._locate_frame_and_locator(ref)
        with self._convert():
            try:
                locator.dblclick(timeout=self.settings.action_timeout * 1000)
                method = "element click"
            except Exception:
                box = locator.bounding_box()
                if not box:
                    raise BrowserError("Element not found.")
                self._page.mouse.dblclick(box["x"] + box["width"] / 2,
                                          box["y"] + box["height"] / 2)
                method = "coordinate click"
        self._switch_to_popup_if_needed()
        self._check_post_navigation()
        return f"Double-clicked '{ref}' ({method})."

    def hover(self, ref: str) -> str:
        _, locator = self._locate_frame_and_locator(ref)
        with self._convert():
            locator.hover(timeout=self.settings.action_timeout * 1000)
        return f"Hovered '{ref}'."

    def type_text(self, ref: str, text: str) -> str:
        _, locator = self._locate_frame_and_locator(ref)
        with self._convert():
            try:
                locator.fill(text, timeout=self.settings.action_timeout * 1000)
            except Exception:
                locator.click(timeout=self.settings.action_timeout * 1000)
                modifier = "Meta+A" if __import__("platform").system() == "Darwin" else "Control+A"
                self._page.keyboard.press(modifier)
                self._page.keyboard.type(text)
                return "click + select all + type"
            locator.blur()
            return "fill"

    def press_key(self, key: str) -> str:
        with self._convert():
            self._page.keyboard.press(key)
        return f"Pressed {key}."

    def select_option(self, ref: str, value: str) -> str:
        _, locator = self._locate_frame_and_locator(ref)
        with self._convert():
            try:
                locator.select_option(label=value, timeout=self.settings.action_timeout * 1000)
            except Exception:
                locator.select_option(value=value, timeout=self.settings.action_timeout * 1000)
        return f"Selected '{value}'."

    def _capture_scroll_state(self) -> list[dict]:
        return [
            frame.evaluate(_SCROLL_STATE_SCRIPT)
            for frame in self._page.frames[:6]
        ]

    @staticmethod
    def _scroll_state_moved(before: list[dict], after: list[dict]) -> bool:
        for before_frame, after_frame in zip(before, after):
            if before_frame["root"]["top"] != after_frame["root"]["top"]:
                return True
            before_nested = before_frame["nested"]
            after_nested = after_frame["nested"]
            if any(
                before_nested[index]["top"] != after_nested[index]["top"]
                for index in range(min(len(before_nested), len(after_nested)))
            ):
                return True
        return False

    def _find_target_locator(self, target: str, occurrence: int | None = None):
        roles = ("button", "link", "textbox", "searchbox", "checkbox", "radio", "tab", "option")
        for frame in self._page.frames:
            locators = [frame.get_by_label(target, exact=True)]
            locators.extend(frame.get_by_role(role, name=target, exact=True) for role in roles)
            locators.extend((
                frame.get_by_text(target, exact=True),
                frame.get_by_text(target, exact=False),
            ))
            for locator in locators:
                visible = [
                    locator.nth(index)
                    for index in range(locator.count())
                    if locator.nth(index).is_visible()
                ]
                if occurrence is None and len(visible) == 1:
                    return frame, visible[0]
                if occurrence is not None and len(visible) >= occurrence:
                    visible.sort(
                        key=lambda item: (item.bounding_box() or {}).get("y", float("inf"))
                    )
                    return frame, visible[occurrence - 1]
        return None

    def resolve_click_target(self, target: str):
        with self._convert():
            found = self._find_target_locator(target)
            if found is None:
                base, separator, suffix = target.rpartition("#")
                if separator and base and suffix.isdigit() and int(suffix) > 0:
                    found = self._find_target_locator(base, int(suffix))
            if found is None:
                return None

            frame, locator = found
            details = locator.evaluate("""element => {
                const link = element.closest("a[href]");
                return {
                    text: element.innerText || element.value || "",
                    name: element.getAttribute("aria-label") || "",
                    dom_id: element.id || "",
                    name_attr: element.getAttribute("name") || "",
                    href: link ? link.href : ""
                };
            }""")
            details["name"] = details["name"] or target
            details["disabled"] = locator.is_disabled()
        return SimpleNamespace(frame=frame, locator=locator, **details)

    def click_resolved_target(self, target) -> str:
        if target.disabled:
            raise BrowserError(f"'{target.text or target.name}' is disabled.")
        with self._convert():
            target.locator.scroll_into_view_if_needed(
                timeout=self.settings.action_timeout * 1000
            )
            target.locator.click(timeout=self.settings.action_timeout * 1000)
        self._switch_to_popup_if_needed()
        self._check_post_navigation()
        return f"Clicked '{target.text or target.name}'."

    def _scroll_candidates(self, requested_ref: str | None) -> list[tuple[object, object | None, str]]:
        frames = list(self._page.frames)
        main_frame = self._page.main_frame
        candidates: list[tuple[object, object | None, str]] = []
        seen_refs: set[tuple[int, str]] = set()

        if requested_ref:
            frame, locator = self._locate_frame_and_locator(requested_ref)
            candidates.append((frame, locator, f"requested container {requested_ref}"))
            seen_refs.add((frames.index(frame), requested_ref))

        for frame in frames:
            if frame == main_frame:
                candidates.append((frame, None, "page"))
            else:
                candidates.append((frame, None, "frame page"))
            visible_scrollables = frame.locator("[data-phil-ref]").evaluate_all(
                _SCROLL_CANDIDATES_SCRIPT
            )
            frame_index = frames.index(frame)
            for item in visible_scrollables:
                ref = item.get("ref")
                if not ref or (frame_index, ref) in seen_refs:
                    continue
                locator = frame.locator(f'[data-phil-ref="{ref}"]')
                candidates.append((frame, locator, f"nested container {ref}"))
                seen_refs.add((frame_index, ref))
        return candidates

    def _scroll_candidate(self, frame, locator, direction: int, fraction: float) -> dict:
        args = {"direction": direction, "fraction": fraction}
        if locator is None:
            return frame.evaluate(_SCROLL_PAGE_SCRIPT, args)
        return locator.evaluate(_SCROLL_ELEMENT_SCRIPT, args)

    def scroll(
        self,
        ref: str | None,
        fraction: float,
        forward: bool,
        target: str | None = None,
    ) -> ScrollOutcome:
        fraction = 0.65 + 0.25 * max(0.1, min(1.0, fraction))
        direction = 1 if forward else -1
        with self._convert():
            before_state = self._capture_scroll_state()
            if target:
                found = self._find_target_locator(target)
                if found:
                    _, locator = found
                    locator.evaluate(
                        "(el) => el.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'})"
                    )
                    moved = self._scroll_state_moved(before_state, self._capture_scroll_state())
                    status = "scrolled into view" if moved else "already in view"
                    return ScrollOutcome(
                        moved,
                        True,
                        False,
                        f"Target '{target}' found in the page DOM and {status}.",
                    )

            target_note = f"Target '{target}' was not found; " if target else ""
            candidates = self._scroll_candidates(ref)
            attempted: list[str] = []
            for frame, locator, label in candidates:
                result = self._scroll_candidate(frame, locator, direction, fraction)
                attempted.append(label)
                if result["after"] != result["before"]:
                    fallback_note = (
                        f"Requested container was at its boundary; scrolled {label}. "
                        if ref and label != f"requested container {ref}"
                        else ""
                    )
                    return ScrollOutcome(
                        True,
                        False,
                        False,
                        f"{target_note}{fallback_note}Scrolled {label} from "
                        f"{result['before']} to {result['after']}/{result['max']} px.",
                    )

            locations = ", ".join(attempted) if attempted else "no scrollable containers"
            return ScrollOutcome(
                False,
                False,
                True,
                f"{target_note}No scroll movement; checked {locations} and reached a scroll boundary.",
            )

    def read_text(self, ref: str | None, limit: int) -> str:
        with self._convert():
            if ref:
                _, locator = self._locate_frame_and_locator(ref)
                tag_name = locator.evaluate("(element) => element.tagName")
                raw = (
                    locator.input_value()
                    if tag_name in {"INPUT", "TEXTAREA", "SELECT"}
                    else locator.inner_text()
                )
            else:
                raw = self._page.locator("body").inner_text()
        import re
        text = re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", raw)).strip()
        if len(text) > limit:
            return text[:limit] + f"... (truncated, {len(text) - limit} more characters)"
        return text

    def new_tab(self, url: str | None = None) -> str:
        with self._convert():
            page = self._context.new_page()
            self._pages.append(page)
            page.on("dialog", lambda dialog: self._handle_dialog(dialog))
            self._page = page
            if url:
                self.goto(url)
        self.notes.append(f"A new tab opened (now on tab {len(self._pages)} of {len(self._pages)}).")
        return f"Opened tab {len(self._pages)}."

    def switch_tab(self, index: int) -> str:
        if index < 1 or index > len(self._pages):
            raise BrowserError(f"Tab index {index} is out of range.")
        self._page = self._pages[index - 1]
        self._page.bring_to_front()
        return f"Switched to tab {index}."

    def close_tab(self) -> str:
        if len(self._pages) <= 1:
            raise BrowserError("Cannot close the last tab.")
        index = self._pages.index(self._page)
        self._page.close()
        self._pages.pop(index)
        self._page = self._pages[min(index, len(self._pages) - 1)]
        self._page.bring_to_front()
        return f"Closed tab {index + 1}; now on tab {self._pages.index(self._page) + 1}."

    def _switch_to_popup_if_needed(self) -> None:
        current = set(self._pages)
        all_pages = list(self._context.pages)
        for page in all_pages:
            if page not in current:
                self._pages.append(page)
                page.on("dialog", lambda dialog: self._handle_dialog(dialog))
                self._page = page
                page.bring_to_front()
                self.notes.append(f"A new tab opened (now on tab {len(self._pages)} of {len(self._pages)}).")

    def _check_post_navigation(self) -> None:
        if not self._page.url.startswith(("http://", "https://")):
            try:
                self.back()
            except Exception:
                pass
            raise BrowserError("The page could not be opened.")

    def wait_for_settle(self) -> None:
        try:
            self._page.wait_for_load_state("domcontentloaded", timeout=self.settings.page_timeout * 1000)
        except Exception:
            if self.logger:
                self.logger.warning("Page did not finish loading within PAGE_TIMEOUT; continuing.")
        try:
            self._page.wait_for_load_state("networkidle", timeout=2000)
        except Exception:
            pass
        time.sleep(self.settings.stabilize_delay)


def re_match(ref: str) -> bool:
    import re
    return bool(re.match(r"^[A-Za-z0-9_]+$", ref))
