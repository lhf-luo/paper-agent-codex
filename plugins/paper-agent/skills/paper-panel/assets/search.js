"use strict";
const $ = (selector) => document.querySelector(selector);
const all = (selector) => [...document.querySelectorAll(selector)];
const selected = new Set();
const dialog = $("#confirm");
let data,
	visible = [],
	current = null,
	tab = "all",
	sort = "",
	direction = 1;
let savedScroll = 0,
	noticeTimer,
	saving = false;

function el(tag, text, cls) {
	const node = document.createElement(tag);
	if (cls) node.className = cls;
	if (text != null) node.textContent = text;
	return node;
}
function icon(name) {
	const ns = "http://www.w3.org/2000/svg";
	const svg = document.createElementNS(ns, "svg");
	const props = {
		viewBox: "0 0 24 24",
		fill: "none",
		stroke: "currentColor",
		"stroke-width": 1.8,
		"stroke-linecap": "round",
		"stroke-linejoin": "round",
		"aria-hidden": true,
	};
	for (const [k, v] of Object.entries(props)) svg.setAttribute(k, v);
	for (const [type, attrs] of icons[name]) {
		const child = document.createElementNS(ns, type);
		for (const [k, v] of Object.entries(attrs))
			if (k !== "key") child.setAttribute(k, v);
		svg.append(child);
	}
	return svg;
}
all("[data-icon]").forEach((n) => n.replaceWith(icon(n.dataset.icon)));

function link(url, label, title) {
	if (!url || !/^https?:\/\//i.test(url)) return null;
	const a = el("a");
	a.href = url;
	a.target = "_blank";
	a.rel = "noopener noreferrer";
	a.title = title || label;
	a.setAttribute("aria-label", a.title);
	if (label) a.append(el("span", label));
	a.append(icon("external-link"));
	return a;
}
const doiURL = (p) =>
	p.doi
		? "https://doi.org/" +
			p.doi.replace(/^(https?:\/\/(dx\.)?doi\.org\/|doi:\s*)/i, "")
		: "";
const urlFor = (p) =>
	p.landing_url ||
	doiURL(p) ||
	(p.arxiv_id && "https://arxiv.org/abs/" + p.arxiv_id);
const venue = (p) => [p.year, p.venue].filter(Boolean).join(" / ");
const rank = (p, full = false) =>
	el("span", (full ? "CCF " : "") + p.ccf, "rank " + p.ccf);
const sourceName = (key) =>
	({
		arxiv: "arXiv",
		openalex: "OpenAlex",
		semanticscholar: "Semantic Scholar",
		dblp: "DBLP",
		dblp_local: "DBLP Local",
	})[key] || key;

function notice(message) {
	clearTimeout(noticeTimer);
	$("#notice").textContent = message;
	$("#notice").hidden = false;
	noticeTimer = setTimeout(() => ($("#notice").hidden = true), 4800);
}
async function api(path, body) {
	const res = await fetch(
		path,
		body
			? {
					method: "POST",
					headers: { "Content-Type": "application/json" },
					body: JSON.stringify(body),
				}
			: {},
	);
	const reply = await res.json();
	if (!res.ok) throw Error(reply.error || "操作未完成，请刷新后再试。");
	return reply;
}

function appendStatus(target, p) {
	if (p.status === "check") target.append(el("span", "待核", "state"));
	if (p.status === "background")
		target.append(el("span", "背景", "background"));
}

function titleCell(p) {
	const td = el("td");
	td.dataset.brief = [p.focus, p.relevance].filter(Boolean).join(" · ");
	const btn = el("button", p.title, "paperTitle");
	btn.onclick = () => (current === p.id ? closeDetail() : openDetail(p.id));
	btn.setAttribute("aria-expanded", current === p.id);
	const meta = el("div", null, "meta");
	meta.append(el("span", "#" + p.id, "number"));
	appendStatus(meta, p);
	if (p.saved) meta.append(el("span", "已收藏", "saved"));
	meta.append(markControl(searchId(p)));
	const ext = link(urlFor(p), null, "打开论文页");
	if (ext) {
		ext.className = "open";
		meta.append(ext);
	}
	const compact = el("span", null, "compact");
	const name = el("span", venue(p), "venueText");
	name.title = venue(p);
	compact.append(name);
	if (p.ccf) compact.append(rank(p, true));
	meta.append(compact);
	td.append(btn, meta);
	return td;
}

function row(p) {
	const tr = el("tr");
	tr.dataset.id = p.id;
	const box = el("input");
	box.type = "checkbox";
	box.setAttribute("aria-label", `选择第 ${p.id} 篇`);
	box.onchange = () => toggle(p.id, box.checked);
	const cell = el("td");
	cell.append(box);
	const focus = el("td", p.focus);
	focus.append(el("span", p.relevance, "mobileOnly"));
	const pub = el("td", p.year);
	pub.append(el("div", p.venue, "venue"));
	pub.title = venue(p);
	const id = el("td");
	const label = p.doi || (p.arxiv_id ? "arXiv:" + p.arxiv_id : "");
	if (label) {
		const anchor = link(doiURL(p) || urlFor(p), label);
		if (anchor) {
			anchor.className = "identifier";
			anchor.replaceChildren(label);
			id.append(anchor);
		}
	}
	const ccf = el("td");
	if (p.ccf) ccf.append(rank(p));
	tr.append(cell, titleCell(p), focus, el("td", p.relevance), pub, id, ccf);
	return tr;
}

function toggle(id, checked) {
	if (checked) selected.add(id);
	else selected.delete(id);
	updateSelection();
}
function updateSelection() {
	const choices = visible;
	const checked = choices.filter((p) => selected.has(p.id)).length;
	$("#all").disabled = !choices.length;
	$("#all").checked = !!checked && checked === choices.length;
	$("#all").indeterminate = checked > 0 && checked < choices.length;
	all("#rows tr").forEach((tr) => {
		const isSelected = selected.has(+tr.dataset.id);
		tr.classList.toggle("selected", isSelected);
		tr.querySelector("input").checked = isSelected;
	});
	$("#save").disabled = !selected.size || saving;
	$("#save span").textContent = selected.size
		? `保存到 Zotero (${selected.size})`
		: "保存到 Zotero";
	$("#clear").hidden = !selected.size;
	$("#chosen").textContent = selected.size
		? `已选 ${selected.size} 篇` +
			(checked < selected.size
				? `（另 ${selected.size - checked} 篇不在当前列表）`
				: "")
		: "";
	const pick = $("#pick");
	if (pick && !pick.disabled) {
		const chosen = selected.has(current);
		pick.replaceChildren(
			icon(chosen ? "check" : "bookmark-plus"),
			chosen ? "已选择" : "选择此文",
		);
		pick.setAttribute("aria-pressed", chosen);
	}
}

function draw() {
	const q = $("#query").value.trim().toLowerCase();
	const r = $("#rank").value;
	const filtered = data.papers.filter(
		(p) =>
			matchesMark(searchId(p), searchMarkFilter) &&
			(!r || r === p.ccf) &&
			[
				p.title,
				p.venue,
				p.year,
				p.doi,
				p.arxiv_id,
				p.focus,
				p.relevance,
				...(p.authors || []),
			]
				.join(" ")
				.toLowerCase()
				.includes(q),
	);
	const tabs = [
		["all", "全部"],
		["keep", data.split_background ? "直接相关" : "保留"],
		...(data.split_background ? [["background", "背景"]] : []),
		["check", "待核"],
	];
	$("#tabs").replaceChildren(
		...tabs.map(([key, label]) => {
			const button = el("button", label);
			button.append(
				el(
					"span",
					filtered.filter((p) => key === "all" || p.status === key).length,
				),
			);
			button.setAttribute("aria-pressed", key === tab);
			button.onclick = () => {
				tab = key;
				refresh();
			};
			return button;
		}),
	);
	visible = filtered.filter((p) => tab === "all" || p.status === tab);
	if (sort)
		visible.sort((a, b) => {
			if (!a[sort] || !b[sort]) return Number(!a[sort]) - Number(!b[sort]);
			return (
				direction *
				String(a[sort]).localeCompare(String(b[sort]), "zh-CN", {
					numeric: true,
				})
			);
		});
	for (const button of all("[data-sort]")) {
		const active = sort === button.dataset.sort;
		button.parentElement.setAttribute(
			"aria-sort",
			active ? (direction > 0 ? "ascending" : "descending") : "none",
		);
		button
			.querySelector("svg")
			.replaceWith(
				icon(
					active
						? direction > 0
							? "arrow-up"
							: "arrow-down"
						: "arrow-up-down",
				),
			);
	}
	$("#rows").replaceChildren(...visible.map(row));
	$("#empty").hidden = !!visible.length;
	$("#shown").textContent = `显示 ${visible.length} / ${data.papers.length} 篇`;
	if (current && visible.some((p) => p.id === current)) openDetail(current);
	else if (current) closeDetail();
	updateSelection();
}
function refresh() {
	draw();
	$("#list").scrollTop = 0;
}
$("#query").oninput = refresh;
$("#rank").onchange = refresh;
$("#reset").onclick = () => {
	tab = "all";
	$("#query").value = "";
	$("#rank").value = "";
	searchMarkFilter.value = "";
	refresh();
};
$("#all").onchange = () => {
	for (const p of visible) {
		if ($("#all").checked) selected.add(p.id);
		else selected.delete(p.id);
	}
	updateSelection();
};
$("#clear").onclick = () => {
	selected.clear();
	updateSelection();
};
all("[data-sort]").forEach(
	(btn) =>
		(btn.onclick = () => {
			const field = btn.dataset.sort;
			if (field !== sort) {
				sort = field;
				direction = field === "year" ? -1 : 1;
			} else if (direction === (field === "year" ? -1 : 1)) direction *= -1;
			else sort = "";
			refresh();
		}),
);

function closeDetail() {
	const tr = $(`#rows tr[data-id="${current}"]`);
	current = null;
	$("aside").hidden = true;
	$("main").classList.remove("split");
	$("#details").replaceChildren();
	if (tr) {
		tr.classList.remove("active");
		const button = tr.querySelector(".paperTitle");
		button.setAttribute("aria-expanded", false);
		button.focus({ preventScroll: true });
	}
	$("#list").scrollTop = savedScroll;
}
function openDetail(id) {
	const i = visible.findIndex((p) => p.id === id);
	const p = visible[i];
	if (!p) return;
	if (current === null) savedScroll = $("#list").scrollTop;
	current = id;
	$("aside").hidden = false;
	$("main").classList.add("split");
	$("#position").textContent = `${i + 1} / ${visible.length}`;
	$("#prev").disabled = !i;
	$("#next").disabled = i === visible.length - 1;
	$("#prev").onclick = () => openDetail(visible[i - 1].id);
	$("#next").onclick = () => openDetail(visible[i + 1].id);
	all("#rows tr").forEach((tr) => {
		const active = +tr.dataset.id === id;
		tr.classList.toggle("active", active);
		tr.querySelector("button").setAttribute("aria-expanded", active);
		if (active) tr.scrollIntoView({ block: "nearest" });
	});
	const body = $("#details");
	body.replaceChildren(el("h2", p.title));
	if (p.authors?.length) body.append(el("p", p.authors.join(", "), "byline"));
	const citation = Object.entries(p.citations)[0];
	const pub = el(
		"p",
		venue(p) + (citation ? ` · ${citation[1]} 次引用` : ""),
		"byline",
	);
	if (citation) pub.title = "引用数来源：" + sourceName(citation[0]);
	body.append(pub);
	const tags = el("div", null, "tags");
	if (p.ccf) tags.append(rank(p, true));
	if (p.focus) tags.append(el("span", p.focus, "focusTag"));
	appendStatus(tags, p);
	if (p.saved) tags.append(el("span", "已收藏", "saved"));
	const pick = el("button", "");
	pick.id = "pick";
	pick.onclick = () => toggle(p.id, !selected.has(p.id));
	tags.append(pick);
	body.append(tags);
	if (p.relevance) body.append(el("h3", "相关性"), el("p", p.relevance));
	const links = el("div", null, "links");
	const read = el("button", null, "primary");
	read.append(icon("book-open"), "阅读原文");
	read.onclick = () => openReader(p);
	links.append(read);
	for (const a of [
		link(doiURL(p), "DOI: " + p.doi),
		link(urlFor(p), "论文页"),
		link(p.pdf_url, "原始链接"),
	])
		if (a) links.append(a);
	body.append(links, el("h3", "摘要"), el("p", p.abstract || "暂无摘要"));
	const counts = Object.entries(p.citations).map(
		([k, v]) => `${sourceName(k)} · ${v} 次引用`,
	);
	body.append(
		el("h3", "数据来源"),
		el("p", p.providers.map(sourceName).join("、")),
	);
	if (counts.length) body.append(el("p", counts.join("\n"), "byline"));
	body.scrollTop = 0;
	updateSelection();
}
function openReader(p, page) {
	openDocument(
		{
			uid: `s:${data.run}:${data.batch}:${p.id}`,
			title: p.title,
			zotero: p.zotero_key,
		},
		page,
	);
}
$("#close").onclick = closeDetail;
document.addEventListener("keydown", (e) => {
	if (e.key === "Escape" && current && !dialog.open && !$("#searchView").hidden)
		closeDetail();
});

$("#cancel").onclick = () => dialog.close();
dialog.oncancel = (e) => {
	if (saving) e.preventDefault();
};
let preferredFolder = "",
	loading = false;
const snapshots = new Map();
const folder = $("#destination"),
	folderName = $("#folderName");
function destination() {
	return {
		key: folder.value,
		name: folderName.hidden ? "" : folderName.value.trim(),
	};
}
function updateDestination() {
	const target = destination();
	const prefix = target.key
		? folder.selectedOptions[0].textContent
		: "我的文库";
	$("#targetPath").textContent = target.name
		? `${prefix} / ${target.name}`
		: "";
	$("#apply").disabled = folderName.hidden ? !target.key : !target.name;
}
function newFolder(enable) {
	folderName.hidden = !enable;
	folder.options[0].text = enable ? "我的文库（根目录）" : "请选择 Zotero 分类";
	$("#addFolder span").textContent = enable ? "使用已有分类" : "新建分类";
	if (enable) folderName.focus();
	updateDestination();
}
$("#addFolder").onclick = () => newFolder(folderName.hidden);
folder.onchange = updateDestination;
folderName.oninput = updateDestination;
$("#save").onclick = async () => {
	if (saving || loading || !selected.size) return;
	const ids = [...selected];
	const selection = { run: data.run, batch: data.batch, ids };
	const rows = data.papers.filter((p) => selected.has(p.id));
	$("#preview").replaceChildren(
		...rows.map((p) => el("div", `#${p.id}  ${p.title}`)),
	);
	$("#dialogTitle").textContent = `保存 ${ids.length} 篇到 Zotero`;
	$("#apply").hidden = false;
	$("#apply").disabled = true;
	$("#cancel").textContent = "取消";
	$("#targetPath").textContent = "";
	folderName.value = "";
	folderName.hidden = true;
	folder.replaceChildren(new Option("正在读取分类…", ""));
	$("#addFolder").disabled = folder.disabled = true;
	$("#note").textContent = "只保存书目信息和摘要。已有条目会加入所选分类。";
	dialog.showModal();
	try {
		const options = await api("/collections", {});
		if (!dialog.open) return;
		folder.replaceChildren(
			new Option("请选择 Zotero 分类", ""),
			...options.map((o) => new Option("我的文库 / " + o.path, o.key)),
		);
		if (options.some((o) => o.key === preferredFolder))
			folder.value = preferredFolder;
		$("#addFolder").disabled = folder.disabled = false;
		newFolder(!options.length);
	} catch (error) {
		folder.options[0].text = "无法读取 Zotero 分类";
		$("#note").textContent = error.message;
		return;
	}
	$("#apply").onclick = async () => {
		if (saving) return;
		const target = destination();
		const body = { ...selection, destination: target };
		saving = true;
		all("#confirm button,#confirm select,#confirm input").forEach(
			(b) => (b.disabled = true),
		);
		$("#note").textContent =
			"正在保存。如 Zotero 弹出授权窗口，请在桌面端确认。";
		try {
			const preview = await api("/preview", body);
			const result = await api("/save", { ...body, token: preview.token });
			catalog.loaded = false;
			const failed = [];
			for (const [id, status] of Object.entries(result)) {
				if (["imported", "exists", "already_saved"].includes(status))
					selected.delete(+id);
				else failed.push(`#${id} ${status}`);
			}
			if (failed.length) $("#note").textContent = failed.join("；");
			else {
				preferredFolder = target.name ? "" : target.key;
				dialog.close();
				notice(
					`已保存 ${ids.length} 篇到 ${target.name || folder.selectedOptions[0].textContent}`,
				);
			}
		} catch (error) {
			$("#note").textContent = error.message;
		} finally {
			saving = false;
			$("#apply").hidden = true;
			$("#cancel").textContent = "关闭";
			all("#confirm button,#confirm select,#confirm input").forEach(
				(b) => (b.disabled = false),
			);
			await load(selection.run);
			for (const p of data.papers) {
				const t = tabsById.get(`s:${data.run}:${data.batch}:${p.id}`);
				if (t && p.zotero_key) t.zotero = p.zotero_key;
			}
		}
	};
};

function remember() {
	if (!data) return;
	snapshots.set(data.run, {
		batch: data.batch,
		ids: [...selected],
		tab,
		sort,
		direction,
		query: $("#query").value,
		rank: $("#rank").value,
		scroll: current ? savedScroll : $("#list").scrollTop,
	});
}
async function load(runId) {
	if (loading) return;
	loading = true;
	$("#history").disabled = $("#reload").disabled = true;
	try {
		const response = await api("/runs");
		const runs = response.runs;
		const run =
			runs.find((r) => r.run === runId) ||
			runs.find((r) => r.run === response.active) ||
			runs[0];
		$("#noRuns").hidden = !!run;
		$("#results").hidden = !run;
		if (!run) return;
		const next = await api("/papers?run=" + encodeURIComponent(run.run));
		remember();
		if (current) closeDetail();
		data = next;
		searchMarkFilter.value = "";
		await syncMarks();
		const snap = snapshots.get(data.run);
		const state = snap?.batch === data.batch ? snap : {};
		tab =
			!data.split_background && state.tab === "background"
				? "all"
				: state.tab || "all";
		sort = state.sort || "";
		direction = state.direction || 1;
		$("#query").value = state.query || "";
		$("#rank").value = state.rank || "";
		selected.clear();
		for (const id of state.ids || [])
			if (data.papers.some((p) => p.id === id)) selected.add(id);
		$("#history").replaceChildren(
			...runs.map(
				(entry, i) =>
					new Option(
						`${runs.length - i}. ${entry.label} · ${entry.created.slice(0, 16).replace("T", " ")}`,
						entry.run,
					),
			),
		);
		$("#history").value = run.run;
		$("#history").title = run.label + " · " + run.run;
		$("#topic").textContent = data.screened ? "" : "尚未初筛";
		$("#total").textContent = `${data.papers.length} 篇`;
		$("#partial").hidden = !data.partial;
		$("#partial").title = "部分来源未完成检索或达到返回上限";
		draw();
		$("#list").scrollTop = state.scroll || 0;
	} catch (error) {
		if (data) $("#history").value = data.run;
		notice(error.message);
	} finally {
		loading = false;
		$("#history").disabled = $("#reload").disabled = false;
		if (data) updateSelection();
	}
}
$("#history").onchange = () => load($("#history").value);
$("#reload").onclick = () => load(data?.run);
$("#stop").onclick = () => $("#stopDialog").showModal();
$("#stay").onclick = () => $("#stopDialog").close();
function disconnected() {
	clearInterval(heartbeat);
	$("body").replaceChildren(
		el("h2", "面板服务已停止"),
		el(
			"p",
			"记录已保存在当前工作区。回到对话中说「打开上次的论文清单」即可重新查看。",
		),
	);
	document.body.classList.add("stopped");
}
$("#stopNow").onclick = async () => {
	try {
		await api("/stop", {});
		disconnected();
	} catch (error) {
		$("#stopDialog").close();
		notice(error.message);
	}
};
let misses = 0;
const heartbeat = setInterval(async () => {
	try {
		await api("/alive", {});
		misses = 0;
	} catch {
		if (++misses >= 2) disconnected();
	}
}, 30000);
$("#tryRuns").onclick = () => load();
