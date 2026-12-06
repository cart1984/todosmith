// todosmith's web app: the list, collapsible sections, drag and drop, live updates. No framework, no build step.

const $ = (sel, root = document) => root.querySelector(sel);

const state = {
  list: null, // {version, title, sections: [{title, kind, items: [{id, text, notes, done, done_on, done_from}]}]}
  config: { done: "Done", archive: "Archive", note_lines: 3, note_width: 120 },
  editing: null, // id of the item being edited
  dragging: false,
  stale: false, // a newer version arrived while editing or dragging
  events: null,
};

// ---------- storage per device ----------

const COLLAPSED_KEY = "todosmith.collapsed";
const SECTION_KEY = "todosmith.addSection";

function collapsedMap() {
  try {
    return JSON.parse(localStorage.getItem(COLLAPSED_KEY)) || {};
  } catch {
    return {};
  }
}

function isCollapsed(section) {
  const map = collapsedMap();
  return section.title in map ? map[section.title] : section.kind !== null;
}

function setCollapsed(title, value) {
  const map = collapsedMap();
  map[title] = value;
  localStorage.setItem(COLLAPSED_KEY, JSON.stringify(map));
}

// ---------- talking to the server ----------

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function request(method, path, body) {
  const init = { method, headers: {}, credentials: "same-origin" };
  if (body !== undefined) {
    init.headers["content-type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError(0, "Can't reach the list. Check the connection.");
  }
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/api/session") {
    showSignin();
    throw new ApiError(401, "Sign in first.");
  }
  if (!res.ok) throw new ApiError(res.status, data.error || `Something went wrong (${res.status}).`);
  return data;
}

async function change(path, body) {
  try {
    const data = await request("POST", path, body);
    state.list = data.list;
    for (const w of data.result.warnings || []) toast(w);
    render();
    return data.result;
  } catch (e) {
    if (e.status === 404) {
      toast("That item changed meanwhile. The list is up to date again.", true);
      await refresh(true);
    } else if (e.status !== 401) {
      toast(e.message, true);
      await refresh(true);
    }
    return null;
  }
}

async function refresh(force = false) {
  if (!force && (state.editing || state.dragging)) {
    state.stale = true;
    return;
  }
  try {
    const data = await request("GET", "/api/list");
    state.list = data.list;
    state.config = data.config;
    state.stale = false;
    render();
  } catch (e) {
    if (e.status !== 401) toast(e.message, true);
  }
}

function settle() {
  // after editing or dragging: catch up with versions that arrived meanwhile
  if (state.stale && !state.editing && !state.dragging) refresh();
}

function connectEvents() {
  if (state.events) state.events.close();
  const live = $("#live");
  const events = new EventSource("/api/events");
  state.events = events;
  events.addEventListener("version", (e) => {
    live.className = "live on";
    live.title = live.ariaLabel = "Live";
    if (!state.list || e.data !== state.list.version) refresh();
  });
  events.onerror = () => {
    live.className = "live off";
    live.title = live.ariaLabel = "Offline: reconnecting…";
  };
}

// ---------- sign-in ----------

function showSignin() {
  if (state.events) state.events.close();
  state.events = null;
  $("#app").hidden = true;
  $("#signin").hidden = false;
  $("#token").focus();
}

async function start() {
  const who = await request("GET", "/api/whoami").catch(() => null);
  if (!who) {
    toast("Can't reach the list. Check the connection.", true);
    return;
  }
  if (!who.signed_in) {
    showSignin();
    return;
  }
  $("#signin").hidden = true;
  $("#app").hidden = false;
  await refresh(true);
  connectEvents();
  measureTop();
}

$("#signin-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#signin-error");
  error.textContent = "";
  try {
    await request("POST", "/api/session", { token: $("#token").value });
    $("#token").value = "";
    await start();
  } catch (err) {
    error.textContent = err.message;
  }
});

// ---------- rendering ----------

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v === null || v === undefined) continue;
    if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) el.append(c);
  return el;
}

// Archive stays in the file (and for agents) but out of the app: it only grows, and nobody browses it here.
function visibleSections() {
  return state.list.sections.filter((s) => s.kind !== "archive");
}

// Where "at the end" is for a section move or a new section: before the hidden Archive, so it stays last.
function endAnchor() {
  const archive = state.list.sections.find((s) => s.kind === "archive");
  return archive ? archive.title : null;
}

// A new section without a place goes above Done, with the other ordinary ones.
function newSectionAnchor() {
  const special = state.list.sections.find((s) => s.kind);
  return special ? special.title : null;
}

function openCount(section) {
  return section.kind ? section.items.length : section.items.filter((i) => !i.done).length;
}

function doneLabel(iso, from) {
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(y, m - 1, d);
  const sameYear = y === new Date().getFullYear();
  const day = date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: sameYear ? undefined : "numeric" });
  return `Done ${day}` + (from ? ` · from ${from}` : "");
}

function render() {
  if (!state.list) return;
  document.title = state.list.title;
  $("#title").textContent = state.list.title;
  renderAddSection();
  renderSidebar();
  renderSections();
}

function renderAddSection() {
  const select = $("#add-section");
  const wanted = select.value || localStorage.getItem(SECTION_KEY);
  select.replaceChildren(
    ...state.list.sections.filter((s) => !s.kind).map((s) => h("option", { value: s.title }, s.title)),
  );
  if ([...select.options].some((o) => o.value === wanted)) select.value = wanted;
}

function renderSidebar() {
  const entries = [];
  let separated = false;
  for (const s of visibleSections()) {
    if (s.kind && !separated) {
      entries.push(h("li", { class: "side-sep", "aria-hidden": "true" }));
      separated = true;
    }
    entries.push(
      h(
        "li",
        {},
        h(
          "button",
          {
            class: `side-entry${s.kind ? " special" : ""}${isCollapsed(s) ? " collapsed" : ""}`,
            dataset: { title: s.title },
            title: s.title,
          },
          h("span", { class: "name" }, s.title),
          h("span", { class: "n" }, String(openCount(s))),
        ),
      ),
    );
  }
  $("#sidebar").replaceChildren(
    h("ul", { class: "side-list" }, entries),
    h("button", { class: "plain side-add", onclick: () => addSectionDialog(newSectionAnchor()) }, "+ Add section"),
  );
}

function renderItem(item, section) {
  const notes = item.notes.length ? h("div", { class: "item-notes" }, item.notes.join("\n")) : null;
  const done = item.done_on ? h("div", { class: "done-date" }, doneLabel(item.done_on, item.done_from)) : null;
  return h(
    "li",
    { class: `item${item.done ? " done" : ""}`, dataset: { id: item.id, section: section.title } },
    h("span", { class: "handle", "aria-hidden": "true", title: "Drag to move" }, "⋮⋮"),
    h("input", { type: "checkbox", class: "check", checked: item.done, "aria-label": `Done: ${item.text}` }),
    h("div", { class: "item-body" }, h("div", { class: "item-text" }, item.text), notes, done),
    h("button", { class: "icon-button item-menu", "aria-label": `More for ${item.text}` }, "⋯"),
  );
}

function currentDraft() {
  const editor = $("#sections .editor");
  if (!editor) return null;
  return { text: $("input", editor).value, notes: $("textarea", editor).value };
}

function renderSections() {
  const main = $("#sections");
  const draft = state.editing ? currentDraft() : null;
  const nodes = visibleSections().map((s) => {
    const collapsed = isCollapsed(s);
    const body = s.items.length
      ? h("ul", { class: "items" }, s.items.map((i) => renderItem(i, s)))
      : h("div", { class: "empty" }, "Nothing here");
    return h(
      "section",
      {
        class: `section${s.kind ? " special" : ""}${collapsed ? " collapsed" : ""}`,
        dataset: { title: s.title, kind: s.kind || "" },
        id: sectionAnchor(s.title),
      },
      h(
        "div",
        { class: "section-header" },
        h("span", { class: "handle section-handle", "aria-hidden": "true", title: "Drag to move the section" }, "⋮⋮"),
        h(
          "button",
          { class: "section-toggle", "aria-expanded": String(!collapsed) },
          h("span", { class: "chevron", "aria-hidden": "true" }, "▾"),
          h("span", { class: "section-title" }, s.title),
          h("span", { class: "count", title: s.kind ? "Items" : "Open items" }, String(openCount(s))),
        ),
        h("button", { class: "icon-button section-menu", "aria-label": `More for section ${s.title}` }, "⋯"),
      ),
      body,
    );
  });
  main.replaceChildren(...nodes);
  if (state.editing) {
    const li = itemElement(state.editing);
    if (li) openEditor(li, findItem(state.editing), draft);
    else state.editing = null;
  }
}

function sectionAnchor(title) {
  return "s-" + title.toLowerCase().replace(/[^a-z0-9]+/g, "-");
}

function findItem(id) {
  for (const s of state.list.sections) for (const i of s.items) if (i.id === id) return i;
  return null;
}

function findSection(title) {
  return state.list.sections.find((s) => s.title === title) || null;
}

function itemElement(id) {
  return [...document.querySelectorAll("#sections .item")].find((li) => li.dataset.id === id) || null;
}

function toggleSection(title, collapsed) {
  setCollapsed(title, collapsed);
  const el = [...document.querySelectorAll("#sections .section")].find((s) => s.dataset.title === title);
  if (el) {
    el.classList.toggle("collapsed", collapsed);
    $(".section-toggle", el).setAttribute("aria-expanded", String(!collapsed));
  }
  renderSidebar();
}

function revealSection(title) {
  toggleSection(title, false);
  const el = [...document.querySelectorAll("#sections .section")].find((s) => s.dataset.title === title);
  if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------- adding ----------

$("#add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#add-text");
  const text = input.value.trim();
  if (!text) return;
  const section = $("#add-section").value;
  localStorage.setItem(SECTION_KEY, section);
  input.value = "";
  const result = await change("/api/add", { text, section });
  if (!result) input.value = text;
  else if (isCollapsed(findSection(section) || { title: section, kind: null })) toast(`Added to ${section}.`);
  input.focus();
});

$("#add-section").addEventListener("change", (e) => localStorage.setItem(SECTION_KEY, e.target.value));

// ---------- editing ----------

function noteHint(text) {
  const lines = text.split("\n").filter((l) => l.trim());
  const long = lines.some((l) => l.length > state.config.note_width);
  if (lines.length > state.config.note_lines) return [`${lines.length} lines of notes: keep them short`, true];
  if (long) return [`A line is longer than ${state.config.note_width} characters`, true];
  return ["Enter saves · Esc cancels", false];
}

function openEditor(li, item, draft = null) {
  const body = $(".item-body", li);
  const text = h("input", { "aria-label": "Text" });
  text.value = draft ? draft.text : item.text;
  const notes = h("textarea", { rows: Math.max(2, item.notes.length + 1), placeholder: "Notes (optional)", "aria-label": "Notes" });
  notes.value = draft ? draft.notes : item.notes.join("\n");
  const hint = h("span", { class: "hint" });
  const updateHint = () => {
    const [msg, warn] = noteHint(notes.value);
    hint.textContent = msg;
    hint.classList.toggle("warn", warn);
  };
  updateHint();
  const save = async () => {
    const newText = text.value.trim();
    if (!newText) return toast("An item needs some text.", true);
    state.editing = null;
    const unchanged = newText === item.text && notes.value.trim() === item.notes.join("\n").trim();
    if (unchanged) {
      render();
      settle();
      return;
    }
    await change("/api/edit", { id: item.id, text: newText, notes: notes.value });
    settle();
  };
  const cancel = () => {
    state.editing = null;
    render();
    settle();
  };
  const keys = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      cancel();
    } else if (e.key === "Enter" && (e.target === text || e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      save();
    }
  };
  text.addEventListener("keydown", keys);
  notes.addEventListener("keydown", keys);
  notes.addEventListener("input", updateHint);
  const editor = h(
    "div",
    { class: "editor" },
    text,
    notes,
    h(
      "div",
      { class: "editor-foot" },
      hint,
      h("button", { type: "button", class: "plain", onclick: cancel }, "Cancel"),
      h("button", { type: "button", class: "primary", onclick: save }, "Save"),
    ),
  );
  body.replaceWith(editor);
  $(".item-menu", li).hidden = true;
  text.focus();
  text.setSelectionRange(text.value.length, text.value.length);
}

function startEdit(id) {
  if (state.editing && state.editing !== id) render();
  const item = findItem(id);
  const li = itemElement(id);
  if (!item || !li) return;
  state.editing = id;
  openEditor(li, item);
}

// ---------- menus ----------

function sheet(title, content) {
  $("#sheet-title").textContent = title;
  $("#sheet-body").replaceChildren(content);
  $("#sheet").hidden = false;
  const first = $("#sheet-body button:not(:disabled), #sheet-body input");
  if (first) first.focus();
}

function closeSheet() {
  $("#sheet").hidden = true;
  $("#sheet-body").replaceChildren();
}

$("#sheet").addEventListener("click", (e) => {
  if (e.target.closest("[data-close]")) closeSheet();
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#sheet").hidden) closeSheet();
  const typing = e.target.closest("input, textarea, select");
  if (!typing && $("#sheet").hidden && (e.key === "n" || e.key === "/") && !e.metaKey && !e.ctrlKey) {
    e.preventDefault();
    $("#add-text").focus();
  }
});

function actions(list) {
  return h(
    "div",
    { class: "sheet-actions" },
    list.map((a) =>
      a === "-"
        ? h("div", { class: "sheet-sep" })
        : h(
            "button",
            {
              class: a.danger ? "danger" : "",
              disabled: a.disabled,
              onclick: async () => {
                if (!a.keepOpen) closeSheet();
                await a.run();
              },
            },
            a.label,
            a.note !== undefined ? h("span", { class: "n" }, a.note) : null,
          ),
    ),
  );
}

function itemMenu(id) {
  const item = findItem(id);
  const li = itemElement(id);
  if (!item || !li) return;
  const section = findSection(li.dataset.section);
  sheet(
    item.text,
    actions([
      { label: "Edit", run: () => startEdit(id) },
      { label: "Move to…", keepOpen: true, run: () => moveMenu(id, section.title) },
      item.done
        ? { label: "Untick", run: () => change("/api/done", { id, done: false }) }
        : { label: "Done", run: () => change("/api/done", { id }) },
      section.kind !== "archive" ? { label: `Move to ${state.config.archive}`, run: () => change("/api/archive", { id }) } : null,
      "-",
      { label: "Delete…", danger: true, keepOpen: true, run: () => confirmDelete(item) },
    ].filter(Boolean)),
  );
}

function moveMenu(id, from) {
  const item = findItem(id);
  const move = (section, position) => async () => {
    closeSheet();
    await change("/api/move", { id, section, position });
  };
  const rows = visibleSections().map((s) =>
    h(
      "div",
      { class: "move-row", dataset: { title: s.title } },
      h("span", { class: "name" }, s.title, s.title === from ? h("span", { class: "here" }, " · here") : null),
      h("button", { class: "plain", "aria-label": `Top of ${s.title}`, onclick: move(s.title, "top") }, "↑ Top"),
      h("button", { class: "plain", "aria-label": `Bottom of ${s.title}`, onclick: move(s.title, "bottom") }, "↓ Bottom"),
    ),
  );
  sheet(`Move “${item.text}” to`, h("div", { class: "move-rows" }, rows));
}

function confirmDelete(item) {
  sheet(
    `Delete “${item.text}”?`,
    actions([
      { label: "Delete", danger: true, run: () => change("/api/delete", { id: item.id }) },
      { label: "Cancel", run: () => {} },
    ]),
  );
}

function sectionMenu(title) {
  const s = findSection(title);
  if (!s) return;
  const all = visibleSections();
  const i = all.indexOf(s);
  sheet(
    title,
    actions(
      [
        { label: "Rename…", keepOpen: true, run: () => renameDialog(title) },
        { label: "Add a section above…", keepOpen: true, run: () => addSectionDialog(title) },
        {
          label: "Add a section below…",
          keepOpen: true,
          run: () => addSectionDialog(all[i + 1] ? all[i + 1].title : endAnchor()),
        },
        {
          label: "Move up",
          disabled: i === 0,
          run: () => change("/api/section/move", { title, before: all[i - 1].title }),
        },
        {
          label: "Move down",
          disabled: i === all.length - 1,
          run: () => change("/api/section/move", { title, before: all[i + 2] ? all[i + 2].title : endAnchor() }),
        },
        s.kind === "done"
          ? { label: `Move all to ${state.config.archive}`, disabled: !s.items.length, run: () => change("/api/archive-done", {}) }
          : null,
        "-",
        {
          label: s.items.length ? "Delete (move its items first)" : "Delete section",
          danger: true,
          disabled: s.items.length > 0,
          run: () => change("/api/section/delete", { title }),
        },
      ].filter(Boolean),
    ),
  );
}

function textDialog(title, value, button, submit) {
  const input = h("input", { value, "aria-label": title });
  const form = h(
    "form",
    {
      class: "sheet-form",
      onsubmit: async (e) => {
        e.preventDefault();
        const v = input.value.trim();
        if (!v) return;
        closeSheet();
        await submit(v);
      },
    },
    input,
    h(
      "div",
      { class: "row" },
      h("button", { type: "button", class: "plain", onclick: closeSheet }, "Cancel"),
      h("button", { type: "submit", class: "primary" }, button),
    ),
  );
  sheet(title, form);
  input.focus();
  input.select();
}

function renameDialog(title) {
  textDialog(`Rename “${title}”`, title, "Rename", async (newTitle) => {
    if (newTitle === title) return;
    const wasCollapsed = isCollapsed(findSection(title));
    const ok = await change("/api/section/rename", { title, new_title: newTitle });
    if (ok) setCollapsed(newTitle, wasCollapsed);
  });
}

function addSectionDialog(before) {
  textDialog("New section", "", "Add", (title) => change("/api/section/add", { title, before }));
}

$("#menu-button").addEventListener("click", () => {
  sheet(
    "List",
    actions([
      { label: "Add a section…", keepOpen: true, run: () => addSectionDialog(newSectionAnchor()) },
      {
        label: "Expand all",
        run: () => {
          for (const s of state.list.sections) setCollapsed(s.title, false);
          render();
        },
      },
      {
        label: "Collapse all",
        run: () => {
          for (const s of state.list.sections) setCollapsed(s.title, true);
          render();
        },
      },
      "-",
      {
        label: "Sign out on this device",
        run: async () => {
          await request("DELETE", "/api/session").catch(() => null);
          showSignin();
        },
      },
    ]),
  );
});

// ---------- clicks in the list ----------

let longPressed = false;

$("#sections").addEventListener("click", (e) => {
  if (state.dragging) return;
  const t = e.target;
  if (t.closest(".section-toggle")) {
    const title = t.closest(".section").dataset.title;
    toggleSection(title, !isCollapsed(findSection(title)));
  } else if (t.closest(".section-menu")) {
    sectionMenu(t.closest(".section").dataset.title);
  } else if (t.closest(".item-menu")) {
    itemMenu(t.closest(".item").dataset.id);
  } else if (t.closest(".item-body")) {
    if (longPressed) return;
    if (window.getSelection().toString()) return; // selecting text, not editing
    startEdit(t.closest(".item").dataset.id);
  }
});

$("#sections").addEventListener("change", (e) => {
  if (!e.target.classList.contains("check")) return;
  const li = e.target.closest(".item");
  change("/api/done", { id: li.dataset.id, done: e.target.checked });
});

$("#sidebar").addEventListener("click", (e) => {
  const entry = e.target.closest(".side-entry");
  if (entry && !suppressClick) revealSection(entry.dataset.title);
});

// Long press on an item (phones): its menu, with "Move to…"
let pressTimer = null;
let swallowClickUntil = 0;
document.addEventListener(
  "click",
  (e) => {
    if (performance.now() < swallowClickUntil) {
      swallowClickUntil = 0;
      e.stopPropagation();
      e.preventDefault();
    }
  },
  true,
);
$("#sections").addEventListener("pointerdown", (e) => {
  const body = e.target.closest(".item-body");
  longPressed = false;
  if (!body || e.pointerType === "mouse") return;
  const id = body.closest(".item").dataset.id;
  const x = e.clientX;
  const y = e.clientY;
  const cancel = () => {
    clearTimeout(pressTimer);
    window.removeEventListener("pointermove", moved);
    window.removeEventListener("pointerup", cancel);
    window.removeEventListener("pointercancel", cancel);
  };
  const moved = (m) => {
    if (Math.hypot(m.clientX - x, m.clientY - y) > 8) cancel();
  };
  window.addEventListener("pointermove", moved);
  window.addEventListener("pointerup", cancel);
  window.addEventListener("pointercancel", cancel);
  pressTimer = setTimeout(() => {
    cancel();
    longPressed = true;
    swallowClickUntil = performance.now() + 1000; // lifting the finger clicks whatever is under it: the menu
    if (navigator.vibrate) navigator.vibrate(10);
    itemMenu(id);
  }, 500);
});
const touchScreen = matchMedia("(hover: none)").matches;
$("#sections").addEventListener("contextmenu", (e) => {
  if (touchScreen && e.target.closest(".item-body")) e.preventDefault(); // the long press opens our menu instead
});

// ---------- drag and drop ----------
// Pointer events, so it works the same with a mouse, a pen and a finger. Items are dragged by their handle;
// sections by the handle in their header or by their name in the sidebar.

let drag = null;
let suppressClick = false;

function beginDrag(e, kind, source, key) {
  if (e.button !== 0 || state.editing) return;
  drag = { kind, source, key, x: e.clientX, y: e.clientY, started: false, target: null, pointer: e.pointerId };
  window.addEventListener("pointermove", onDragMove);
  window.addEventListener("pointerup", onDragEnd);
  window.addEventListener("pointercancel", cancelDrag);
  window.addEventListener("keydown", escapeDrag);
}

$("#sections").addEventListener("pointerdown", (e) => {
  const handle = e.target.closest(".handle");
  if (!handle) return;
  e.preventDefault();
  if (handle.classList.contains("section-handle")) {
    const section = handle.closest(".section");
    beginDrag(e, "section", section, section.dataset.title);
  } else {
    const li = handle.closest(".item");
    beginDrag(e, "item", li, li.dataset.id);
  }
});

$("#sidebar").addEventListener("pointerdown", (e) => {
  const entry = e.target.closest(".side-entry");
  if (!entry) return;
  suppressClick = false;
  beginDrag(e, "section", entry, entry.dataset.title);
});

function startDragging() {
  drag.started = true;
  state.dragging = true;
  suppressClick = true;
  document.body.classList.add("is-dragging");
  const rect = drag.source.getBoundingClientRect();
  const ghost =
    drag.kind === "item" || drag.source.classList.contains("side-entry")
      ? drag.source.cloneNode(true)
      : $(".section-header", drag.source).cloneNode(true);
  ghost.classList.add("ghost");
  ghost.style.width = `${rect.width}px`;
  document.body.append(ghost);
  drag.ghost = ghost;
  drag.dx = drag.x - rect.left;
  drag.dy = drag.y - rect.top;
  drag.source.classList.add("dragging");
  const listy = drag.kind === "item" || drag.source.classList.contains("side-entry");
  drag.placeholder = h(listy ? "li" : "div", { class: "placeholder", "aria-hidden": "true" });
  autoScroll();
}

function onDragMove(e) {
  if (!drag) return;
  drag.lastX = e.clientX;
  drag.lastY = e.clientY;
  if (!drag.started) {
    if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return;
    startDragging();
  }
  e.preventDefault();
  drag.ghost.style.left = `${e.clientX - drag.dx}px`;
  drag.ghost.style.top = `${e.clientY - drag.dy}px`;
  locate(e.clientX, e.clientY);
}

function clearHighlight() {
  for (const el of document.querySelectorAll(".drop-target")) el.classList.remove("drop-target");
}

function placeAt(where) {
  // where: {before: element} | {after: element} | {into: element (start of)}
  if (where.before) where.before.before(drag.placeholder);
  else if (where.after) where.after.after(drag.placeholder);
  else if (where.into) where.into.prepend(drag.placeholder);
}

function locate(x, y) {
  const el = document.elementFromPoint(x, y);
  if (!el) return;
  clearHighlight();
  if (drag.kind === "item") locateItem(el, y);
  else locateSection(el, y);
}

function locateItem(el, y) {
  const entry = el.closest(".side-entry");
  if (entry) {
    drag.placeholder.remove();
    entry.classList.add("drop-target");
    drag.target = { section: entry.dataset.title, position: "top" };
    return;
  }
  const li = el.closest("#sections .item");
  if (li && li !== drag.source) {
    const r = li.getBoundingClientRect();
    const before = y < r.top + r.height / 2;
    placeAt(before ? { before: li } : { after: li });
    drag.target = { section: li.dataset.section, placeholder: true };
    return;
  }
  const section = el.closest("#sections .section");
  if (!section) return;
  const title = section.dataset.title;
  const list = $(".items", section);
  const header = el.closest(".section-header");
  const collapsed = section.classList.contains("collapsed");
  if (collapsed || !list) {
    drag.placeholder.remove();
    $(".section-header", section).classList.add("drop-target");
    drag.target = { section: title, position: "top" };
  } else if (header) {
    placeAt({ into: list });
    drag.target = { section: title, placeholder: true };
  }
}

function locateSection(el, y) {
  const inSidebar = drag.source.classList.contains("side-entry");
  const candidate = inSidebar ? el.closest(".side-entry") : el.closest("#sections .section");
  if (!candidate || candidate === drag.source) return;
  const r = candidate.getBoundingClientRect();
  const before = y < r.top + Math.min(r.height / 2, 40);
  const anchor = inSidebar ? candidate.parentElement : candidate;
  placeAt(before ? { before: anchor } : { after: anchor });
  drag.target = { placeholder: true };
}

function autoScroll() {
  if (!drag || !drag.started) return;
  const top = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--top")) || 0;
  const y = drag.lastY ?? drag.y;
  const edge = 70;
  let speed = 0;
  if (y < top + edge) speed = -Math.ceil((top + edge - y) / 6);
  else if (y > window.innerHeight - edge) speed = Math.ceil((y - (window.innerHeight - edge)) / 6);
  if (speed) {
    window.scrollBy(0, speed);
    locate(drag.lastX ?? drag.x, y);
  }
  requestAnimationFrame(autoScroll);
}

function endDrag() {
  window.removeEventListener("pointermove", onDragMove);
  window.removeEventListener("pointerup", onDragEnd);
  window.removeEventListener("pointercancel", cancelDrag);
  window.removeEventListener("keydown", escapeDrag);
  if (drag && drag.started) {
    drag.ghost.remove();
    drag.source.classList.remove("dragging");
    document.body.classList.remove("is-dragging");
    clearHighlight();
  }
  const d = drag;
  drag = null;
  state.dragging = false;
  setTimeout(() => (suppressClick = false), 0);
  return d;
}

function cancelDrag() {
  const d = endDrag();
  if (d && d.placeholder) d.placeholder.remove();
  settle();
}

function escapeDrag(e) {
  if (e.key === "Escape") cancelDrag();
}

async function onDragEnd() {
  const d = endDrag();
  if (!d || !d.started || !d.target) {
    if (d && d.placeholder) d.placeholder.remove();
    settle();
    return;
  }
  if (d.kind === "item") await dropItem(d);
  else await dropSection(d);
  settle();
}

async function dropItem(d) {
  const id = d.key;
  const from = d.source.dataset.section;
  if (!d.target.placeholder) {
    d.placeholder.remove();
    if (d.target.section === from) return;
    await change("/api/move", { id, section: d.target.section, position: d.target.position });
    return;
  }
  if (!d.placeholder.isConnected) return;
  // the item that will follow the dropped one, if any
  let next = d.placeholder.nextElementSibling;
  while (next && (next === d.source || !next.classList.contains("item"))) next = next.nextElementSibling;
  const prev = d.placeholder.previousElementSibling;
  const samePlace =
    (prev === d.source || d.placeholder.nextElementSibling === d.source) && d.target.section === from;
  d.placeholder.replaceWith(d.source); // show it where it was dropped while the server confirms
  if (samePlace) return;
  const body = { id, section: d.target.section };
  if (next) body.before_id = next.dataset.id;
  else body.position = "bottom";
  await change("/api/move", body);
}

async function dropSection(d) {
  if (!d.placeholder.isConnected) return;
  const inSidebar = d.source.classList.contains("side-entry");
  const sourceNode = inSidebar ? d.source.parentElement : d.source;
  let next = d.placeholder.nextElementSibling;
  while (next && (next === sourceNode || !(inSidebar ? $(".side-entry", next) : next.classList.contains("section"))))
    next = next.nextElementSibling;
  const samePlace = d.placeholder.nextElementSibling === sourceNode || d.placeholder.previousElementSibling === sourceNode;
  d.placeholder.remove();
  if (samePlace) return;
  const before = next ? (inSidebar ? $(".side-entry", next).dataset.title : next.dataset.title) : endAnchor();
  await change("/api/section/move", { title: d.key, before });
}

// ---------- small things ----------

let toastTimer = null;
function toast(message, error = false) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", error);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), error ? 5000 : 2500);
}

function measureTop() {
  const form = $("#add-form");
  document.documentElement.style.setProperty("--top", `${form.offsetHeight}px`);
}
window.addEventListener("resize", measureTop);

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && state.list) {
    refresh();
    if (!state.events || state.events.readyState === EventSource.CLOSED) connectEvents();
  }
});

start();
