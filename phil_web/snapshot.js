// SPDX-License-Identifier: MIT
// Phil Web - the browser edition of Phil
// Copyright (c) 2026 David Aluu
// Licensed under the MIT License. See the LICENSE file in the project root.

(args) => {
  const { prefix, maxNodes, maxText } = args;
  const nodes = [];
  let counter = 0;
  let truncated = false;

  const cut = (value, limit) => {
    const text = String(value == null ? "" : value).replace(/\s+/g, " ").trim();
    return text.length > limit ? text.slice(0, limit) : text;
  };
  const oldRefs = document.querySelectorAll("[data-phil-ref]");
  for (const element of oldRefs) element.removeAttribute("data-phil-ref");
  const shadowRoots = [];
  const skippedTags = new Set(["SCRIPT","STYLE","NOSCRIPT","TEMPLATE","HEAD","META","LINK","TITLE","IFRAME","FRAME","OBJECT","EMBED","CANVAS","OPTION","OPTOGROUP","DATALIST","SVG"]);
  const ariaRoles = new Set(["button","link","checkbox","radio","menuitem","menuitemcheckbox","menuitemradio","tab","option","switch","combobox","textbox","searchbox","slider","spinbutton","treeitem"]);
  const roleFor = (element) => {
    const explicit = element.getAttribute("role");
    if (explicit) return explicit;
    const tag = element.tagName.toLowerCase();
    const type = (element.getAttribute("type") || "").toLowerCase();
    if (tag === "a") return "link";
    if (tag === "button") return "button";
    if (tag === "select") return "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "input") {
      if (type === "checkbox") return "checkbox";
      if (type === "radio") return "radio";
      if (type === "range") return "slider";
      if (type === "search") return "searchbox";
      if (type === "number") return "spinbutton";
      if (["button","submit","reset","image"].includes(type)) return "button";
      return "textbox";
    }
    if (/^h[1-6]$/.test(tag)) return "heading";
    if (tag === "img") return "image";
    if (tag === "summary") return "button";
    if (tag === "nav") return "navigation";
    if (tag === "main") return "main";
    if (tag === "dialog") return "dialog";
    if (tag === "table") return "table";
    if (tag === "tr") return "row";
    if (tag === "td") return "cell";
    if (tag === "th") return "columnheader";
    if (tag === "ul" || tag === "ol") return "list";
    if (tag === "li") return "listitem";
    if (tag === "label") return "label";
    if (tag === "p") return "text";
    if (tag === "form") return "form";
    if (tag === "progress") return "progressbar";
    return tag;
  };
  const accessibleName = (element) => {
    let value = element.getAttribute("aria-label");
    if (value) return cut(value, maxText);
    const labelledBy = element.getAttribute("aria-labelledby");
    if (labelledBy) {
      const pieces = [];
      for (const id of labelledBy.split(/\s+/)) {
        const found = document.getElementById(id);
        if (found) pieces.push(found.innerText || found.textContent || "");
      }
      if (pieces.length) return cut(pieces.join(" "), maxText);
    }
    if (element.labels && element.labels.length) {
      return cut(Array.from(element.labels).map(label => label.innerText || label.textContent || "").join(" "), maxText);
    }
    const tag = element.tagName.toLowerCase();
    if (tag === "img") return cut(element.getAttribute("alt") || "", maxText);
    return cut(element.getAttribute("placeholder") || element.getAttribute("title") || "", maxText);
  };
  const directText = (element) => {
    let text = "";
    for (const child of element.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) text += " " + child.textContent;
    }
    return cut(text, maxText);
  };
  const hasInteractiveDescendant = (element) => {
    return element.querySelector("a,button,select,textarea,input,summary,[onclick],[contenteditable='true'],[tabindex],[role]");
  };
  const isInteractive = (element) => {
    const tag = element.tagName.toLowerCase();
    if (element.matches("a[href],button,select,textarea,summary,input")) return true;
    const role = (element.getAttribute("role") || "").toLowerCase();
    if (ariaRoles.has(role)) return true;
    if (element.hasAttribute("onclick")) return true;
    if (element.isContentEditable) return true;
    const tabIndex = element.tabIndex;
    if (tabIndex >= 0) return true;
    let style = getComputedStyle(element);
    if (style.cursor === "pointer") {
      let parent = element.parentElement;
      if (!parent || getComputedStyle(parent).cursor !== "pointer") return true;
    }
    return false;
  };
  const isScrollable = (element) => {
    const tag = element.tagName.toLowerCase();
    if (["body","html","textarea","select","input"].includes(tag)) return false;
    const style = getComputedStyle(element);
    return (style.overflowY === "auto" || style.overflowY === "scroll" ||
            style.overflowX === "auto" || style.overflowX === "scroll") &&
           (element.scrollHeight - element.clientHeight > 4 || element.scrollWidth - element.clientWidth > 4);
  };
  const isVisible = (element) => {
    if (!element || !element.isConnected) return false;
    const style = getComputedStyle(element);
    if (style.display === "none" || style.visibility === "hidden" ||
        element.hidden || element.getAttribute("aria-hidden") === "true" ||
        Number(style.opacity) === 0) return false;
    const rect = element.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    if (rect.right <= 0 || rect.bottom <= 0 || rect.left >= innerWidth || rect.top >= innerHeight) return false;
    const x = Math.max(0, Math.min(innerWidth - 1, rect.left + rect.width / 2));
    const y = Math.max(0, Math.min(innerHeight - 1, rect.top + rect.height / 2));
    let hit = document.elementFromPoint(x, y);
    let shadowHost = element.getRootNode();
    while (hit && hit.shadowRoot) hit = hit.shadowRoot.elementFromPoint(x, y);
    return !!hit && (hit === element || element.contains(hit) || hit.contains(element));
  };
  const reportedRole = (tag) => /^(h[1-6]|img|dialog|nav|main|alert|status|region)$/.test(tag);

  const walk = (root, parentId) => {
    if (nodes.length >= maxNodes) {
      truncated = true;
      return;
    }
    const children = root.children ? Array.from(root.children) : [];
    for (const element of children) {
      if (nodes.length >= maxNodes) {
        truncated = true;
        return;
      }
      if (!(element instanceof Element)) continue;
      const tag = element.tagName.toLowerCase();
      if (skippedTags.has(element.tagName) || element.tagName === "INPUT" &&
          (element.type || "").toLowerCase() === "hidden") continue;
      const style = getComputedStyle(element);
      if (style.display === "none" || style.visibility === "hidden" ||
          element.hidden || element.getAttribute("aria-hidden") === "true" ||
          Number(style.opacity) === 0) continue;
      const shadow = element.shadowRoot;
      if (shadow) walk(shadow, parentId);

      const tagName = element.tagName.toLowerCase();
      const interactive = isInteractive(element);
      const scrollable = isScrollable(element);
      const heading = /^h[1-6]$/.test(tagName);
      const explicitRole = element.getAttribute("role");
      const specialRole = ["dialog","alert","status","region","navigation","main","img"].includes(explicitRole) ||
                          ["dialog","nav","main","img"].includes(tagName);
      let text = "";
      const type = (element.getAttribute("type") || "").toLowerCase();
      if (tagName === "input") {
        if (["checkbox","radio","file"].includes(type)) text = "";
        else if (["button","submit","reset","image"].includes(type)) text = element.value || "";
        else text = element.value || "";
      } else if (tagName === "textarea") {
        text = element.value || "";
      } else if (tagName === "select") {
        const selected = Array.from(element.options).filter(option => option.selected).map(option => option.text).join(", ");
        text = selected;
      } else if (interactive || heading) {
        text = element.innerText || element.textContent || "";
        text = cut(text, maxText);
      } else {
        const ownText = directText(element);
        if (ownText && !hasInteractiveDescendant(element)) text = cut(element.innerText || ownText, maxText);
        else if (ownText) text = ownText;
      }
      const meaningfulText = text.trim().length > 0;
      const name = accessibleName(element);
      const reported = interactive || heading || meaningfulText || scrollable ||
                       (specialRole && name);

      if (reported && isVisible(element)) {
        const rect = element.getBoundingClientRect();
        const role = roleFor(element);
        const sensitive = type === "password" ||
          (element.getAttribute("autocomplete") || "").toLowerCase().split(/\s+/).some(v =>
            v.includes("cc-") || ["one-time-code","current-password","new-password"].includes(v));
        if (sensitive) text = element.value ? "*" : "";
        const options = tagName === "select"
          ? Array.from(element.options).slice(0, 25).map(option => cut(option.text, 60))
          : [];
        let href = "";
        if (tagName === "a") {
          const raw = element.getAttribute("href") || "";
          if (/^https?:\/\//i.test(raw)) {
            try {
              const url = new URL(raw, location.href);
              href = cut(url.host + url.pathname, 80);
            } catch (_) {}
          } else if (raw) href = cut(raw.match(/^[a-z]+:/i) ? raw.match(/^[a-z]+:/i)[0].replace(/:/, "") : raw, 80);
        }
        const ref = prefix + String(++counter);
        element.setAttribute("data-phil-ref", ref);
        let checked = null;
        if (tagName === "input" && ["checkbox","radio"].includes(type)) checked = !!element.checked;
        else if (element.getAttribute("aria-checked") != null) checked = element.getAttribute("aria-checked") === "true";
        const expanded = element.getAttribute("aria-expanded") != null
          ? element.getAttribute("aria-expanded") === "true"
          : (tagName === "summary" && element.parentElement && element.parentElement.tagName === "DETAILS"
             ? !!element.parentElement.open : null);
        const node = {
          id: nodes.length,
          parent: parentId,
          ref,
          tag: tagName,
          role,
          text: cut(text, maxText),
          name: cut(name, maxText),
          dom_id: element.id || "",
          name_attr: element.getAttribute("name") || "",
          type,
          href,
          options,
          checked,
          selected: tagName === "option" ? !!element.selected : null,
          expanded,
          disabled: !!element.disabled,
          required: !!element.required,
          clickable: interactive,
          focusable: element.tabIndex >= 0,
          scrollable,
          sensitive,
          submit: (tagName === "button" && element.type === "submit") ||
                  (tagName === "input" && ["submit","image"].includes(type) && !!element.form),
          x: Math.round(rect.left),
          y: Math.round(rect.top),
          w: Math.round(rect.width),
          h: Math.round(rect.height)
        };
        nodes.push(node);
        parentId = node.id;
      }
      if (interactive || heading) {
        continue;
      }
      if (element.shadowRoot) continue;
      walk(element, parentId);
    }
  };
  walk(document.body, -1);
  return {nodes: nodes.slice(0, maxNodes), truncated};
};
