"use strict";
const compactLibrary = matchMedia("(max-width: 810px)");
const catalog = {
	folder: "all",
	papers: [],
	folders: [],
	loaded: false,
	collapsed: new Set(),
	sort: "added",
	direction: -1,
	selected: null,
	pdfOnly: false,
	limit: 100,
};
const specialFolders = [
	["all", "我的文库", "library-big"],
	["recent", "最近阅读", "clock-3"],
	["unfiled", "未分类条目", "inbox"],
];

function folderVisibility(open) {
	$("#folders").hidden = !open;
	$("#shade").hidden = !open || !compactLibrary.matches;
	$("#foldersBtn").setAttribute("aria-expanded", open);
}
compactLibrary.onchange = () => folderVisibility(!compactLibrary.matches);
folderVisibility(!compactLibrary.matches);
$("#foldersBtn").onclick = () => folderVisibility($("#folders").hidden);
$("#shade").onclick = () => folderVisibility(false);

function selectFolder(key) {
	catalog.folder = key;
	catalog.sort = key === "recent" ? "recent" : "added";
	catalog.direction = -1;
	catalog.limit = 100;
	$("#libQuery").value = "";
	if (compactLibrary.matches) folderVisibility(false);
	closeBook();
	renderFolders();
	renderBooks();
	persist();
}
function renderFolders() {
	const container = $("#folders");
	container.replaceChildren();
	const children = new Map();
	for (const f of catalog.folders) {
		if (!children.has(f.parent)) children.set(f.parent, []);
		children.get(f.parent).push(f);
	}
	function add(parent, key, label, symbol, branch = false) {
		const row = el("div", null, "branch");
		const button = el("button");
		button.append(icon(symbol), el("span", label));
		button.title = label;
		button.setAttribute("aria-pressed", catalog.folder === key);
		button.onclick = () => selectFolder(key);
		if (branch) {
			const expanded = !catalog.collapsed.has(key);
			const arrow = el("button", null, "disclosure");
			arrow.append(icon(expanded ? "chevron-down" : "chevron-right"));
			arrow.title = (expanded ? "折叠 " : "展开 ") + label;
			arrow.setAttribute("aria-expanded", expanded);
			arrow.onclick = () => {
				if (expanded) catalog.collapsed.add(key);
				else catalog.collapsed.delete(key);
				renderFolders();
			};
			row.append(arrow);
		}
		row.append(button);
		parent.append(row);
	}
	for (const args of specialFolders) add(container, ...args);
	container.append(el("div", "分类", "treeHeading"));
	function tree(parent, key) {
		const list = children.get(key) || [];
		list.sort((a, b) => a.name.localeCompare(b.name, "zh-CN"));
		for (const f of list) {
			add(
				parent,
				f.key,
				f.name,
				f.key === catalog.folder ? "folder-open" : "folder",
				children.has(f.key),
			);
			if (children.has(f.key) && !catalog.collapsed.has(f.key)) {
				const nested = el("div", null, "nested");
				parent.append(nested);
				tree(nested, f.key);
			}
		}
	}
	tree(container, "");
}

function openBook(p, attachment) {
	if (p.uid?.startsWith("s:")) return openDocument(p);
	if (!attachment && p.pdfs.length !== 1) return inspectBook(p);
	const key = attachment || p.pdfs[0].key;
	const existing = [...tabsById.values()].find(
		(t) => t.zotero === p.key && p.pdfs.length === 1,
	);
	openDocument(existing || { uid: `z:${p.key}:${key}`, title: p.title, collection: catalog.folder });
}
function closeBook() {
	catalog.selected = null;
	$("#libDetail").hidden = true;
	$("#books .picked")?.classList.remove("picked");
}
function inspectBook(p) {
	closeBook();
	catalog.selected = p;
	const row = [...$("#books").children].find((el) => el.dataset.key === p.key);
	row?.classList.add("picked");
	const box = $("#libDetail");
	box.hidden = false;
	const close = el("button", null, "dismiss");
	close.title = "关闭详情";
	close.append(icon("x"));
	close.onclick = closeBook;
	box.replaceChildren(close, el("h2", p.title));
	if (p.authors.length) box.append(el("p", p.authors.join(", "), "byline"));
	const meta = el("div", null, "libMeta");
	if (venue(p)) meta.append(el("span", venue(p)));
	if (p.ccf) meta.append(rank(p, true));
	box.append(meta);
	if (p.uid?.startsWith("s:")) {
		const jump = el("button", "继续阅读", "primary");
		jump.onclick = () => openBook(p);
		box.append(jump);
		return;
	}
	const actions = el("div", null, "libActions");
	for (const file of p.pdfs) {
		const btn = el("button", null, "primary");
		btn.append(
			icon("book-open"),
			el("span", p.pdfs.length > 1 ? file.name : "阅读原文"),
		);
		btn.title = file.name;
		btn.onclick = () => openBook(p, file.key);
		actions.append(btn);
	}
	if (!p.pdfs.length)
		actions.append(
			el("p", "暂无 PDF，请在 Zotero 中添加附件后刷新。", "byline"),
		);
	const doi = link(doiURL(p), p.doi);
	if (doi) actions.append(doi);
	box.append(actions);
	api("/detail", { key: p.key })
		.then((d) => {
			if (catalog.selected !== p) return;
			const site = link(d.url, "论文页");
			if (site && !doi) actions.append(site);
			if (d.tags?.length) box.append(el("p", d.tags.join(" · "), "byline"));
			box.append(el("h3", "摘要"), el("p", d.abstract || "暂无摘要"));
		})
		.catch(() => {
			if (catalog.selected === p)
				box.append(el("p", "详情暂不可用，请刷新文库。"));
		});
	box.scrollTop = 0;
}

function renderBooks(more = false) {
	const list = $("#books");
	const folder = catalog.folder;
	let rows = catalog.papers;
	const label =
		specialFolders.find((f) => f[0] === folder)?.[1] ||
		catalog.folders.find((f) => f.key === folder)?.name;
	$("#shelfTitle").textContent = label || "我的文库";
	if (folder === "recent") {
		rows = recent
			.map((t) => {
				if (t.uid.startsWith("s:"))
					return {
						...t,
						key: t.uid,
						authors: [],
						pdfs: [{ key: t.uid }],
						venue: "检索记录",
					};
				const [, key, file] = t.uid.split(":");
				const item = catalog.papers.find((p) => p.key === key);
				return (
					item && { ...item, pdfs: item.pdfs.filter((p) => p.key === file) }
				);
			})
			.filter(Boolean);
	} else if (folder === "unfiled")
		rows = rows.filter((p) => !p.collections.length);
	else if (folder !== "all")
		rows = rows.filter((p) => p.collections.includes(folder));
	const q = $("#libQuery").value.trim().toLowerCase();
	rows = rows.filter(
		(p) =>
			matchesMark(libraryId(p), libMarkFilter) &&
			(!catalog.pdfOnly || p.pdfs.length) &&
			(!q ||
				[p.title, p.doi, p.venue, p.year, ...p.authors]
					.join(" ")
					.toLowerCase()
					.includes(q)),
	);
	if (catalog.sort !== "recent")
		rows.sort((a, b) => {
			const x = a[catalog.sort],
				y = b[catalog.sort];
			if (!x || !y) return Number(!x) - Number(!y);
			return (
				catalog.direction *
				String(x).localeCompare(String(y), "zh-CN", { numeric: true })
			);
		});
	$("#libCount").textContent = `${rows.length} 篇`;
	const head = $("#libHead");
	head.replaceChildren();
	for (const [field, name] of [
		["title", "标题"],
		["authors", "作者"],
		["year", "年份"],
		["venue", "期刊 / 会议"],
		["ccf", "CCF"],
	]) {
		const b = el("button", name, "col-" + field);
		if (catalog.sort === field)
			b.append(icon(catalog.direction > 0 ? "arrow-up" : "arrow-down"));
		b.onclick = () => {
			catalog.direction = catalog.sort === field ? -catalog.direction : 1;
			catalog.sort = field;
			renderBooks();
		};
		head.append(b);
	}
	const scroll = more ? list.scrollTop : 0;
	list.replaceChildren();
	if (!rows.length)
		list.append(
			el(
				"div",
				q || catalog.pdfOnly
					? "没有匹配的论文"
					: folder === "recent"
						? "暂无阅读记录"
						: "暂无条目",
				"libEmpty",
			),
		);
	for (const p of rows.slice(0, catalog.limit)) {
		const row = el("div", null, "bookRow");
		row.dataset.key = p.key;
		row.classList.toggle("picked", p === catalog.selected);
		const first = el("div", null, "col-title");
		const file = el("button", null, p.pdfs.length ? "pdfIcon" : "noPdf");
		file.append(icon(p.pdfs.length ? "file-text" : "file"));
		file.title = p.pdfs.length ? "打开 PDF" : "暂无 PDF，查看条目";
		file.setAttribute("aria-label", file.title + " · " + p.title);
		file.onclick = (e) => {
			e.stopPropagation();
			openBook(p);
		};
		const title = el("button", null, "libTitle");
		title.append(
			el("span", p.title),
			el(
				"small",
				[p.authors[0], p.year, p.venue, p.ccf && "CCF " + p.ccf]
					.filter(Boolean)
					.join(" · "),
			),
		);
		title.title = p.title;
		title.onkeydown = (e) => {
			if (e.key === "Enter") {
				e.preventDefault();
				openBook(p);
			}
		};
		first.append(file, title, markControl(libraryId(p)));
		row.append(first);
		for (const field of ["authors", "year", "venue", "ccf"]) {
			const text = field === "authors" ? p.authors.join(", ") : p[field];
			const cell = el("div", text, "col-" + field);
			cell.title = text || "";
			if (field === "ccf" && text) cell.replaceChildren(rank(p));
			row.append(cell);
		}
		row.onclick = (e) => {
			if (e.detail < 2) inspectBook(p);
		};
		row.ondblclick = () => openBook(p);
		list.append(row);
	}
	if (rows.length > catalog.limit) {
		const moreButton = el("button", "加载更多", "moreRows");
		moreButton.onclick = () => {
			catalog.limit += 100;
			renderBooks(true);
		};
		list.append(moreButton);
	}
	list.scrollTop = scroll;
}

async function refreshLibrary() {
	if ($("#syncLib").disabled) return;
	$("#syncLib").disabled = true;
	closeBook();
	$("#books").replaceChildren(el("div", "正在读取 Zotero…", "libEmpty"));
	try {
		const response = await api("/library", {});
		Object.assign(catalog, response, { loaded: true });
		await syncMarks();
		if (
			!specialFolders.some((f) => f[0] === catalog.folder) &&
			!catalog.folders.some((f) => f.key === catalog.folder)
		)
			catalog.folder = "all";
		if (catalog.folder === "recent") catalog.sort = "recent";
		renderFolders();
		renderBooks();
	} catch {
		catalog.loaded = false;
		$("#libCount").textContent = "";
		$("#folders").replaceChildren();
		$("#libHead").replaceChildren();
		const msg = el("div", null, "libEmpty");
		const retry = el("button", "重新连接");
		retry.prepend(icon("rotate-ccw"));
		retry.onclick = refreshLibrary;
		msg.append(
			icon("circle-alert"),
			el("strong", "无法连接 Zotero"),
			el("p", "请检查桌面端和本地 API 是否已开启。"),
			retry,
		);
		$("#books").replaceChildren(msg);
	} finally {
		$("#syncLib").disabled = false;
	}
}
$("#syncLib").onclick = refreshLibrary;
$("#libQuery").oninput = () => {
	if (catalog.loaded) {
		catalog.limit = 100;
		closeBook();
		renderBooks();
	}
};
$("#pdfOnly").onclick = () => {
	catalog.pdfOnly = !catalog.pdfOnly;
	$("#pdfOnly").setAttribute("aria-pressed", catalog.pdfOnly);
	if (catalog.loaded) {
		closeBook();
		renderBooks();
	}
};
document.addEventListener("keydown", (e) => {
	if (e.key === "Escape" && !$("#libraryView").hidden) {
		if (!$("#shade").hidden) folderVisibility(false);
		else closeBook();
	}
});
