import { icons } from "./icons.js";

const $ = (s) => document.querySelector(s);
const params = new URLSearchParams(location.search);
const initialPage = Number(params.get("page"));
const initialScale = params.get("scale");
const initialX = Number(params.get("x")) || 0,
	initialY = Number(params.get("y")) || 0;
for (const key of ["page", "scale", "x", "y"]) params.delete(key);
const fromLibrary = params.has("zotero");
$("#local").hidden = fromLibrary;
for (const button of document.querySelectorAll("[data-icon]")) {
	const ns = "http://www.w3.org/2000/svg";
	const svg = document.createElementNS(ns, "svg");
	for (const [k, v] of Object.entries({
		viewBox: "0 0 24 24",
		fill: "none",
		stroke: "currentColor",
		"stroke-width": 1.8,
		"stroke-linecap": "round",
		"stroke-linejoin": "round",
		"aria-hidden": "true",
	}))
		svg.setAttribute(k, v);
	for (const [type, attrs] of icons[button.dataset.icon]) {
		const node = document.createElementNS(ns, type);
		for (const [k, v] of Object.entries(attrs))
			if (k !== "key") node.setAttribute(k, v);
		svg.append(node);
	}
	if (!button.textContent) button.setAttribute("aria-label", button.title);
	button.prepend(svg);
}
window.addEventListener("message", (e) => {
	if (e.origin !== location.origin || e.source !== parent) return;
	if (e.data.title) {
		$("#title").title = $("#title").textContent = e.data.title;
	}
	if (e.data.active && pdf)
		requestAnimationFrame(() => {
			viewer.update();
			savePosition();
		});
	if (e.data.go && pdf) viewer.currentPageNumber = e.data.go;
});
$("#back").onclick = () => {
	savePosition();
	parent.postMessage("close", location.origin);
};
$("#choose").onclick = $("#local").onclick = () => $("#file").click();
$("#file").onchange = () => {
	const file = $("#file").files[0];
	if (
		file &&
		(!pdf || confirm("用这个文件替换当前论文的阅读缓存？原文件不受影响。"))
	)
		open(file);
	$("#file").value = "";
};
let toastTimer, pdf, request, saveTimer;
function notice(text) {
	clearTimeout(toastTimer);
	$("output").hidden = false;
	$("output").textContent = text;
	toastTimer = setTimeout(() => ($("output").hidden = true), 2200);
}
const lib = await import("./build/pdf.min.mjs");
lib.GlobalWorkerOptions.workerSrc = "./build/pdf.worker.min.mjs";
const { PDFViewer, EventBus, PDFLinkService, PDFFindController } = await import(
	"./web/pdf_viewer.mjs"
);
const eventBus = new EventBus();
const linkService = new PDFLinkService({ eventBus });
const findController = new PDFFindController({ eventBus, linkService });
const container = $("#container");
const viewer = new PDFViewer({
	container,
	eventBus,
	linkService,
	findController,
	annotationMode: lib.AnnotationMode.DISABLE,
	removePageBorders: true,
});
linkService.setViewer(viewer);
let startPage;
let reportedDocument;
eventBus.on("pagerendered", ({ error }) => {
	if (!error && pdf && reportedDocument !== pdf) {
		reportedDocument = pdf;
		parent.postMessage("rendered", location.origin);
	}
});
function savePosition() {
	clearTimeout(saveTimer);
	if (!pdf || !viewer.pagesCount || !container.clientHeight) return;
	const position = {
		page: viewer.currentPageNumber,
		scale: viewer.currentScaleValue,
		x:
			container.scrollLeft /
			Math.max(1, container.scrollWidth - container.clientWidth),
		y:
			container.scrollTop /
			Math.max(1, container.scrollHeight - container.clientHeight),
	};
	parent.postMessage({ position }, location.origin);
}
container.addEventListener("scroll", () => {
	clearTimeout(saveTimer);
	saveTimer = setTimeout(savePosition, 150);
});
function showPage(page) {
	$("#page").value = page;
	$("#prev").disabled = page === 1;
	$("#next").disabled = page === pdf.numPages;
	clearTimeout(saveTimer);
	saveTimer = setTimeout(savePosition, 50);
}
eventBus.on("pagesinit", () => {
	viewer.currentScaleValue = initialScale || "page-width";
	viewer.currentPageNumber = startPage;
	if (initialScale && initialPage === startPage) {
		container.scrollLeft =
			initialX * (container.scrollWidth - container.clientWidth);
		container.scrollTop =
			initialY * (container.scrollHeight - container.clientHeight);
	}
	showPage(startPage);
	savePosition();
	container.focus();
});
eventBus.on("pagechanging", ({ pageNumber }) => showPage(pageNumber));
eventBus.on("scalechanging", ({ scale }) => {
	$("#scale").textContent = Math.round(scale * 100) + "%";
	clearTimeout(saveTimer);
	saveTimer = setTimeout(savePosition, 120);
});
eventBus.on(
	"updatefindmatchescount",
	({ matchesCount: m }) =>
		($("#count").textContent = `${m.current} / ${m.total}`),
);
eventBus.on("updatefindcontrolstate", ({ state }) => {
	if (state === 1) $("#count").textContent = "无匹配";
});
window.addEventListener("pagehide", () => {
	if (saveTimer) savePosition();
});
window.addEventListener("resize", () => {
	if (pdf && viewer.currentScaleValue === "page-width")
		viewer.currentScaleValue = "page-width";
});
$("#prev").onclick = () => viewer.previousPage();
$("#next").onclick = () => viewer.nextPage();
$("#page").onchange = () => {
	const n = Number($("#page").value);
	if (Number.isInteger(n) && n >= 1 && n <= pdf.numPages)
		viewer.currentPageNumber = n;
	$("#page").value = viewer.currentPageNumber;
};
$("#page").onkeydown = (e) => {
	if (e.key === "Enter") container.focus();
};
$("#out").onclick = () => viewer.decreaseScale();
$("#in").onclick = () => viewer.increaseScale();
$("#fit").onclick = () => (viewer.currentScaleValue = "page-width");
$("#scale").onclick = () => (viewer.currentScaleValue = "1");
$("#copy").onmousedown = (e) => e.preventDefault();
$("#copy").onclick = async () => {
	const selection = window.getSelection();
	const text = selection.toString().trim();
	const page =
		text &&
		selection.anchorNode?.parentElement?.closest(".page")?.dataset.pageNumber;
	try {
		await navigator.clipboard.writeText(
			`${$("#title").textContent} · PDF 第 ${page || viewer.currentPageNumber} 页${text ? "\n" + text : ""}`,
		);
		notice(text ? "已复制原文和页码" : "已复制标题和页码");
	} catch {
		notice("无法访问剪贴板");
	}
};
function search(again = false, previous = false) {
	const query = $("#query").value;
	if (!query) $("#count").textContent = "";
	eventBus.dispatch("find", {
		source: window,
		type: again ? "again" : "",
		query,
		highlightAll: true,
		findPrevious: previous,
		caseSensitive: false,
		entireWord: false,
		matchDiacritics: false,
	});
}
$("#query").oninput = () => search();
$("#query").onkeydown = (e) => {
	if (e.key === "Enter") search(true, e.shiftKey);
};
$("#after").onclick = () => search(true);
$("#before").onclick = () => search(true, true);
$("#search").onclick = () => {
	$("#bar").hidden = false;
	$("#query").focus();
	$("#query").select();
};
$("#close").onclick = () => {
	$("#bar").hidden = true;
	eventBus.dispatch("findbarclose", { source: window });
	container.focus();
};
document.addEventListener("keydown", (e) => {
	if (e.key === "Escape") ($("#bar").hidden ? $("#back") : $("#close")).click();
	if (!pdf) return;
	if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
		e.preventDefault();
		$("#search").click();
	}
	if (
		e.target.tagName !== "INPUT" &&
		["ArrowLeft", "ArrowRight"].includes(e.key)
	) {
		e.preventDefault();
		$(e.key === "ArrowLeft" ? "#prev" : "#next").click();
	}
});
async function open(file) {
	request?.abort();
	parent.postMessage("loading", location.origin);
	const active = (request = new AbortController());
	$("#message").textContent = "正在打开原文…";
	$("#status").hidden = false;
	$("#choose").hidden = true;
	try {
		const res = await fetch(`${file ? "upload" : "open"}?${params}`, {
			method: "POST",
			body: file,
			signal: active.signal,
		});
		if (!res.ok) {
			$("#message").textContent = (await res.json()).error;
			$("#choose").hidden = fromLibrary;
			return;
		}
		const data = await res.arrayBuffer();
		const doc = await lib.getDocument({
			data,
			cMapUrl: "/reader/cmaps/",
			cMapPacked: true,
			standardFontDataUrl: "/reader/standard_fonts/",
			wasmUrl: "/reader/wasm/",
			iccUrl: "/reader/iccs/",
			isEvalSupported: false,
		}).promise;
		if (active.signal.aborted) return doc.destroy();
		if (pdf) {
			viewer.setDocument(null);
			await pdf.destroy();
		}
		pdf = doc;
		startPage = Math.max(
			1,
			Math.min(
				pdf.numPages,
				file ? 1 : initialPage || Number(res.headers.get("X-Page")) || 1,
			),
		);
		$("#total").textContent = "/ " + pdf.numPages;
		$("#status").hidden = true;
		$("nav").hidden = false;
		linkService.setDocument(pdf);
		viewer.setDocument(pdf);
	} catch (error) {
		if (active.signal.aborted) return;
		console.error(error);
		$("#message").textContent = "原文无法解析，请选择未加密的 PDF。";
		$("#choose").hidden = fromLibrary;
	}
}
open();
