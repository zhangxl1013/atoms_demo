/* Atoms Demo frontend: SSE timeline, preview tabs, history, versions, iteration. */
"use strict";

const $ = (id) => document.getElementById(id);
const STAGE_META = {
  analysis: { label: "需求分析", desc: "分析师正在理解你的需求" },
  plan: { label: "方案设计", desc: "架构师正在设计页面与数据模型" },
  code: { label: "编码实现", desc: "开发者正在编写代码" },
};
const STATUS_TEXT = {
  start: "进行中…", done: "完成", error: "失败", artifact: "已产出",
};

const state = {
  current: null,       // 当前展示的记录（完整）
  generating: false,
  lastPrompt: "",
  lastParentId: null,
  controller: null,    // 在途生成请求的 AbortController（规范 4.2 提交防重 + 可中止）
  history: { page: 1, pageSize: 20, total: 0 },  // 历史分页状态
};

const PROMPT_MAX = 2000;

/* 输入长度限制：maxlength 兜底硬截断 + 实时字数统计（接近/达到上限变色提示） */
function bindCharCount(inputId, countId) {
  const input = $(inputId);
  const count = $(countId);
  const update = () => {
    const len = input.value.length;
    count.textContent = `${len} / ${PROMPT_MAX}`;
    count.classList.toggle("near", len >= PROMPT_MAX * 0.9 && len < PROMPT_MAX);
    count.classList.toggle("full", len >= PROMPT_MAX);
  };
  input.addEventListener("input", update);
  update();
  return update;
}

/* ---------------- 时间线 ---------------- */

function buildTimeline() {
  const box = $("stages");
  box.innerHTML = "";
  for (const [key, meta] of Object.entries(STAGE_META)) {
    const el = document.createElement("div");
    el.className = "stage";
    el.id = `stage-${key}`;
    el.innerHTML = `
      <div class="rail"><div class="dot"></div><div class="line"></div></div>
      <div class="body">
        <div class="name">${meta.label}</div>
        <div class="status" data-s>等待中</div>
        <div class="artifact" data-a style="display:none"></div>
      </div>`;
    box.appendChild(el);
  }
}

function setStage(stage, kind, data) {
  const el = $(`stage-${stage}`);
  if (!el) return;
  if (kind === "start") {
    el.className = "stage running";
    el.querySelector("[data-s]").textContent = STATUS_TEXT.start;
  } else if (kind === "done") {
    el.className = "stage done";
    el.querySelector("[data-s]").textContent = STATUS_TEXT.done;
  } else if (kind === "error") {
    el.className = "stage error";
    el.querySelector("[data-s]").textContent = `${STATUS_TEXT.error}: ${data || ""}`;
  } else if (kind === "artifact") {
    const a = el.querySelector("[data-a]");
    a.style.display = "block";
    a.innerHTML = renderArtifact(stage, data);
  }
}

function renderArtifact(stage, data) {
  if (!data) return "";
  if (stage === "analysis") {
    let html = `<b>${esc(data.title || "")}</b>`;
    if (data.changeSummary) html += `<div class="meta">本次变化：${esc(data.changeSummary)}</div>`;
    html += `<ul>${(data.features || []).map((f) => `<li>${esc(f)}</li>`).join("")}</ul>`;
    return html;
  }
  if (stage === "plan") {
    let html = `<ul>${(data.pages || []).map((p) => `<li>页面：${esc(p.name)} — ${esc(p.description || "")}</li>`).join("")}</ul>`;
    html += `<ul>${(data.storageKeys || []).map((s) => `<li>数据键 <b>${esc(s.key)}</b> ← ${esc(s.entity)} (${esc(s.structure || "")})</li>`).join("")}</ul>`;
    if (data.designNotes) html += `<div class="meta">${esc(data.designNotes)}</div>`;
    return html;
  }
  return esc(String(data));
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ---------------- 生成主流程（SSE 流式读取） ---------------- */

async function generate(prompt, parentId = null) {
  // 在途请求中止（静默）：用户主动发起新生成时放弃旧流（规范 4.2）
  if (state.controller) {
    try { state.controller.abort(); } catch (e) { /* already aborted */ }
    state.controller = null;
  }
  if (state.generating) return;
  state.generating = true;
  state.lastPrompt = prompt;
  state.lastParentId = parentId;

  const controller = new AbortController();
  state.controller = controller;

  $("generateBtn").disabled = true;
  $("retryBtn").style.display = "none";
  $("hint").textContent = "";
  $("timeline").classList.add("active");
  buildTimeline();

  try {
    const resp = await fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, parentId: parentId || undefined }),
      signal: controller.signal,
    });
    if (resp.status === 400) {
      const err = await resp.json();
      showHint(err.detail || "需求不能为空");
      return;
    }
    if (!resp.ok || !resp.body) {
      showHint(`服务异常 (${resp.status})`);
      return;
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    let finalRecord = null;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) !== -1) {
        const block = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 2);
        if (!block) continue;
        const line = block.split("\n").find((l) => l.startsWith("data:"));
        if (!line) continue;
        let ev;
        try { ev = JSON.parse(line.slice(5).trim()); } catch { continue; }
        if (ev.type === "start" || ev.type === "done" || ev.type === "error") {
          setStage(ev.stage, ev.type, ev.error);
        } else if (ev.type === "artifact") {
          setStage(ev.stage, "artifact", ev.data);
        } else if (ev.type === "final") {
          finalRecord = ev.record;
        } else if (ev.type === "fatal") {
          showHint(`阶段 ${ev.stage} 失败：${ev.error}`);
        }
      }
    }
    if (finalRecord) {
      await loadHistory(1);  // 新生成总在最前，回第一页
      showRecord(finalRecord);
    } else {
      $("retryBtn").style.display = "";
    }
  } catch (e) {
    // 主动中止静默（规范 4.2：取消错误不弹提示）；其余网络错误才提示
    if (e.name !== "AbortError") {
      showHint(`网络错误: ${e.message}`);
      $("retryBtn").style.display = "";
    }
  } finally {
    if (state.controller === controller) state.controller = null;
    state.generating = false;
    $("generateBtn").disabled = false;
  }
}

function showHint(msg) { $("hint").textContent = msg; }

/* ---------------- 记录展示：预览 / 源码 / 过程 ---------------- */

async function showRecord(rec, { keepTimeline = true } = {}) {
  state.current = rec;
  if (!keepTimeline) $("timeline").classList.remove("active");

  const title = $("previewTitle");
  title.innerHTML = `${esc(rec.title)}<small>${esc(rec.prompt.slice(0, 40))}</small>`;
  $("placeholder").style.display = "none";
  $("openNewBtn").style.display = "";
  $("downloadBtn").style.display = "";
  $("iterateBar").classList.add("active");

  switchTab("preview");
  const frame = $("previewFrame");
  frame.style.display = "block";
  frame.srcdoc = rec.html;
  $("sourceView").textContent = rec.html;

  renderVersions(rec.uuid);
  markActiveHistoryItem(rec.uuid);
}

function switchTab(tab) {
  const map = { preview: "previewFrame", source: "sourceView" };
  for (const id of ["tabPreview", "tabSource", "tabProcess"]) $(id).classList.remove("on");
  $(`tab${tab[0].toUpperCase()}${tab.slice(1)}`).classList.add("on");
  $("previewFrame").style.display = tab === "preview" ? "block" : "none";
  $("sourceView").style.display = tab === "source" ? "block" : "none";
  if (tab === "preview") $("placeholder").style.display = state.current ? "none" : "flex";
  else $("placeholder").style.display = "none";
  if (tab === "process") openProcessDialog();
}

/* ---------------- 历史面板 ---------------- */

async function loadHistory(page) {
  const h = state.history;
  if (typeof page === "number") h.page = page;
  // 分页参数：数据多时按页拉取；首页且无分页数据时全量兼容
  const resp = await fetch(`/api/apps?page=${h.page}&pageSize=${h.pageSize}`);
  const data = await resp.json();
  const items = data.items || data;  // 兼容无分页形态（旧响应/错误兜底）
  h.total = data.total ?? items.length;
  const list = $("historyList");
  list.innerHTML = "";
  $("examples").classList.toggle("hidden", h.total > 0);
  if (!items.length) {
    list.innerHTML = h.total === 0
      ? `<div class="empty">还没有生成过应用。<br>在上方输入需求（或点击示例）开始第一次生成。</div>`
      : `<div class="empty">本页没有记录。</div>`;
    renderHistoryPager();
    return;
  }
  for (const it of items) {
    const el = document.createElement("div");
    el.className = "history-item";
    el.dataset.uuid = it.uuid;
    const d = new Date(it.created_at * 1000);
    const t = `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    el.innerHTML = `
      <div class="t">${esc(it.title)}</div>
      <div class="p">${esc(it.prompt)}</div>
      <div class="row">
        <time>${t}${it.parent_id ? " · 迭代" : ""}</time>
        <div class="ops">
          <button data-op="open">打开</button>
          <button data-op="new">↗</button>
          <button data-op="dl">⤓</button>
          <button data-op="del" class="del">删除</button>
        </div>
      </div>`;
    el.addEventListener("click", (e) => {
      const op = e.target.dataset?.op;
      if (op === "new") { window.open(`/app/${it.uuid}`, "_blank"); e.stopPropagation(); return; }
      if (op === "dl") { location.href = `/api/apps/${it.uuid}/download`; e.stopPropagation(); return; }
      if (op === "del") { e.stopPropagation(); confirmDelete(it); return; }
      openRecord(it.uuid);
    });
    list.appendChild(el);
  }
  renderHistoryPager();
}

function renderHistoryPager() {
  const h = state.history;
  const pages = Math.ceil(h.total / h.pageSize) || 0;
  const pager = $("historyPager");
  if (!pager) return;
  // 数据不足一页不显示分页（规范 4.3：避免「看不到分页」困惑）
  if (pages <= 1) { pager.innerHTML = ""; return; }
  const btns = [];
  btns.push(`<button ${h.page === 1 ? "disabled" : ""} data-pg="${h.page - 1}">‹ 上一页</button>`);
  for (let p = 1; p <= pages; p++) {
    if (pages > 7 && p > 2 && p < pages - 1 && Math.abs(p - h.page) > 1) {
      if (btns[btns.length - 1] !== "<span class=dot>…</span>") btns.push(`<span class="dot">…</span>`);
      continue;
    }
    btns.push(`<button class="${p === h.page ? "on" : ""}" data-pg="${p}">${p}</button>`);
  }
  btns.push(`<button ${h.page === pages ? "disabled" : ""} data-pg="${h.page + 1}">下一页 ›</button>`);
  pager.innerHTML = `<span class="info">${h.total} 条</span>` + btns.join("");
  pager.querySelectorAll("button[data-pg]").forEach((b) => {
    b.addEventListener("click", () => loadHistory(parseInt(b.dataset.pg, 10)));
  });
}

function markActiveHistoryItem(uuid) {
  document.querySelectorAll(".history-item").forEach((el) => {
    el.classList.toggle("active-item", el.dataset.uuid === uuid);
  });
}

async function openRecord(uuid) {
  const resp = await fetch(`/api/apps/${uuid}`);
  if (!resp.ok) return;
  const rec = await resp.json();
  showRecord(rec, { keepTimeline: false });
}

function confirmDelete(it) {
  if (!confirm(`确认删除「${it.title}」？删除后不可恢复。`)) return;
  fetch(`/api/apps/${it.uuid}`, { method: "DELETE" }).then(() => {
    // 删除后若当前页被删空且不是第一页，回退一页
    const h = state.history;
    const maxPage = Math.max(1, Math.ceil((h.total - 1) / h.pageSize));
    loadHistory(Math.min(h.page, maxPage));
  });
}

/* ---------------- 版本链 ---------------- */

async function renderVersions(uuid) {
  const box = $("versions");
  const resp = await fetch(`/api/apps/${uuid}/versions`);
  if (!resp.ok) { box.innerHTML = ""; return; }
  const versions = await resp.json();
  if (versions.length <= 1) { box.innerHTML = ""; return; }
  box.innerHTML = "";
  versions.forEach((v, i) => {
    const chip = document.createElement("span");
    chip.className = "ver-chip" + (v.is_current ? " on" : "");
    chip.textContent = `v${i + 1}`;
    chip.title = v.title;
    chip.addEventListener("click", () => openRecord(v.uuid));
    box.appendChild(chip);
  });
}

/* ---------------- 过程产物回溯 ---------------- */

function openProcessDialog() {
  if (!state.current) return;
  const rec = state.current;
  const c = $("processContent");
  const a = rec.analysis || {};
  const p = rec.plan || {};
  c.innerHTML = `
    <h4>📋 需求分析（分析师产物）</h4>
    <div class="kv">
      <span class="k">应用标题</span><span>${esc(a.title || rec.title)}</span>
      <span class="k">功能清单</span><span>${(a.features || []).map(esc).join("；")}</span>
      ${a.changeSummary ? `<span class="k">本次变化</span><span>${esc(a.changeSummary)}</span>` : ""}
      <span class="k">数据实体</span><span>${(a.dataEntities || []).map((d) => esc(d.name) + (d.fields ? `(${d.fields.map(esc).join(", ")})` : "")).join("；")}</span>
    </div>
    <h4>📐 设计方案（架构师产物）</h4>
    <div class="kv">
      <span class="k">页面结构</span><span>${(p.pages || []).map((pg) => esc(pg.name)).join("；")}</span>
      <span class="k">存储键</span><span>${(p.storageKeys || []).map((s) => `${esc(s.key)} ← ${esc(s.entity)}`).join("；")}</span>
      <span class="k">交互流程</span><span>${(p.interactions || []).map((i) => esc(i.action)).join("；")}</span>
      ${p.designNotes ? `<span class="k">视觉要点</span><span>${esc(p.designNotes)}</span>` : ""}
    </div>
    <h4>💾 存储适配层</h4>
    <div>应用数据经 <code>__appStore</code> 持久化到 localStorage；同版本链共享键前缀，迭代后数据延续。</div>`;
  $("processDialog").classList.add("active");
}

/* ---------------- 事件绑定 ---------------- */

$("generateBtn").addEventListener("click", () => {
  const prompt = $("promptInput").value.trim();
  if (!prompt) { showHint("需求描述不能为空"); return; }
  if (prompt.length > PROMPT_MAX) { showHint(`需求描述过长（上限 ${PROMPT_MAX} 字）`); return; }
  generate(prompt);
});

$("retryBtn").addEventListener("click", () => {
  if (state.lastPrompt) generate(state.lastPrompt, state.lastParentId);
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    $("promptInput").value = chip.dataset.prompt;
    updatePromptCount();
    $("promptInput").focus();
  });
});

$("tabPreview").addEventListener("click", () => switchTab("preview"));
$("tabSource").addEventListener("click", () => switchTab("source"));
$("tabProcess").addEventListener("click", () => switchTab("process"));
$("closeProcess").addEventListener("click", () => {
  $("processDialog").classList.remove("active");
  switchTab("preview");
});
$("processDialog").addEventListener("click", (e) => {
  if (e.target === $("processDialog")) {
    $("processDialog").classList.remove("active");
    switchTab("preview");
  }
});

$("openNewBtn").addEventListener("click", () => {
  if (state.current) window.open(`/app/${state.current.uuid}`, "_blank");
});
$("downloadBtn").addEventListener("click", () => {
  if (state.current) location.href = `/api/apps/${state.current.uuid}/download`;
});

$("iterateBtn").addEventListener("click", () => {
  const feedback = $("iterateInput").value.trim();
  if (!feedback) { showHint("请输入修改反馈"); return; }
  if (feedback.length > PROMPT_MAX) { showHint(`修改反馈过长（上限 ${PROMPT_MAX} 字）`); return; }
  if (!state.current) return;
  generate(feedback, state.current.uuid);
});

/* ---------------- 初始化 ---------------- */

const updatePromptCount = bindCharCount("promptInput", "promptCount");
bindCharCount("iterateInput", "iterateCount");
buildTimeline();
loadHistory();
