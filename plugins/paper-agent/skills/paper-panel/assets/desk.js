"use strict";
const tabsById = new Map();
let active = null,
	view = "library",
	recent = [],
	positions = {},
	pending = Promise.resolve();
const initial = new URLSearchParams(location.search);

function persist() {
	const tab = tabsById.get(active);
	const body = {
		view,
		folder: catalog.folder,
		active,
		ready: !!tab?.ready,
		tabs: Array.from(tabsById.values(), (t) => ({
			uid: t.uid,
			title: t.title,
			zotero: t.zotero,
			collection: t.collection,
		})),
		...positions[active],
	};
	pending = pending
		.then(() => api("/desk", body))
		.catch(() => notice("阅读位置未同步，请检查面板服务。"));
}

function tabButtons() {
	showActiveMark();
	const home = $("#homeTab");
	home.replaceChildren(
		icon(view === "library" ? "library-big" : "search"),
		view === "library" ? "Zotero 文库" : "检索结果",
	);
	home.setAttribute("aria-pressed", !active);
	for (const name of ["Library", "Search"])
		$("#show" + name).setAttribute(
			"aria-pressed",
			view === name.toLowerCase() && !active,
		);
	const strip = $("#documents");
	strip.replaceChildren();
	for (const t of tabsById.values()) {
		const row = el("div", null, "docTab");
		const select = el("button");
		select.title = t.title;
		select.setAttribute("role", "tab");
		select.setAttribute("aria-selected", t.uid === active);
		select.append(icon("file-text"), el("span", t.title));
		select.onclick = () => activate(t.uid);
		const close = el("button", null, "closeDoc");
		close.title = "关闭 " + t.title;
		close.setAttribute("aria-label", close.title);
		close.append(icon("x"));
		close.onclick = () => closeTab(t.uid);
		row.append(select, close);
		strip.append(row);
	}
	strip
		.querySelector("[aria-selected=true]")
		?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function mount(t, page) {
	const [kind, a, b, c] = t.uid.split(":");
	const params = new URLSearchParams(
		kind === "z" ? { zotero: a, attachment: b } : { run: a, batch: b, id: c },
	);
	const pos = positions[t.uid];
	if (pos && !page) for (const [k, v] of Object.entries(pos)) params.set(k, v);
	if (page) params.set("page", page);
	const frame = el("iframe");
	frame.title = "阅读原文 · " + t.title;
	frame.src = "/reader/reader.html?" + params;
	frame.onload = () =>
		frame.contentWindow.postMessage({ title: t.title }, location.origin);
	t.frame = frame;
	$("#readers").append(frame);
}

function rememberRecent(t) {
	recent = [
		{ uid: t.uid, title: t.title },
		...recent.filter((r) => r.uid !== t.uid),
	].slice(0, 50);
}

function activate(uid, page) {
	const t = tabsById.get(uid);
	if (!t) return;
	active = uid;
	$("#libraryView").hidden = $("#searchView").hidden = true;
	$("#readers").hidden = false;
	if (!t.frame) mount(t, page);
	else if (page)
		t.frame.contentWindow.postMessage({ go: Number(page) }, location.origin);
	for (const item of tabsById.values()) {
		if (!item.frame) continue;
		const visible = item === t;
		item.frame.id = visible ? "reader" : "";
		item.frame.hidden = !visible;
	}
	if (t.ready) rememberRecent(t);
	if (t.rendered && !t.marked) {
		t.marked = true;
		syncMarks("opened", markId(uid));
	}
	document.title = t.title + " · Paper Agent";
	tabButtons();
	persist();
	t.frame.focus();
	t.frame.contentWindow.postMessage({ active: true }, location.origin);
}

function openDocument(doc, page) {
	let t = tabsById.get(doc.uid);
	if (!t && doc.zotero)
		t = [...tabsById.values()].find(
			(x) =>
				x.zotero === doc.zotero || x.uid.startsWith("z:" + doc.zotero + ":"),
		);
	if (!t) {
		if (tabsById.size >= 100) return notice("请先关闭部分论文标签。");
		tabsById.set(doc.uid, doc);
		t = doc;
	}
	activate(t.uid, page);
}

function closeTab(uid) {
	const ids = [...tabsById.keys()],
		index = ids.indexOf(uid);
	tabsById.get(uid)?.frame?.remove();
	tabsById.delete(uid);
	if (active === uid) {
		const next = ids[index + 1] || ids[index - 1];
		if (next) activate(next);
		else home(view);
	} else {
		tabButtons();
		persist();
	}
}

function home(next) {
	active = null;
	view = next;
	$("#readers").hidden = true;
	$("#reader")?.removeAttribute("id");
	$("#libraryView").hidden = view !== "library";
	$("#searchView").hidden = view !== "search";
	if (view === "library") {
		if (!catalog.loaded) refreshLibrary();
		else if (catalog.folder === "recent") renderBooks();
	} else if (!data && $("#noRuns").hidden) load(initial.get("run"));
	document.title =
		(view === "library" ? "Zotero 文库" : "检索结果") + " · Paper Agent";
	tabButtons();
	persist();
	if (next === "search" ? data : catalog.loaded) syncMarks();
}

window.addEventListener("message", (e) => {
	if (e.origin !== location.origin) return;
	const t = [...tabsById.values()].find(
		(row) => row.frame?.contentWindow === e.source,
	);
	if (!t) return;
	if (e.data === "rendered") {
		t.rendered = true;
		if (t.uid === active) {
			t.marked = true;
			syncMarks("opened", markId(t.uid));
		}
	}
	if (e.data === "close" && t.uid === active) return home(view);
	if (e.data?.position) {
		const first = !t.ready;
		t.ready = true;
		positions[t.uid] = e.data.position;
		if (t.uid === active && !document.hidden) {
			if (first) rememberRecent(t);
			persist();
		}
	}
	if (e.data === "loading") {
		t.ready = false;
		t.rendered = false;
		t.marked = false;
		showActiveMark();
		if (t.uid === active) persist();
	}
});
$("#homeTab").onclick = () => home(view);
$("#showLibrary").onclick = () => home("library");
$("#showSearch").onclick = () => home("search");
$("#documents").onwheel = (e) => {
	if (Math.abs(e.deltaY) > Math.abs(e.deltaX))
		$("#documents").scrollLeft += e.deltaY;
};
let initialized = false;
window.addEventListener("focus", () => {
	if (initialized && !document.hidden) {
		persist();
		if (!active) syncMarks();
	}
});
document.addEventListener("visibilitychange", () => {
	if (initialized && !document.hidden) persist();
});

async function startDesk() {
	const state = await api("/desk", { op: "load" });
	positions = state.positions || {};
	recent = state.recent || [];
	catalog.folder = state.folder || "all";
	for (const doc of state.tabs) tabsById.set(doc.uid, doc);
	const requested = initial.get("run") ? "search" : initial.get("view");
	view = requested || state.view || "library";
	initialized = true;
	if (!requested && tabsById.has(state.active)) activate(state.active);
	else if (view === "search") {
		await load(initial.get("run"));
		home("search");
		if (data && data.run === initial.get("run")) {
			const paper = visible.find((p) => p.id === Number(initial.get("paper")));
			if (paper) {
				openDetail(paper.id);
				openReader(paper, initial.get("page"));
			}
		}
	} else home("library");
	window.history.replaceState(null, "", "/");
}
startDesk().catch((e) => notice(e.message));
