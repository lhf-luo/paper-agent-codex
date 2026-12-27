"use strict";
const markLabels = { unread: "未读", reading: "阅读中", completed: "已读完" };
let marks = {},
	markQueue = Promise.resolve(),
	marksAvailable = false;
const markId = (uid) => (uid?.startsWith("z:") ? uid.slice(0, 10) : uid);
const libraryId = (p) => (p.uid?.startsWith("s:") ? p.uid : "z:" + p.key);
const searchId = (p) => `s:${data.run}:${data.batch}:${p.id}`;

function markFilter(container, label, apply) {
	const control = el("label", null, "markFilter");
	const select = el("select");
	select.setAttribute("aria-label", label);
	select.add(new Option("全部状态", ""));
	for (const [key, text] of Object.entries(markLabels))
		select.add(new Option(text, key));
	select.add(new Option("有笔记", "notes"));
	select.onchange = apply;
	control.append(select, icon("chevron-down"));
	$(container).append(control);
	$(container).hidden = true;
	return select;
}
const libMarkFilter = markFilter(
	"#libraryMarkFilter",
	"按阅读状态筛选文库",
	() => {
		closeBook();
		renderBooks();
	},
);
const searchMarkFilter = markFilter(
	"#searchMarkFilter",
	"按阅读状态筛选清单",
	() => refresh(),
);

function matchesMark(id, filter) {
	if (!marksAvailable || !filter.value) return true;
	return filter.value === "notes"
		? !!marks[id]?.note
		: marks[id]?.mark === filter.value;
}
function markControl(id) {
	const row = marks[id];
	const wrap = el("div", null, "readingMark");
	if (!row || !marksAvailable) return wrap;
	if (row.note) {
		const note = el("a", null, "noteLink");
		note.href = row.note;
		note.title = "在 Obsidian 打开笔记";
		note.setAttribute("aria-label", note.title);
		note.append(icon("book-marked"));
		wrap.append(note);
	}
	const label = el("label", null, "markChoice " + row.mark);
	const select = el("select");
	select.title = "修改阅读状态";
	select.setAttribute("aria-label", select.title);
	for (const [key, text] of Object.entries(markLabels))
		select.add(new Option(text, key));
	select.value = row.mark;
	select.onchange = () => {
		select.disabled = true;
		syncMarks(select.value, id);
	};
	label.append(select, icon("chevron-down"));
	wrap.append(label);
	for (const event of ["click", "dblclick"])
		wrap.addEventListener(event, (e) => e.stopPropagation());
	return wrap;
}
function showActiveMark() {
	const bar = $("#activeMark");
	bar.hidden = !active || !tabsById.get(active)?.rendered || !marksAvailable;
	bar.replaceChildren();
	if (!bar.hidden) bar.append(markControl(markId(active)));
}
function syncMarks(action = "list", uid) {
	markQueue = markQueue.then(async () => {
		try {
			const next = await api("/marks", { action, uid });
			marks = next;
			marksAvailable = true;
		} catch {
			marksAvailable = false;
			if (action !== "list") notice("阅读标记未保存，请检查笔记仓库。");
		}
		$("#libraryMarkFilter").hidden = $("#searchMarkFilter").hidden =
			!marksAvailable;
		showActiveMark();
		if (!active && view === "library" && catalog.loaded) {
			renderBooks(true);
			if (
				catalog.selected &&
				!matchesMark(libraryId(catalog.selected), libMarkFilter)
			)
				closeBook();
		}
		if (!active && view === "search" && data && !loading) draw();
	});
	return markQueue;
}
