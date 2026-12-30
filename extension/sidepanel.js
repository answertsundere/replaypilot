// AI Browser Copilot —— Sidepanel Workbench (shared core for Enterprise & Open Edition)
"use strict";
(() => {
  const $ = (s) => document.querySelector(s);
  const RC = window.__RUNTIME_CFG || { edition: "open", brandName: "BrowserPilot", defaultDash: "http://127.0.0.1:8765" };
  const PROFILE = window.__AGENT_PROFILE || { edition: RC.edition || "open", brandName: RC.brandName || "BrowserPilot", defaultDash: RC.defaultDash || "http://127.0.0.1:8765", modes: {}, idleText: {} };
  const MODES = PROFILE.modes || {};
  const IDLE_TEXT = PROFILE.idleText || {};
  const THEME = window.__agentTheme;
  const store = window.__SPStore;
  const { esc, el, md, renderProcNoteHtml, cleanUiPromptPrefix, parseSse } = window.__SPMarkdown;
  const { newConv, parseReadonlyDomains, sessDb, bbDb } = window.__SPStorage;
  function _syncStore() {
    if (!store) return;
    store.set({
      convId, activeRunId, busy, mode, lastNonResearchMode, safetyMode,
      followAi, aiTabId, lastEventSeq, liveBrainData, planDockData,
      turnStatusState, turnStoppedManual,
    });
  }

  const msgs = $("#msgs"), input = $("#in"), sendBtn = $("#btn-send"), statusEl = $("#status"), dot = $("#dot"), modelEl = $("#model"), ctxV = $("#ctx-v");
  const modeTrigger = $("#mode-trigger"), modeMenu = $("#mode-menu"), modeIco = $("#mode-ico"), modeLabel = $("#mode-label");
  const themeBtn = $("#btn-theme"), themePop = $("#theme-pop");
  const modelBtn = $("#model-pill"), modelPop = $("#model-pop");
  const regionChip = $("#region-chip"), regionThumb = $("#region-thumb"), regionLabel = $("#region-label"), regionClear = $("#region-clear");
  const attachStrip = $("#attach-strip"), imgFileInput = $("#img-file-input"), uploadImgBtn = $("#btn-upload-img"), researchToggleBtn = $("#btn-research-toggle");
  const researchCfgBtn = $("#btn-research-cfg"), researchToggleLbl = $("#research-toggle-lbl"), researchBarPop = $("#research-bar");
  const moreBtn = $("#btn-more"), moreMenu = $("#more-menu"), genomeBtn = $("#btn-genome");
  const activeRunBar = $("#active-run-bar"), activeRunTxt = $("#active-run-txt"), activeRunAttach = $("#active-run-attach"), activeRunDismiss = $("#active-run-dismiss");
  const ctxChipEl = $("#ctx");
  const composerIsland = document.querySelector(".composer-island");
  const lightbox = $("#lightbox"), lbImg = $("#lb-img");
  let pendingImages = [];
  let lastNonResearchMode = "chat";
  let liveBrainData = null;
  let genomePanel = null;
  let lastEventSeq = 0;

  if (PROFILE.brandName) $("#brand-name").textContent = PROFILE.brandName;
  document.title = PROFILE.brandFull || PROFILE.brandName || "BrowserPilot";

  let DEF = { dash: PROFILE.defaultDash || RC.defaultDash || "http://127.0.0.1:8765", token: "", clientId: "", operatorName: "", safetyMode: "auto", readonlyDomains: "" };
  let cfg = Object.assign({}, DEF);
  let safetyMode = "auto";
  const safetyTrigger = $("#safety-trigger"), safetyMenu = $("#safety-menu"), safetyLabel = $("#safety-label");
  const followBtn = $("#btn-follow"), aiTabChip = $("#ai-tab-chip"), aiTabV = $("#ai-tab-v");
  const laneBar = $("#lane-bar"), laneBrowser = $("#lane-browser"), laneBrowserTxt = $("#lane-browser-txt"),
        laneBrowserGo = $("#lane-browser-go"), laneApi = $("#lane-api"), laneQueue = $("#lane-queue"),
        laneAnalysis = $("#lane-analysis"), bgModeBtn = $("#btn-bg-mode");
  let followAi = true, aiTabId = 0, envBgMode = false, laneBrowserTabId = 0;
  function renderBgModeBtn() {
    if (!bgModeBtn) return;
    bgModeBtn.dataset.on = envBgMode ? "1" : "0";
    bgModeBtn.setAttribute("aria-pressed", envBgMode ? "true" : "false");
    bgModeBtn.textContent = envBgMode ? "后台静默:开" : "后台静默";
  }
  function resetLaneBar(show) {
    if (!laneBar) return;
    laneBar.hidden = !show;
    laneBrowserTabId = 0;
    if (laneBrowser) laneBrowser.dataset.state = "idle";
    if (laneBrowserTxt) laneBrowserTxt.textContent = "浏览器空闲 · 可自由使用";
    if (laneBrowserGo) laneBrowserGo.hidden = true;
    if (laneApi) { laneApi.dataset.state = "idle"; laneApi.textContent = "⚡ API 待命"; }
    if (laneQueue) { laneQueue.dataset.state = "idle"; laneQueue.textContent = "🌐 队列 0/0"; }
    if (laneAnalysis) { laneAnalysis.dataset.state = "idle"; laneAnalysis.textContent = "⚔️ 分析 待命"; }
  }
  function renderLaneBar(d) {
    if (!laneBar || !d || typeof d !== "object") return;
    if (busy) laneBar.hidden = false;
    const br = d.browser || {};
    const acting = br.status === "acting";
    laneBrowserTabId = Number(br.tab_id || 0) || laneBrowserTabId;
    if (laneBrowser) laneBrowser.dataset.state = acting ? "acting" : "idle";
    if (laneBrowserTxt) {
      laneBrowserTxt.textContent = acting
        ? ("操控中 · " + (br.active_host || br.label || "网页"))
        : ("浏览器空闲" + (Number(br.queue_len || 0) > 0 ? (" · 排队 " + br.queue_len) : " · 可自由使用"));
    }
    if (laneBrowserGo) laneBrowserGo.hidden = !(acting && laneBrowserTabId);
    if (laneQueue) {
      const ql = Number(br.queue_len || 0), cd = Number(br.completed || 0);
      laneQueue.dataset.state = (acting || ql > 0) ? "running" : "idle";
      laneQueue.textContent = "🌐 已读 " + cd + " / 队 " + ql;
    }
    const ap = d.api || {};
    if (laneApi) {
      const run = ap.status === "running";
      laneApi.dataset.state = run ? "running" : "idle";
      laneApi.textContent = run
        ? ("⚡ API ×" + (ap.active_workers || 1) + " · " + (ap.label || "检索中"))
        : ("⚡ API 已完 " + Number(ap.completed || 0));
    }
    const an = d.analysis || {};
    if (laneAnalysis) {
      const arun = an.status === "running";
      laneAnalysis.dataset.state = arun ? "running" : "idle";
      laneAnalysis.textContent = arun ? ("⚔️ " + (an.label || "分析中")) : ("⚔️ 分析 " + Number(an.completed || 0));
    }
  }
  function updateBrowserLaneFromSw(m) {
    if (!laneBar || !busy || !m) return;
    laneBar.hidden = false;
    const acting = !!m.active;
    if (m.tabId) laneBrowserTabId = Number(m.tabId) || laneBrowserTabId;
    if (laneBrowser) laneBrowser.dataset.state = acting ? "acting" : "idle";
    if (laneBrowserTxt) laneBrowserTxt.textContent = acting ? (m.label || ("操控中 · " + (m.host || m.op || "网页"))) : "浏览器空闲 · 可自由使用";
    if (laneBrowserGo) laneBrowserGo.hidden = !(acting && laneBrowserTabId);
  }
  try {
    const _emP = chrome.runtime.sendMessage({ type: "envModeGet" });
    if (_emP && typeof _emP.then === "function") {
      _emP.then((r) => {
        if (r && typeof r.background === "boolean") { envBgMode = r.background; renderBgModeBtn(); }
      }).catch(() => {});
    }
  } catch (_) {}
  if (bgModeBtn) {
    bgModeBtn.addEventListener("click", () => {
      envBgMode = !envBgMode;
      renderBgModeBtn();
      try { chrome.runtime.sendMessage({ type: "envModeSet", background: envBgMode }).catch(() => {}); } catch (_) {}
    });
  }
  if (laneBrowserGo) {
    laneBrowserGo.addEventListener("click", () => {
      const tid = laneBrowserTabId || aiTabId;
      if (tid) try { chrome.runtime.sendMessage({ type: "focusTab", tabId: tid }).catch(() => {}); } catch (_) {}
    });
  }
  function renderFollowBtn() {
    if (!followBtn) return;
    followBtn.dataset.on = followAi ? "1" : "0";
    followBtn.setAttribute("aria-pressed", followAi ? "true" : "false");
    followBtn.title = followAi ? "视角跟随：开启（自动切到 AI 正在操作的标签页）；点击暂停跟随" : "视角跟随：已暂停（点击重新跟随 AI 视角）";
  }
  function hideAiTabChip() {
    if (aiTabChip) aiTabChip.hidden = true;
    if (ctxChipEl) ctxChipEl.classList.remove("ai-active");
  }
  function showAiTabChip(info) {
    if (!aiTabChip || !aiTabV || !info) return;
    aiTabId = Number(info.tabId) || 0;
    if (!aiTabId) { hideAiTabChip(); return; }
    // v0.50.0: deduplicate when AI is operating on the exact same active tab shown in #ctx
    const curTabId = Number((lastCtx && lastCtx.tab_id) || 0);
    if (curTabId && curTabId === aiTabId) {
      aiTabChip.hidden = true;
      if (ctxChipEl) ctxChipEl.classList.add("ai-active");
      return;
    }
    if (ctxChipEl) ctxChipEl.classList.remove("ai-active");
    const label = String(info.title || info.url || ("标签页 #" + aiTabId)).trim();
    aiTabV.textContent = "AI：" + label;
    aiTabChip.title = "点击立即跳转到 AI 正在操作的标签页：" + label;
    aiTabChip.hidden = false;
  }
  try {
    chrome.storage.local.get({ followAi: true }).then((s) => { followAi = s.followAi !== false; renderFollowBtn(); }).catch(() => {});
  } catch (_) {}
  if (followBtn) {
    followBtn.addEventListener("click", () => {
      followAi = !followAi;
      renderFollowBtn();
      try { chrome.runtime.sendMessage({ type: "followSet", on: followAi }).catch(() => {}); } catch (_) {}
    });
  }
  if (aiTabChip) {
    aiTabChip.addEventListener("click", () => {
      if (aiTabId) try { chrome.runtime.sendMessage({ type: "focusTab", tabId: aiTabId }).catch(() => {}); } catch (_) {}
    });
  }
  const SAFETY_LABELS = { auto: "全自动", confirm: "需确认", readonly: "只读" };
  let convId = newConv();
  let activeRunId = "";
  let busy = false;
  let turnUnfinishedReason = "";
  let curCtrl = null;
  let lastUserPrompt = "";
  let telTotal = { model: 0, obs: 0, act: 0, wait: 0, steps: 0 };
  let lastCtx = {};
  let mode = "chat";

  // ------------------------------------------------------------------ 0.25.0 多会话持久化（IndexedDB）+ 实时任务账本
  const ledgerWrap = $("#ledger-wrap"), ledgerCount = $("#ledger-count"), ledgerToggle = $("#ledger-toggle");
  const ledgerExport = $("#ledger-export"), ledgerResume = $("#ledger-resume"), ledgerSheet = $("#ledger-sheet");
  const ledgerTbody = $("#ledger-tbody"), ledgerClear = $("#ledger-clear");
  let curTitle = "", curMessages = [], curLedger = [], needsHistorySummary = false, ledgerPartial = false;
  let histPanel = null, flowPanel = null, recActive = false, recCount = 0;
  // 0.41.0 任务计划坞（侧栏最下方、输入框上方）：全局单例，显示当前会话的激活计划，不随消息滚走
  const planDock = document.getElementById("plan-dock");
  let planDockSig = "", planDockOpen = false, planDockData = null;
  function hidePlanDock() {
    planDockData = null; liveBrainData = null; planDockSig = "";
    _syncStore();
    if (planDock) { planDock.hidden = true; planDock.innerHTML = ""; }
  }

  // 0.42.0 本轮任务状态条：固定在侧栏底部（计划坞/输入框上方），普通页面任务也能一眼看到 正在执行 / 已完成 / 未完成 / 已停止
  const turnStatusEl = document.getElementById("turn-status");
  let turnStatusState = "", turnStatusLabel = "", turnStatusReason = "";
  let turnStatusBtnText = "", turnStatusCustomPrompt = "", turnStatusResume = false, turnStoppedManual = false;
  _syncStore();
  function setTurnStatus(state, label, opts) {
    turnStatusState = state || "";
    _syncStore();
    turnStatusLabel = label || "";
    opts = opts || {};
    turnStatusReason = opts.resumeReason || "";
    const btnText = opts.btnText || "断点续跑";
    const customPrompt = opts.customPrompt || "";
    const canResume = !!opts.resume;
    turnStatusBtnText = btnText;
    turnStatusCustomPrompt = customPrompt;
    turnStatusResume = canResume;
    if (!turnStatusEl) return;
    if (!state) { turnStatusEl.hidden = true; turnStatusEl.innerHTML = ""; return; }
    // v0.50.0: avoid double-stacked status bars when unified plan/research dock is already visible while running
    if (state === "running" && planDock && !planDock.hidden && (planDockData || liveBrainData)) {
      turnStatusEl.hidden = true;
      return;
    }
    turnStatusEl.hidden = false;
    turnStatusEl.className = "turn-status " + state;
    turnStatusEl.innerHTML = '<span class="ts-ico" aria-hidden="true"></span><span class="ts-txt" title=""></span>' + (canResume ? '<button type="button" class="ts-btn"></button>' : '');
    const txtEl = turnStatusEl.querySelector(".ts-txt");
    txtEl.textContent = label || "";
    txtEl.title = label || "";
    if (canResume) {
      const btn = turnStatusEl.querySelector(".ts-btn");
      btn.textContent = btnText;
      btn.addEventListener("click", () => {
        if (busy) return;
        const now = Date.now();
        if (now - lastResumeSentAt < 2500) return;
        lastResumeSentAt = now; needsHistorySummary = true; turnStoppedManual = false;
        send(customPrompt || buildResumePrompt(turnStatusReason || ""));
      });
    }
  }

  async function sessSave() {
    if (!curMessages.length && !curLedger.length) return;
    try {
      const db = await sessDb();
      const firstUser = curMessages.find((x) => x.role === "user");
      const rec = {
        id: convId,
        title: curTitle || (firstUser ? String(firstUser.text || "").slice(0, 32) : "未命名会话"),
        mode,
        updatedAt: Date.now(),
        messages: curMessages.slice(-80),
        ledger: curLedger.slice(-200),
        partial: !!ledgerPartial,
        lastGoal: String(lastNonResumePrompt || "").slice(0, 2000),
        unfinishedReason: String(turnUnfinishedReason || "").slice(0, 300),
        stoppedManual: !!turnStoppedManual,
        turnStatus: turnStatusState ? { state: turnStatusState, label: turnStatusLabel, reason: (turnStatusReason || "").slice(0, 160), resume: !!turnStatusResume, btnText: turnStatusBtnText || "断点续跑", customPrompt: String(turnStatusCustomPrompt || "").slice(0, 1500) } : null
      };
      await new Promise((res, rej) => {
        const tx = db.transaction("sessions", "readwrite");
        tx.objectStore("sessions").put(rec);
        tx.oncomplete = () => res();
        tx.onerror = () => rej(tx.error);
      });
      const all = await new Promise((res) => {
        const rq = db.transaction("sessions").objectStore("sessions").getAll();
        rq.onsuccess = () => res(rq.result || []);
        rq.onerror = () => res([]);
      });
      if (all.length > 60) {
        const drop = all.sort((a, b) => (a.updatedAt || 0) - (b.updatedAt || 0)).slice(0, all.length - 60);
        const tx = db.transaction("sessions", "readwrite");
        const st = tx.objectStore("sessions");
        drop.forEach((d) => st.delete(d.id));
      }
      db.close();
    } catch (_) {}
  }
  async function sessList() {
    try {
      const db = await sessDb();
      const arr = await new Promise((res) => {
        const rq = db.transaction("sessions").objectStore("sessions").getAll();
        rq.onsuccess = () => res(rq.result || []);
        rq.onerror = () => res([]);
      });
      db.close();
      return arr.sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
    } catch (_) { return []; }
  }
  async function sessDelete(id) {
    try {
      const db = await sessDb();
      await new Promise((res) => {
        const tx = db.transaction("sessions", "readwrite");
        tx.objectStore("sessions").delete(id);
        tx.oncomplete = () => res();
        tx.onerror = () => res();
      });
      db.close();
    } catch (_) {}
  }
  function buildHistorySummary() {
    const lines = [];
    for (const m of curMessages.slice(-12)) {
      if (m.role === "user") lines.push("用户：" + String(m.text || "").slice(0, 400));
      else if (m.role === "ai") lines.push("助手：" + String(m.text || "").replace(/\s+/g, " ").slice(0, 600));
    }
    if (curLedger.length) {
      lines.push("已采集账本(" + curLedger.length + "项)：" + curLedger.slice(-15).map((x) => [x.title, x.price, x.spec].filter(Boolean).join(" ")).join("；"));
    }
    return lines.join("\n").slice(0, 6000);
  }
  function buildHistoryTurns() {
    const out = [];
    let total = 0;
    const prior = curMessages.slice(0, -1).filter((m) => m && (m.role === "user" || m.role === "ai") && String(m.text || "").trim());
    // 0.46.1：从最近的一轮往前保留（避免超长时先截掉离当前问题最近的上下文），每轮最多 8000 字、共 60000 字
    const win = prior.slice(-24).reverse();
    for (const m of win) {
      const role = m.role === "user" ? "user" : "assistant";
      const content = String(m.text || "").trim().slice(0, 8000);
      if (!content) continue;
      if (out.length && total + content.length > 60000) break;
      out.push({ role, content });
      total += content.length;
    }
    return out.reverse();
  }
  let lastNonResumePrompt = "";
  let lastResumeSentAt = 0;

  function buildResumePrompt(reason, customText) {
    if (customText) return customText;
    const blocks = [];
    const goal = cleanUiPromptPrefix(lastNonResumePrompt).slice(0, 1500);
    if (reason && /验证|滑块|验证完成|验证遮挡/.test(reason)) {
      blocks.push("我已完成页面验证，请确认页面已进入正常状态后继续完成下面的原始任务。");
    } else {
      blocks.push("请继续完成刚才尚未完成的任务。");
    }
    if (goal) blocks.push("【原始目标】" + goal);
    if (curLedger.length) {
      const seen = curLedger.slice(-10).map((x) => x.title + (x.price ? "(" + x.price + ")" : "")).join("、");
      blocks.push("【已采集参考】已采集 " + curLedger.length + " 项（" + seen + "）。");
    }
    blocks.push("请结合当前对话与清单核对哪些已经完成，继续推进剩余部分（不必从头重做已完成的工作；判断不需要做的步骤可用 plan_update 标 skipped 并说明）。");
    return blocks.join("\n\n");
  }

  function attachInlineResume(sh, reason, customResume) {
    if (!sh || !sh.root) return;
    let bar = sh.root.querySelector(".bp-resume-bar");
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "bp-resume-bar";
      bar.style.cssText = "display:flex;align-items:center;gap:8px;margin:8px 0 4px;padding:9px 11px;border-radius:10px;border:1px solid rgba(217,119,6,.35);background:rgba(217,119,6,.08);font-size:12px;line-height:1.4;flex-wrap:wrap";
      sh.root.appendChild(bar);
    }
    bar.innerHTML = '<span style="flex:1;min-width:140px;color:var(--text-secondary,#64748b)">' +
      (reason ? ("未完成原因：" + String(reason).slice(0, 90)) : "任务未完成，可从中断处继续") + '</span>' +
      '<button type="button" class="bp-inline-resume" style="padding:5px 12px;border-radius:8px;border:0;background:#c96442;color:#fff;font-weight:600;font-size:12px;cursor:pointer">断点续跑</button>';
    const btn = bar.querySelector(".bp-inline-resume");
    btn.addEventListener("click", () => {
      if (busy) return;
      const now = Date.now();
      if (now - lastResumeSentAt < 2500) return;
      lastResumeSentAt = now;
      bar.querySelectorAll("button").forEach((b) => { b.disabled = true; b.style.opacity = ".55"; });
      btn.textContent = "续跑中…";
      const promptTxt = buildResumePrompt(reason, customResume);
      send(promptTxt);
    });
  }

  function renderLedger() {
    if (!ledgerWrap) return;
    // v0.30.0 修复：非表格任务 ledger 为空时只要 ledgerPartial=true 也展示续跑栏，让「断点续跑」按钮必定可达
    if (!curLedger.length && !ledgerPartial) { ledgerWrap.hidden = true; ledgerSheet.hidden = true; return; }
    ledgerWrap.hidden = false;
    if (ledgerCount) ledgerCount.textContent = curLedger.length
      ? ("已采集 " + curLedger.length + " 项" + (ledgerPartial ? " · 可续跑" : ""))
      : "任务部分完成 · 可断点续跑";
    ledgerResume.hidden = !(ledgerPartial && !busy);
  }
  function mergeLedgerItems(items) {
    if (!Array.isArray(items) || !items.length) return;
    let added = false;
    for (const it of items) {
      if (!it || typeof it !== "object") continue;
      const k = [it.url || "", it.title || "", it.price || "", it.spec || ""].join("|");
      if (!curLedger.some((x) => [x.url || "", x.title || "", x.price || "", x.spec || ""].join("|") === k)) {
        curLedger.push(it);
        if (curLedger.length > 200) curLedger.shift();
        added = true;
      }
    }
    if (added) renderLedger();
  }
  function restoreSession(rec) {
    if (!rec) return;
    convId = rec.id || newConv();
    curTitle = rec.title || "";
    curMessages = Array.isArray(rec.messages) ? rec.messages.slice() : [];
    curLedger = Array.isArray(rec.ledger) ? rec.ledger.slice() : [];
    // 0.46.2：非账本类网页调研/操作任务同样可能没有商品账本项，partial 必须原样恢复，不能因 curLedger 为空抹掉未完成状态
    ledgerPartial = !!rec.partial;
    turnStoppedManual = !!rec.stoppedManual;
    turnUnfinishedReason = String(rec.unfinishedReason || (rec.turnStatus && rec.turnStatus.reason) || "").slice(0, 300);
    lastNonResumePrompt = String(rec.lastGoal || "").slice(0, 2000);
    if (!lastNonResumePrompt) {
      for (let _mi = curMessages.length - 1; _mi >= 0; _mi--) {
        const _um = curMessages[_mi];
        if (_um && _um.role === "user" && _um.text && !/^(请继续|我已完成|经我确认|当前页面已确认)/.test(_um.text)) { lastNonResumePrompt = String(_um.text); break; }
      }
    }
    needsHistorySummary = true;
    hidePlanDock();
    hideAiTabChip();
    if (rec.mode && MODES[rec.mode]) setMode(rec.mode, false);
    msgs.innerHTML = "";
    if (!curMessages.length) { welcome(); }
    else {
      for (const m of curMessages) {
        const node = addMsg(m.role === "ai" ? "ai" : (m.role === "err" ? "err" : "user"), m.text || "");
        if (m.role === "ai" && m.foot) {
          const f = el(`<div class="foot">${esc(m.foot)}</div>`);
          node.appendChild(f);
        }
      }
    }
    renderLedger();
    if (rec.turnStatus && rec.turnStatus.state) {
      const _tsSt = rec.turnStatus.state;
      const _tsCanResume = (_tsSt === "unfinished" || _tsSt === "plan_left" || _tsSt === "stopped") ? true : (rec.turnStatus.resume === true);
      setTurnStatus(_tsSt, rec.turnStatus.label || "", {
        resume: _tsCanResume,
        resumeReason: rec.turnStatus.reason || turnUnfinishedReason || "",
        btnText: rec.turnStatus.btnText || (_tsSt === "plan_left" ? "继续剩余步骤" : "断点续跑"),
        customPrompt: rec.turnStatus.customPrompt || ""
      });
      if (_tsCanResume && !ledgerPartial && (_tsSt === "unfinished" || _tsSt === "stopped")) { ledgerPartial = true; renderLedger(); }
    } else setTurnStatus("");
    if (histPanel) histPanel.classList.remove("on");
  }
  if (ledgerToggle) ledgerToggle.addEventListener("click", () => {
    const show = ledgerSheet.hidden;
    ledgerSheet.hidden = !show;
    ledgerToggle.textContent = show ? "收起" : "查看";
  });
  if (ledgerClear) ledgerClear.addEventListener("click", () => {
    curLedger = []; ledgerPartial = false; renderLedger(); sessSave();
  });
  if (ledgerExport) ledgerExport.addEventListener("click", () => {
    const csvCell = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
    const rows = [["时间", "页面/商品", "现价", "规格/指标", "网址"]];
    for (const r of curLedger) rows.push([r.ts || "", r.title || "", r.price || "", r.spec || "", r.url || ""]);
    const blob = new Blob(["\ufeff" + rows.map((r) => r.map(csvCell).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "agent-ledger-" + new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-") + ".csv";
    a.click();
  });
  if (ledgerResume) ledgerResume.addEventListener("click", () => {
    if (busy) return;
    const now = Date.now();
    if (now - lastResumeSentAt < 2500) return;
    lastResumeSentAt = now;
    needsHistorySummary = true;
    send(buildResumePrompt(""));
  });
  async function renderHistPanel() {
    if (!histPanel) {
      histPanel = el(`<div class="hist-panel" id="hist-panel" role="dialog" aria-label="历史会话">
        <div class="tp-head"><b>历史会话</b><span class="tp-acts"><button class="tp-btn" id="hist-library" type="button" title="打开全量历史报告书架">报告书架 ↗</button><button class="tp-btn" id="hist-close" type="button">关闭</button></span></div>
        <ul class="hist-list" id="hist-list"></ul>
        <div class="tp-empty" id="hist-empty">暂无历史会话</div>
      </div>`);
      document.body.appendChild(histPanel);
      histPanel.querySelector("#hist-close").addEventListener("click", () => histPanel.classList.remove("on"));
      histPanel.querySelector("#hist-library").addEventListener("click", () => { histPanel.classList.remove("on"); openReportLibrary(); });
    }
    const on = histPanel.classList.contains("on");
    if (on) { histPanel.classList.remove("on"); return; }
    if (acctPanel) acctPanel.classList.remove("on");
    if (tracePanel) tracePanel.classList.remove("on");
    if (flowPanel) flowPanel.classList.remove("on");
    if (genomePanel) genomePanel.classList.remove("on");
    histPanel.classList.add("on");
    const listEl = histPanel.querySelector("#hist-list"), empty = histPanel.querySelector("#hist-empty");
    const arr = await sessList();
    listEl.innerHTML = "";
    empty.style.display = arr.length ? "none" : "";
    for (const s of arr) {
      const li = el(`<li class="hist-item${s.id === convId ? " cur" : ""}"><div class="hist-top"><span class="hist-title"></span><button type="button" class="hist-del" title="删除会话">×</button></div><div class="hist-meta"></div></li>`);
      li.querySelector(".hist-title").textContent = s.title || "未命名会话";
      const when = s.updatedAt ? new Date(s.updatedAt).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
      li.querySelector(".hist-meta").textContent = [when, (s.messages || []).length + " 条对话", (s.ledger || []).length ? "账本 " + s.ledger.length + " 项" : ""].filter(Boolean).join(" · ");
      li.addEventListener("click", () => restoreSession(s));
      li.querySelector(".hist-del").addEventListener("click", async (ev) => {
        ev.stopPropagation();
        await sessDelete(s.id);
        li.remove();
        if (!listEl.children.length) empty.style.display = "";
      });
      listEl.appendChild(li);
    }
  }

  // 初始化双主题 UI 状态
  function syncThemeUI() {
    if (!THEME) return;
    const { theme, scheme } = THEME.get();
    document.querySelectorAll("[data-set-theme]").forEach((b) => b.classList.toggle("active", b.dataset.setTheme === theme));
    document.querySelectorAll("[data-set-scheme]").forEach((b) => b.classList.toggle("active", b.dataset.setScheme === scheme));
  }
  if (THEME) {
    THEME.onChange(syncThemeUI);
    THEME.load().then(syncThemeUI);
  }

  // 渲染模式菜单图标与可见项（按 PROFILE.modes 动态裁剪与排序，开源版自动隐藏领域专用模式）
  document.querySelectorAll(".mode-menu .mode").forEach((b) => {
    const def = MODES[b.dataset.mode];
    if (!def) { b.hidden = true; return; }
    b.hidden = false;
    const ic = b.querySelector(".m-ico");
    if (ic && def.icon) ic.innerHTML = def.icon;
    const nm = b.querySelector(".m-name");
    if (nm && def.label) nm.textContent = def.label;
    const sb = b.querySelector(".m-sub");
    if (sb && def.sub) sb.textContent = def.sub;
  });
  const modeDescEl = $("#mode-desc");
  if (modeMenu && modeDescEl) {
    Object.keys(MODES).forEach((k) => {
      const btn = modeMenu.querySelector(`.mode[data-mode="${k}"]`);
      if (btn) modeMenu.insertBefore(btn, modeDescEl);
    });
  }

  function closePopovers() {
    if (modeMenu && !modeMenu.hidden) { modeMenu.hidden = true; modeTrigger.setAttribute("aria-expanded", "false"); }
    if (themePop && !themePop.hidden) { themePop.hidden = true; if (themeBtn) themeBtn.setAttribute("aria-expanded", "false"); }
    if (modelPop && !modelPop.hidden) { modelPop.hidden = true; if (modelBtn) modelBtn.setAttribute("aria-expanded", "false"); }
    if (safetyMenu && !safetyMenu.hidden) { safetyMenu.hidden = true; safetyTrigger.setAttribute("aria-expanded", "false"); }
    if (moreMenu && !moreMenu.hidden) { moreMenu.hidden = true; if (moreBtn) moreBtn.setAttribute("aria-expanded", "false"); }
    if (researchBarPop && !researchBarPop.hidden) { researchBarPop.hidden = true; if (researchCfgBtn) researchCfgBtn.setAttribute("aria-expanded", "false"); }
  }
  function updateResearchPillLabel() {
    if (!researchToggleLbl) return;
    if (mode === "research") {
      const rbEl = $("#research-budget");
      const mins = rbEl ? (parseInt(rbEl.value, 10) || 30) : 30;
      const lbl = mins >= 120 ? (mins / 60) + "h" : mins + "m";
      researchToggleLbl.textContent = "调研 · " + lbl;
    } else {
      researchToggleLbl.textContent = "深度调研";
    }
  }
  if (moreBtn && moreMenu) {
    moreBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = moreMenu.hidden;
      closePopovers();
      moreMenu.hidden = !open;
      moreBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    moreMenu.addEventListener("click", (e) => {
      const btn = e.target.closest(".mm-item");
      if (btn && btn.id !== "btn-theme") { moreMenu.hidden = true; moreBtn.setAttribute("aria-expanded", "false"); }
    });
  }
  if (researchCfgBtn && researchBarPop) {
    researchCfgBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = researchBarPop.hidden;
      closePopovers();
      researchBarPop.hidden = !open;
      researchCfgBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    researchBarPop.addEventListener("click", (e) => e.stopPropagation());
    const rbSel = $("#research-budget");
    if (rbSel) rbSel.addEventListener("change", () => updateResearchPillLabel());
  }
  function applySafetyUI(val) {
    safetyMode = ["auto", "confirm", "readonly"].includes(val) ? val : "auto";
    _syncStore();
    if (safetyTrigger) {
      safetyTrigger.dataset.safety = safetyMode;
      safetyTrigger.title = "安全模式：" + (SAFETY_LABELS[safetyMode] || "全自动") + "（点击切换）";
    }
    if (safetyLabel) safetyLabel.textContent = SAFETY_LABELS[safetyMode] || "全自动";
    document.querySelectorAll(".safety-opt").forEach((b) => b.classList.toggle("active", b.dataset.safetyVal === safetyMode));
  }
  if (safetyTrigger && safetyMenu) {
    safetyTrigger.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = safetyMenu.hidden;
      closePopovers();
      safetyMenu.hidden = !open;
      safetyTrigger.setAttribute("aria-expanded", open ? "true" : "false");
    });
    safetyMenu.addEventListener("click", (e) => e.stopPropagation());
    document.querySelectorAll(".safety-opt").forEach((b) => b.addEventListener("click", async () => {
      const next = b.dataset.safetyVal || "auto";
      applySafetyUI(next);
      closePopovers();
      try { await chrome.storage.local.set({ safetyMode: next }); } catch (_) {}
      agentState("idle", "安全模式：" + (SAFETY_LABELS[next] || next));
    }));
  }
  modeTrigger.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = modeMenu.hidden;
    closePopovers();
    modeMenu.hidden = !open;
    modeTrigger.setAttribute("aria-expanded", open ? "true" : "false");
  });
  themeBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = themePop.hidden;
    closePopovers();
    themePop.hidden = !open;
    themeBtn.setAttribute("aria-expanded", open ? "true" : "false");
    syncThemeUI();
  });
  themePop.addEventListener("click", (e) => e.stopPropagation());
  modeMenu.addEventListener("click", (e) => e.stopPropagation());
  document.addEventListener("click", () => closePopovers());
  document.querySelectorAll("[data-set-theme]").forEach((b) => b.addEventListener("click", () => THEME && THEME.save(b.dataset.setTheme, null)));
  document.querySelectorAll("[data-set-scheme]").forEach((b) => b.addEventListener("click", () => THEME && THEME.save(null, b.dataset.setScheme)));

  // Lightbox 图片灯箱
  function openLightbox(src) { if (!src) return; lbImg.src = src; lightbox.hidden = false; }
  function closeLightbox() { lightbox.hidden = true; lbImg.removeAttribute("src"); }
  $("#lb-close").addEventListener("click", closeLightbox);
  lightbox.addEventListener("click", (e) => { if (e.target === lightbox) closeLightbox(); });

  // ---- 黑匣子 IndexedDB (provided by sp_storage.js)
  async function bbPut(rec) {
    try {
      const db = await bbDb();
      await new Promise((res, rej) => { const tx = db.transaction("traces", "readwrite"); tx.objectStore("traces").add(rec); tx.oncomplete = () => res(); tx.onerror = () => rej(tx.error); });
      const keys = await new Promise((res) => { const rq = db.transaction("traces").objectStore("traces").getAllKeys(); rq.onsuccess = () => res(rq.result || []); rq.onerror = () => res([]); });
      if (keys.length > 200) {
        const tx = db.transaction("traces", "readwrite"); const st = tx.objectStore("traces");
        keys.slice(0, keys.length - 200).forEach((k) => st.delete(k));
      }
      db.close();
    } catch (_) {}
  }
  window.__opsBlackbox = async (n) => {
    try {
      const db = await bbDb();
      return await new Promise((res) => { const rq = db.transaction("traces").objectStore("traces").getAll(); rq.onsuccess = () => res((rq.result || []).slice(-(n || 20))); rq.onerror = () => res([]); });
    } catch (_) { return []; }
  };

  async function loadCfg() {
  cfg = Object.assign({}, DEF, await chrome.storage.local.get(DEF));
  // v0.30.0：clientId 统一由 SW clientId() 原子分配与读取，杜绝侧栏与 SW 各自生成导致任务无人执行/串号
  try {
    const r = await chrome.runtime.sendMessage({ type: "ensureClientId" });
    if (r && r.ok && r.clientId) cfg.clientId = r.clientId;
  } catch (_) {}
  if (!cfg.clientId) {
    const s = await chrome.storage.local.get({ clientId: "" });
    cfg.clientId = s.clientId || ("ext-" + Math.random().toString(36).slice(2, 10));
    await chrome.storage.local.set({ clientId: cfg.clientId });
  }    applySafetyUI(cfg.safetyMode || "auto");
  }
  const api = (path) => cfg.dash.replace(/\/$/, "") + path;
  const hdr = (extra) => { const h = Object.assign({ "Content-Type": "application/json" }, extra || {}); if (cfg.token) h["Authorization"] = "Bearer " + cfg.token; return h; };

  function autoGrow() {
    input.style.height = "auto";
    input.style.height = Math.min(140, Math.max(36, input.scrollHeight)) + "px";
  }

  async function copyText(str, btn) {
    try {
      await navigator.clipboard.writeText(str);
      if (btn) {
        const old = btn.textContent;
        btn.textContent = "已复制";
        btn.classList.add("ok");
        setTimeout(() => { btn.textContent = old; btn.classList.remove("ok"); }, 1200);
      }
    } catch (_) {}
  }

  // 事件委托：代码块复制、表格复制/CSV导出、截图灯箱 (md provided by sp_markdown.js)
  msgs.addEventListener("click", (e) => {
    const t = e.target;
    if (t.matches(".md-copy-code")) {
      const code = t.closest(".md-code-wrap")?.querySelector("pre code");
      if (code) copyText(code.textContent || "", t);
      return;
    }
    if (t.matches(".md-copy-tbl")) {
      const table = t.closest(".md-table-wrap")?.querySelector("table");
      if (!table) return;
      const lines = Array.from(table.querySelectorAll("tr")).map((tr) => Array.from(tr.querySelectorAll("th,td")).map((c) => c.innerText.replace(/\t|\n/g, " ").trim()).join("\t"));
      copyText(lines.join("\n"), t);
      return;
    }
    if (t.matches(".md-csv-tbl")) {
      const table = t.closest(".md-table-wrap")?.querySelector("table");
      if (!table) return;
      const csvCell = (v) => '"' + String(v || "").replace(/"/g, '""') + '"';
      const lines = Array.from(table.querySelectorAll("tr")).map((tr) => Array.from(tr.querySelectorAll("th,td")).map((c) => csvCell(c.innerText.trim())).join(","));
      const blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "agent-table-" + Date.now() + ".csv";
      a.click();
      return;
    }
    if (t.matches(".shot-card img, .shot-msg img")) {
      openLightbox(t.currentSrc || t.src);
    }
  });

  // ------------------------------------------------------------------ 渲染 & 可折叠执行组 (el provided by sp_markdown.js)
  let userPinnedUp = false;
  let _scrollJumpBtn = null;
  function isNearBottom() { return (msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight) <= 90; }
  function _ensureScrollJumpBtn() {
    if (_scrollJumpBtn && _scrollJumpBtn.isConnected) return _scrollJumpBtn;
    const host = msgs.parentElement || document.body;
    _scrollJumpBtn = el(`<button type="button" id="btn-scroll-bottom" class="scroll-jump-btn" hidden>↓ 最新进度</button>`);
    _scrollJumpBtn.addEventListener("click", () => { userPinnedUp = false; scrollBottom(true); });
    if (getComputedStyle(host).position === "static") host.style.position = "relative";
    host.appendChild(_scrollJumpBtn);
    return _scrollJumpBtn;
  }
  msgs.addEventListener("scroll", () => {
    userPinnedUp = !isNearBottom();
    if (!userPinnedUp && _scrollJumpBtn) _scrollJumpBtn.hidden = true;
  }, { passive: true });
  function scrollBottom(force) {
    if (force || !userPinnedUp) {
      msgs.scrollTop = msgs.scrollHeight;
      if (force) userPinnedUp = false;
      if (_scrollJumpBtn) _scrollJumpBtn.hidden = true;
    } else if (busy) {
      _ensureScrollJumpBtn().hidden = false;
    }
  }
  function addMsg(role, text, imgs) {
    const m = el(`<div class="msg ${role}"><div class="bub"></div></div>`);
    const b = m.querySelector(".bub");
    if (Array.isArray(imgs) && imgs.length) {
      const grid = el(`<div class="msg-imgs"></div>`);
      for (const im of imgs) {
        const src = (im && (im.dataUrl || im.data_url)) || (typeof im === "string" ? im : "");
        if (!/^data:image\//i.test(src)) continue;
        const imgEl = document.createElement("img");
        imgEl.src = src; imgEl.alt = (im && im.name) || "上传图片";
        imgEl.addEventListener("click", () => openLightbox(src));
        grid.appendChild(imgEl);
      }
      if (grid.children.length) b.appendChild(grid);
    }
    if (role === "user" || role === "sys" || role === "err") {
      if (b.children.length) { const tx = document.createElement("div"); tx.textContent = text; b.appendChild(tx); }
      else b.textContent = text;
    } else { b.classList.add("md"); b.innerHTML = md(text); }
    msgs.appendChild(m); scrollBottom(role === "user"); return m;
  }
  function aiShell() {
    const m = el(`<div class="msg ai">
      <div class="exec-group running" hidden>
        <button type="button" class="exec-hd" aria-expanded="true">
          <span class="exec-dot" aria-hidden="true"></span>
          <span class="exec-title">正在准备…</span>
          <span class="exec-meta"></span>
          <svg class="exec-chev" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
        </button>
        <div class="exec-body"><div class="procs"></div></div>
      </div>
      <div class="bub md" style="display:none"></div>
      <div class="foot" style="display:none"></div>
    </div>`);
    const execGroup = m.querySelector(".exec-group");
    const execHd = m.querySelector(".exec-hd");
    execHd.addEventListener("click", () => {
      const col = execGroup.classList.toggle("collapsed");
      execHd.setAttribute("aria-expanded", col ? "false" : "true");
    });
    msgs.appendChild(m); scrollBottom();
    const shObj = {
      root: m,
      execGroup,
      execHd,
      execTitle: m.querySelector(".exec-title"),
      execMeta: m.querySelector(".exec-meta"),
      procs: m.querySelector(".procs"),
      bub: m.querySelector(".bub"),
      foot: m.querySelector(".foot"),
      items: {},
      t0: Date.now(),
      stepStates: {},
      hasFail: false,
      timer: null
    };
    shObj.timer = setInterval(() => {
      if (!shObj.execGroup || !shObj.execGroup.isConnected || !shObj.execGroup.classList.contains("running")) { clearInterval(shObj.timer); shObj.timer = null; return; }
      const s = Math.floor((Date.now() - shObj.t0) / 1000);
      const mm = Math.floor(s / 60), ss = String(s % 60).padStart(2, "0");
      const cnt = Object.keys(shObj.items).length;
      shObj.execMeta.textContent = (cnt ? ("第 " + cnt + " 步 · ") : "") + (mm ? (mm + ":" + ss) : (s + "s"));
      if (turnStatusState === "running" && turnStatusEl && !turnStatusEl.hidden) {
        const tx = turnStatusEl.querySelector(".ts-txt");
        if (tx) tx.textContent = "正在执行 · 第 " + cnt + " 步 · " + (mm ? (mm + ":" + ss) : (s + "s"));
      }
    }, 1000);
    return shObj;
  }
  function ensureExecVisible(sh) {
    if (sh.execGroup.hidden) sh.execGroup.hidden = false;
  }
  // 0.41.0 长任务计划卡片：固定在侧栏底部 dock（输入框上方），服务端 emit("plan", {title,total,done,failed,running,steps}) 时重绘
  // v0.47.0 Deep Research Live Cockpit Card (ResearchBrain + UCT Direction Radar + Red-Team + RSI + Steering)
  function renderResearchBrain(sh, data) {
    if (!sh || !data || typeof data !== "object") return;
    liveBrainData = data;
    try { renderPlan(null, planDockData || { title: data.goal || "深度调研", total: 0, done: 0, steps: [] }); } catch (_) {}
    ensureExecVisible(sh);
    let card = sh.rbrainEl;
    if (!card || !card.isConnected) {
      card = el('<div class="rbrain-card" data-rb="1"></div>');
      sh.rbrainEl = card;
      if (sh.procs && sh.procs.parentElement) sh.procs.parentElement.insertBefore(card, sh.procs);
      else if (sh.bub && sh.bub.parentElement) sh.bub.parentElement.insertBefore(card, sh.bub);
      else msgs.appendChild(card);
    }
    const c = data.counts || {};
    const dirs = Array.isArray(data.directions) ? data.directions : [];
    const hyps = Array.isArray(data.hypotheses) ? data.hypotheses : [];
    const prevDirsOpen = !!card.querySelector("details.rb-dirs")?.open;
    const prevHypsOpen = !!card.querySelector("details.rb-hyps")?.open;
    const dirHtml = dirs.map((d) => {
      const pruned = d.status === "pruned";
      const cls = d.status === "deep_dive" ? "ok" : (pruned ? "warn" : "");
      return `<li class="rbrain-item"><div class="rb-main"><b>${esc(d.id)}</b> ${esc(d.title)}<div class="rb-meta">UCT ${Number(d.uct_score || 0).toFixed(2)} · T1:${d.t1_hits || 0} · 矛盾:${d.contradictions_found || 0}${d.rationale ? " · " + esc(String(d.rationale).slice(0, 60)) : ""}</div></div><span class="rbrain-pill ${cls}">${esc(d.status)}</span>${pruned ? `<button type="button" class="rbrain-btn rb-rescue" data-did="${esc(d.id)}">捞回</button>` : ""}</li>`;
    }).join("");
    const hypHtml = hyps.map((h) => {
      const lr = h.last_revision;
      const cls = h.status === "supported" ? "ok" : ((h.status === "refuted" || h.status === "contested") ? "warn" : "");
      return `<li class="rbrain-item"><div class="rb-main"><b>${esc(h.id)}</b> ${esc(h.statement)}<div class="rb-meta">置信 ${Number(h.confidence || 0)}% · 红队 ${h.red_team_rounds || 0} 轮 (${esc(h.verdict || "pending")})${lr ? ` · 演化: ${esc(lr.prev_status)}(${lr.prev_conf}%)→${esc(lr.new_status)}(${lr.new_conf}%)` : ""}</div></div><span class="rbrain-pill ${cls}">${esc(h.status)}</span></li>`;
    }).join("");
    const rsiBar = card.dataset.rsiMsg ? `<div class="rbrain-rsi">${esc(card.dataset.rsiMsg)}</div>` : "";
    const waveNo = Number(data.wave_index || c.wave_index || 1);
    const phaseNo = Number(data.phase || 1);
    const phaseName = String(data.phase_name || "广度建图");
    const unresN = Number(data.unresolved_rejects != null ? data.unresolved_rejects : (c.unresolved_rejects || 0));
    const openHQ = Number(data.open_high_q != null ? data.open_high_q : (c.open_high_q || 0));
    const gapN = unresN + openHQ;
    const gatePill = data.converged
      ? `<span class="rbrain-pill ok">已收敛</span>`
      : `<span class="rbrain-pill warn">待闭环 ${gapN || (c.open_questions || 0)}</span>`;
    card.innerHTML =
      `<div class="rbrain-hd">` +
        `<span>🔬 研究大脑</span>` +
        `<span class="rbrain-pill accent">P${phaseNo} · ${esc(phaseName)}</span>` +
        `<span class="rbrain-pill accent">第 ${waveNo} 波</span>` +
        `<span class="rbrain-pill accent">基因 v${esc(data.genome_version || 1)}</span>` +
        gatePill +
        `<span class="rbrain-pill">方向 ${c.directions_deep || 0}/${c.directions_total || 0}</span>` +
        `<span class="rbrain-pill">证据 T1:${c.t1 || 0} T2:${c.t2 || 0} T3:${c.t3 || 0}</span>` +
        `<span class="rbrain-pill ${(c.revisions || 0) > 0 ? "warn" : ""}">推翻/修正 ${c.revisions || 0}</span>` +
      `</div>` +
      (dirs.length ? `<details class="rbrain-sec rb-dirs"${prevDirsOpen ? " open" : ""}><summary>🧭 方向雷达（${dirs.length} 个 · 已剪枝 ${c.directions_pruned || 0}）</summary><ul class="rbrain-list">${dirHtml}</ul></details>` : "") +
      (hyps.length ? `<details class="rbrain-sec rb-hyps"${prevHypsOpen ? " open" : ""}><summary>🔥 假设演化与红队审稿（${hyps.length} 条 · 红队 ${c.red_team_runs || 0} 轮）</summary><ul class="rbrain-list">${hypHtml}</ul></details>` : "") +
      ((data.demoted_hosts && data.demoted_hosts.length) ? `<div class="rb-meta" style="margin-top:5px">⚡ 内环 RSI 自动降级浏览器优先域：${esc(data.demoted_hosts.join(", "))}</div>` : "") +
      rsiBar +
      (busy ? `<div class="rbrain-steer"><input type="text" class="rb-steer-in" placeholder="中途递纸条：例如「重点深挖 D2，忽略公关稿」"><button type="button" class="rbrain-btn rb-steer-go">递纸条</button></div>` : "");
    card.querySelectorAll(".rb-rescue").forEach((btn) => btn.addEventListener("click", async () => {
      const did = btn.dataset.did;
      btn.disabled = true;
      try {
        await fetch(api("/api/ext/research/steer"), { method: "POST", headers: hdr(), body: JSON.stringify({ conversation_id: convId, run_id: activeRunId, rescue_direction_id: did }) });
        btn.textContent = "已捞回";
      } catch (_) { btn.disabled = false; }
    }));
    const sBtn = card.querySelector(".rb-steer-go"), sIn = card.querySelector(".rb-steer-in");
    if (sBtn && sIn) {
      sBtn.addEventListener("click", async () => {
        const note = sIn.value.trim(); if (!note) { sIn.focus(); return; }
        sBtn.disabled = true;
        try {
          await fetch(api("/api/ext/research/steer"), { method: "POST", headers: hdr(), body: JSON.stringify({ conversation_id: convId, run_id: activeRunId, note }) });
          sIn.value = ""; sBtn.textContent = "已送达";
          setTimeout(() => { if (sBtn.isConnected) { sBtn.disabled = false; sBtn.textContent = "递纸条"; } }, 1200);
        } catch (_) { sBtn.disabled = false; }
      });
    }

    scrollBottom();
  }
  function renderResearchRsi(sh, data) {
    if (!sh || !data) return;
    const msg = data.message || (data.promoted ? `RSI 基因晋级 v${data.genome_version}` : `质量分 ${data.fitness_score || "-"}`);
    if (sh.rbrainEl && sh.rbrainEl.isConnected) {
      sh.rbrainEl.dataset.rsiMsg = "🧬 " + msg;
      let box = sh.rbrainEl.querySelector(".rbrain-rsi");
      if (!box) { box = el('<div class="rbrain-rsi"></div>'); sh.rbrainEl.appendChild(box); }
      box.textContent = "🧬 " + msg;
    }
  }
  function stageUrlFor(cidVal, runIdVal) {
    let u = api("/api/ext/research/stage?cid=" + encodeURIComponent(cidVal || convId));
    const rid = String(runIdVal != null ? runIdVal : activeRunId || "").trim();
    if (rid) u += "&run_id=" + encodeURIComponent(rid);
    if (cfg && cfg.token) u += "&token=" + encodeURIComponent(cfg.token);
    return u;
  }
  function libraryUrl() {
    let u = api("/api/ext/research/library");
    if (cfg && cfg.token) u += "?token=" + encodeURIComponent(cfg.token);
    return u;
  }
  async function openReportLibrary() {
    const u = libraryUrl();
    try {
      const r = await chrome.runtime.sendMessage({ type: "studioOpen", url: u, focus: true });
      if (r && r.ok) return;
    } catch (_) {}
    try { window.open(u, "_blank"); } catch (_) {}
  }
  function renderPlan(sh, p) {
    if (!planDock || !p || !Array.isArray(p.steps)) return;
    if (!p.steps.length && !liveBrainData) return;
    planDockData = p;
    const total = Number(p.total) || p.steps.length;
    const done = Number(p.done) || 0, failed = Number(p.failed) || 0, cur = Number(p.running) || 0;
    const skipped = p.steps.filter((s) => s && s.status === "skipped").length;
    const handled = done + skipped;
    const pct = total ? Math.round((Math.min(total, handled) / total) * 100) : 0;
    const allDone = total > 0 && done >= total;
    const allHandled = total > 0 && handled >= total;
    const unf = String(turnUnfinishedReason || "");
    const lbSig = liveBrainData ? [
      Number(liveBrainData.phase || 1),
      Number(liveBrainData.wave_index || (liveBrainData.counts && liveBrainData.counts.wave_index) || 1),
      Number((liveBrainData.counts && liveBrainData.counts.evidence_total) || 0),
      Number((liveBrainData.counts && liveBrainData.counts.red_team_runs) || 0),
      Number((liveBrainData.counts && liveBrainData.counts.directions_deep) || 0),
    ] : null;
    const sig = JSON.stringify([p.title || "", total, done, cur, failed, skipped, pct, allDone, busy, unf, lbSig, p.steps.map((s) => [s.id, s.text, s.status, s.note || ""])]);
    if (planDockSig === sig) return;
    planDockSig = sig;
    const ico = { pending: "○", running: "◐", done: "✓", failed: "✗", skipped: "–" };
    // 0.46.2：skipped 是模型明确判断不需做的步骤，计入「已处理」口径，不再出现服务端已收尾但卡片写「还有 1 步未标记完成」的自相矛盾
    const _skTxt = skipped ? ("（含跳过 " + skipped + " 步）") : "";
    let headLabel = "任务计划";
    let stat = cur ? ("正在做第 " + cur + " / " + total + " 步 · " + handled + "/" + total + _skTxt)
      : (allHandled ? (busy ? ("已处理 " + total + " 步 · 收尾中")
                   : (unf ? ("未完成 · " + handled + "/" + total) : ("已完成 " + done + "/" + total)))
                   : (handled + "/" + total + " 步" + (busy ? " · 执行中" : "")));
    let miniActs = "";
    if (liveBrainData) {
      const lc = liveBrainData.counts || {};
      const lp = Number(liveBrainData.phase || 1);
      const lw = Number(liveBrainData.wave_index || lc.wave_index || 1);
      const le = Number(lc.evidence_total || 0);
      const lrt = Number(lc.red_team_runs || 0);
      headLabel = "P" + lp + " · 第" + lw + "波";
      stat = (busy ? "● " : "") + le + "证 · 红队" + lrt + "轮 · " + handled + "/" + total + "步";
      if (busy) miniActs = '<span class="plan-mini-acts"><button type="button" class="plan-mini-btn" id="dock-stage-btn" title="在左侧大屏打开实时作战室">大屏</button><button type="button" class="plan-mini-btn pri" id="dock-finalize-btn" title="立即基于当前研究大脑生成报告">成稿</button></span>';
      else miniActs = '<span class="plan-mini-acts"><button type="button" class="plan-mini-btn" id="dock-stage-btn" title="在左侧大屏打开作战室/报告">大屏</button></span>';
    }
    const rows = p.steps.map((s) => {
      const st = ico[s.status] ? s.status : "pending";
      return '<li class="plan-item ' + st + '" data-step="' + (Number(s.id) || 0) + '"><span class="plan-ico" aria-hidden="true">' + ico[st] + '</span><span class="plan-num">' + (Number(s.id) || 0) + '</span><span class="plan-txt">' + esc(s.text || "") + (s.note ? ('<span class="plan-note">' + esc(s.note) + '</span>') : "") + '</span></li>';
    }).join("");
    planDock.innerHTML = '<div class="plan-card' + (planDockOpen ? "" : " collapsed") + '"><div class="plan-hd"><button type="button" class="plan-toggle" aria-expanded="' + (planDockOpen ? "true" : "false") + '"><span class="plan-name">' + esc(headLabel) + '</span><span class="plan-stat">' + esc(stat) + '</span><span class="plan-pct">' + pct + '%</span><svg class="plan-chev" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>' + miniActs + '</div>' +
      '<div class="plan-body"' + (planDockOpen ? "" : ' hidden') + '><div class="plan-title">' + esc(p.title || "") + '</div><div class="plan-bar"><i style="width:' + pct + '%"></i></div><ol class="plan-list">' + rows + '</ol></div></div>';
    planDock.hidden = false;
    if (busy && turnStatusState === "running" && turnStatusEl) turnStatusEl.hidden = true;
    const dsb = planDock.querySelector("#dock-stage-btn");
    if (dsb) dsb.addEventListener("click", (e) => {
      e.stopPropagation();
      try { chrome.runtime.sendMessage({ type: "openResearchStage", url: stageUrlFor(convId), focus: true }).catch(() => {}); } catch (_) {}
    });
    const dfb = planDock.querySelector("#dock-finalize-btn");
    if (dfb) dfb.addEventListener("click", async (e) => {
      e.stopPropagation(); dfb.disabled = true; dfb.textContent = "成稿中…";
      try { await fetch(api("/api/ext/research/finalize"), { method: "POST", headers: hdr(), body: JSON.stringify({ conversation_id: convId, run_id: activeRunId }) }); }
      catch (_) { dfb.disabled = false; dfb.textContent = "成稿"; }
    });
    const tg = planDock.querySelector(".plan-toggle");
    if (tg) tg.addEventListener("click", () => {
      planDockOpen = !planDockOpen;
      const card = planDock.querySelector(".plan-card");
      const b = planDock.querySelector(".plan-body");
      if (b) b.hidden = !planDockOpen;
      tg.setAttribute("aria-expanded", planDockOpen ? "true" : "false");
      if (card) card.classList.toggle("collapsed", !planDockOpen);
    });
  }
  function updateExecSummary(sh, finalLabel) {
    const keys = Object.keys(sh.items);
    const total = keys.length;
    const elapsed = ((Date.now() - sh.t0) / 1000).toFixed(1) + "s";
    if (finalLabel) {
      sh.execTitle.textContent = finalLabel;
      sh.execMeta.textContent = elapsed;
    } else if (total > 0) {
      sh.execMeta.textContent = `${total} 步 · ${elapsed}`;
    }
  }
  let _lastFxSig = "";
  let _fxSessionOn = false;
  function syncPageFx(active, state, label, extra) {
    if (active) {
      const sig = `${state}|${label || ""}`;
      if (_fxSessionOn && sig === _lastFxSig) return;
      _fxSessionOn = true; _lastFxSig = sig;
    } else {
      if (!_fxSessionOn && !(extra && extra.force)) return;
      _fxSessionOn = false; _lastFxSig = "";
    }
    try {
      chrome.runtime.sendMessage(Object.assign({
        type: "fxSession",
        active: !!active,
        state: state || "thinking",
        label: label || "",
        tabId: (lastCtx && lastCtx.tab_id) || 0
      }, extra || {})).catch(() => {});
    } catch (_) {}
  }
  function agentState(state, label) {
    document.body.dataset.agentState = state;
    if (label) statusEl.textContent = label;
    if (busy && (state === "thinking" || state === "acting")) {
      syncPageFx(true, state, label);
    }
  }
  async function downloadArtifact(url, fname) {
    try {
      const r = await fetch(api(url), { headers: hdr() });
      if (!r.ok) throw new Error("HTTP " + r.status);
      const b = await r.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(b);
      a.download = fname || "artifact";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    } catch (e) {
      addMsg("err", "下载失败：" + ((e && e.message) || e));
    }
  }
  function svgToPngDownload(svgText, fname) {
    try {
      const blob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        const w = img.naturalWidth || 720, h = img.naturalHeight || 380;
        const cv = document.createElement("canvas");
        cv.width = w * 2; cv.height = h * 2;
        const ctx = cv.getContext("2d");
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, cv.width, cv.height);
        ctx.drawImage(img, 0, 0, cv.width, cv.height);
        cv.toBlob((pb) => {
          if (pb) {
            const a = document.createElement("a");
            a.href = URL.createObjectURL(pb);
            a.download = (fname || "chart") + ".png";
            a.click();
            setTimeout(() => URL.revokeObjectURL(a.href), 2000);
          }
          URL.revokeObjectURL(url);
        }, "image/png");
      };
      img.onerror = () => URL.revokeObjectURL(url);
      img.src = url;
    } catch (_) {}
  }
  // ---------------------------------------------------------------- 网页工作室卡片内嵌控制台（v0.39.0）
  const _studioCards = {};      // aid -> 卡片记录（复用卡片与实时状态）
  const _autoOpenedArt = new Set();
  let _artReqSeq = 0;
  const _artPending = {};

  function _sendToCardFrame(rec, cmdObj, timeoutMs = 240000) {
    return new Promise((resolve) => {
      if (!rec || !rec.fr || !rec.fr.contentWindow) { resolve({ ok: false, error: "预览尚未就绪" }); return; }
      const reqId = "sp" + (++_artReqSeq) + "_" + Math.random().toString(36).slice(2, 6);
      const timer = setTimeout(() => {
        if (!_artPending[reqId]) return;
        delete _artPending[reqId];
        resolve({ ok: false, error: "操作超时（" + Math.round(timeoutMs / 1000) + "s）" });
      }, timeoutMs);
      _artPending[reqId] = { rec, resolve, timer };
      try {
        rec.fr.contentWindow.postMessage(Object.assign({ ns: "yh-studio", type: "cmd", reqId }, cmdObj), "*");
      } catch (e) {
        clearTimeout(timer);
        delete _artPending[reqId];
        resolve({ ok: false, error: String((e && e.message) || e) });
      }
    });
  }

  function _studioLog(rec, text, cls) {
    if (!rec || !rec.logEl) return;
    rec.logEl.hidden = false;
    const d = document.createElement("div");
    d.className = "asl " + (cls || "");
    d.textContent = String(text || "").slice(0, 220);
    rec.logEl.appendChild(d);
    while (rec.logEl.children.length > 40) rec.logEl.removeChild(rec.logEl.firstChild);
    rec.logEl.scrollTop = rec.logEl.scrollHeight;
  }

  function _renderStudioTests(rec, rp) {
    if (!rec || !rec.testEl || !rp) return;
    rec.testEl.hidden = false;
    rec.testEl.innerHTML = "";
    const head = document.createElement("div");
    head.className = "art-st-sum " + (rp.all_pass ? "ok" : "warn");
    head.textContent = (rp.summary || ("通过 " + rp.passed + "/" + rp.total));
    rec.testEl.appendChild(head);
    (rp.tests || []).forEach((t) => {
      const row = document.createElement("div");
      row.className = "art-st-ti " + (t.pass ? "ok" : "bad");
      row.textContent = (t.pass ? "✓ " : "✗ ") + (t.name || t.kind || "测试") + (t.reason && !t.pass ? "" : "");
      row.title = t.reason || "";
      if (!t.pass && t.reason) {
        const rs = document.createElement("div");
        rs.className = "art-st-rs";
        rs.textContent = t.reason;
        row.appendChild(rs);
      }
      rec.testEl.appendChild(row);
    });
  }

  function onStudioCardEvent(rec, ev) {
    if (!rec || !ev) return;
    if (ev.version) {
      rec.version = ev.version;
      rec.vEl.textContent = "v" + ev.version;
    }
    if (ev.kind === "ready") {
      rec.ready = true;
      if (rec.pendingAfterReady) {
        const fn = rec.pendingAfterReady;
        rec.pendingAfterReady = null;
        setTimeout(fn, 120);
      }
      rec.stEl.textContent = "工作室已连接 · v" + (ev.version || rec.version);
    } else if (ev.kind === "log" || ev.kind === "task" || ev.kind === "ok" || ev.kind === "fail" || ev.kind === "saved" || ev.kind === "manual" || ev.kind === "pick" || ev.kind === "manual_start" || ev.kind === "round" || ev.kind === "phase" || ev.kind === "repair" || ev.kind === "merge" || ev.kind === "draft_save" || ev.kind === "error") {
      if (ev.text) {
        rec.stEl.textContent = String(ev.text).slice(0, 90);
        _studioLog(rec, ev.text, ev.kind === "fail" || ev.kind === "error" ? "bad" : (ev.kind === "ok" || ev.kind === "saved" ? "ok" : ""));
      }
    } else if (ev.kind === "plan") {
      rec.stEl.textContent = "AI 方案：" + String(ev.summary || "").slice(0, 40);
      _studioLog(rec, "方案（" + (ev.roles || []).length + " 光标 / " + (ev.testCount || 0) + " 测试）：" + (ev.summary || ""), "hi");
    } else if (ev.kind === "selection" && ev.item) {
      const list = Array.isArray(ev.selections) ? ev.selections : [ev.item];
      rec.chipsEl.innerHTML = "";
      list.forEach((it, idx) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "art-chip";
        chip.textContent = "🎯 " + (it.text || it.tag || it.selector).slice(0, 14) + " ×";
        chip.title = it.selector + "（点击从上下文移除）";
        chip.addEventListener("click", () => {
          const next = list.filter((_, j) => j !== idx);
          rec.chipsEl.innerHTML = "";
          _sendToCardFrame(rec, { cmd: "clearSelection" }, 5000);
          next.forEach((x) => {
            // 简化：逐个移除由下方重设
          });
          if (next.length) _sendToCardFrame(rec, { cmd: "setSelectionList", selections: next }, 5000).then(() => {
            next.forEach((nIt) => addChipOnly(rec, nIt));
          });
        });
        rec.chipsEl.appendChild(chip);
      });
      rec.chipsEl.hidden = !list.length;
      rec.stEl.textContent = "已选中 " + list.length + " 个元素，输入修改要求后点「发送修改」";
    } else if (ev.kind === "test_report" && ev.report) {
      _renderStudioTests(rec, ev.report);
    } else if (ev.kind === "done") {
      rec.busy = false;
      rec.bGo.disabled = false;
      rec.bGo.textContent = "发送修改";
      const r = ev.report || {};
      const tp = r.test_report || ev.test_report || null;
      rec.stEl.textContent = (ev.ok ? "✅ " : "⚠ ") + (r.summary || (ev.ok ? "修改完成" : (ev.error || "未完成"))) + " · v" + rec.version;
      if (tp) _renderStudioTests(rec, tp);
      if (ev.ok) loadCardFrameHtml(rec, true);
      // 通知该会话若已打开大舞台，也同步版本展示
      if (rec.isAutoOpenedTab && rec.tabId) { /* tab 内控制器自己更新 */ }
    } else if (ev.kind === "external_update") {
      rec.stEl.textContent = "检测到新版本 v" + (ev.to_version || ev.version) + "，已自动刷新预览";
      loadCardFrameHtml(rec, true);
    }
  }

  function addChipOnly(rec, it) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "art-chip";
    chip.textContent = "🎯 " + (it.text || it.tag || it.selector || "元素").slice(0, 14) + " ×";
    chip.title = it.selector || "";
    chip.addEventListener("click", () => { _sendToCardFrame(rec, { cmd: "removeSelection", selector: it.selector }, 5000); chip.remove(); });
    rec.chipsEl.appendChild(chip);
    rec.chipsEl.hidden = false;
  }

  window.addEventListener("message", (ev) => {
    const d = ev.data;
    if (!d || d.ns !== "yh-studio" || d.type !== "apiReq" || !d.reqId) return;
    let isOurs = false;
    for (const k of Object.keys(_studioCards)) { const r = _studioCards[k]; if (r.fr && r.fr.contentWindow === ev.source) { isOurs = true; break; } }
    if (!isOurs) return;
    const path = String(d.path || "");
    const reply = (obj) => { try { ev.source.postMessage(Object.assign({ ns: "yh-studio", type: "apiResp", reqId: d.reqId }, obj), "*"); } catch (_) {} };
    if (path.indexOf("/api/ext/") !== 0) { reply({ status: 403, text: "", data: { ok: false, error: "forbidden_path" } }); return; }
    const init = { method: d.method || "GET", headers: hdr(), cache: "no-store" };
    if (d.body !== undefined && init.method !== "GET") init.body = typeof d.body === "string" ? d.body : JSON.stringify(d.body);
    fetch(api(path), init).then(async (resp) => {
      const text = await resp.text();
      let data = null; try { data = JSON.parse(text); } catch (_) {}
      reply({ status: resp.status, text, data });
    }).catch((e) => reply({ status: 0, text: "", data: { ok: false, error: String((e && e.message) || e) } }));
  });
  window.addEventListener("message", (ev) => {
    const d = ev.data;
    if (!d || d.ns !== "yh-studio" || d.type !== "swReq" || !d.reqId) return;
    let isOurs = false;
    for (const k of Object.keys(_studioCards)) { const r = _studioCards[k]; if (r.fr && r.fr.contentWindow === ev.source) { isOurs = true; break; } }
    if (!isOurs) return;
    const replySw = (data) => { try { ev.source.postMessage({ ns: "yh-studio", type: "swResp", reqId: d.reqId, data }, "*"); } catch (_) {} };
    try {
      chrome.runtime.sendMessage(d.msg || {}, (resp) => {
        const err = chrome.runtime.lastError;
        replySw(err ? { ok: false, error: String(err.message || err) } : resp);
      });
    } catch (e) { replySw({ ok: false, error: String((e && e.message) || e) }); }
  });
  window.addEventListener("message", (ev) => {
    const d = ev.data;
    if (!d || d.ns !== "yh-studio") return;
    if (d.type === "resp" && d.reqId && _artPending[d.reqId]) {
      const p = _artPending[d.reqId];
      if (ev.source !== p.rec.fr.contentWindow) return;
      delete _artPending[d.reqId];
      clearTimeout(p.timer);
      p.resolve(d.result);
      return;
    }
    if (d.type === "event" && d.event) {
      for (const k of Object.keys(_studioCards)) {
        const r = _studioCards[k];
        if (r.fr && r.fr.contentWindow === ev.source) { onStudioCardEvent(r, d.event); return; }
      }
    }
  });

  async function loadCardFrameHtml(rec, forceReload) {
    if (!rec || !rec.fr || !rec.art || !rec.art.url) return;
    const seq = ++rec.loadSeq;
    try {
      const resp = await fetch(api(rec.art.url) + (api(rec.art.url).includes("?") ? "&" : "?") + "_t=" + Date.now(), { headers: hdr(), cache: "no-store" });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const raw = await resp.text();
      if (seq !== rec.loadSeq && !forceReload) return;
      const doc = new DOMParser().parseFromString(raw, "text/html");
      if (!doc.querySelector("base")) {
        const base = doc.createElement("base");
        const u = new URL(api(rec.art.url), location.href);
        base.href = u.origin + "/";
        doc.head.insertBefore(base, doc.head.firstChild);
      }
      if (!doc.querySelector('script[data-yh-studio-loader]')) {
        const sc = doc.createElement("script");
        sc.src = chrome.runtime.getURL("artifact_studio_page.js");
        sc.setAttribute("data-yh-studio-loader", "1");
        doc.body.appendChild(sc);
      }
      const html = "<!DOCTYPE html>\n" + doc.documentElement.outerHTML;
      rec.vEl.textContent = "v" + (rec.version || 1);
      fr_assign_srcdoc(rec.fr, html);
    } catch (e) {
      rec.stEl.textContent = "预览加载失败：" + String((e && e.message) || e).slice(0, 80);
    }
  }
  function fr_assign_srcdoc(fr, html) {
    // 若 srcdoc 相同但需强制刷新，先置空再下一拍写入
    if (fr.srcdoc === html) {
      fr.srcdoc = html;
      try { fr.contentWindow.location.reload(); } catch (_) { fr.removeAttribute("srcdoc"); setTimeout(() => { fr.srcdoc = html; }, 40); }
      return;
    }
    fr.srcdoc = html;
  }

  function buildStudioConsole(card, art, rec) {
    const box = el('<div class="art-studio"><div class="art-st-bar"><span class="art-st-tag">🎬 工作室</span><span class="art-st-st"></span></div><textarea class="art-st-ta" rows="2" placeholder="说一句话修改网页，例如：把主按钮改成橙色渐变，并测试点击后数字+1"></textarea><div class="art-st-row"></div><div class="art-chips" hidden></div><div class="art-st-tests" hidden></div><div class="art-st-log" hidden></div><div class="art-st-vers" hidden></div></div>');
    rec.stEl = box.querySelector(".art-st-st");
    rec.taEl = box.querySelector(".art-st-ta");
    rec.chipsEl = box.querySelector(".art-chips");
    rec.testEl = box.querySelector(".art-st-tests");
    rec.logEl = box.querySelector(".art-st-log");
    rec.versEl = box.querySelector(".art-st-vers");
    rec.stEl.textContent = "正在连接页面工作室…";
    const row = box.querySelector(".art-st-row");
    const ckMulti = el('<label class="art-ck" title="开启后 AI 拆成多个角色，多个彩色光标并行修改"><input type="checkbox" checked>多光标</label>');
    const ckTrusted = el('<label class="art-ck" title="使用 CDP 真实鼠标事件测试（顶部出现调试条可 Esc 关闭）"><input type="checkbox">真实点击测试</label>');
    const bPick = el('<button type="button" class="art-btn">🎯 点选</button>');
    bPick.addEventListener("click", () => { _sendToCardFrame(rec, { cmd: "pick" }, 8000).then((r) => { if (r && !r.ok) rec.stEl.textContent = "点选未就绪：" + (r.error || ""); }); });
    const bEdit = el('<button type="button" class="art-btn">✏️ 改字</button>');
    bEdit.addEventListener("click", () => { _sendToCardFrame(rec, { cmd: "toggleManualEdit" }, 8000); });
    const bRunTest = el('<button type="button" class="art-btn" title="不修改网页，仅测试页面按钮/布局/报错">▶ 测试</button>');
    bRunTest.addEventListener("click", async () => {
      rec.stEl.textContent = "正在运行页面测试…";
      const r = await _sendToCardFrame(rec, { cmd: "runTests" }, 60000);
      if (r && r.report) _renderStudioTests(rec, r.report);
      else if (r && !r.ok) rec.stEl.textContent = "测试未运行：" + (r.error || "");
    });
    const bSave = el('<button type="button" class="art-btn" title="立即保存为新版本">💾</button>');
    bSave.addEventListener("click", () => _sendToCardFrame(rec, { cmd: "save", note: "侧栏手动保存" }, 45000));
    const bGo = el('<button type="button" class="art-btn pri bGo">发送修改</button>');
    bGo.addEventListener("click", async () => {
      const ins = rec.taEl.value.trim();
      if (!ins) { rec.taEl.focus(); return; }
      if (rec.busy) return;
      rec.busy = true;
      rec.bGo.disabled = true;
      rec.bGo.textContent = "执行中…";
      rec.stEl.textContent = "已发送给工作室，正在规划与修改…";
      rec.logEl.innerHTML = "";
      _studioLog(rec, "你：" + ins, "hi");
      const r = await new Promise((resolve) => {
        const timer = setTimeout(() => resolve({ ok: false, error: "运行超时（可在大舞台继续查看）" }), 460000);
        try {
          chrome.runtime.sendMessage({
            type: "studioRunOnTab", artifactId: rec.art.id,
            payload: {
              cmd: "run", instruction: ins, wait: true,
              multiCursor: ckMulti.querySelector("input").checked,
              trustedTests: ckTrusted.querySelector("input").checked,
            },
          }, (resp) => {
            clearTimeout(timer);
            const err = chrome.runtime.lastError;
            resolve(err ? { ok: false, error: String(err.message || err) } : resp);
          });
        } catch (e) { clearTimeout(timer); resolve({ ok: false, error: String((e && e.message) || e) }); }
      });
      rec.busy = false;
      rec.bGo.disabled = false;
      rec.bGo.textContent = "发送修改";
      if (r && r.test_report) _renderStudioTests(rec, r.test_report);
      rec.stEl.textContent = r && r.ok ? ("✅ 完成 · v" + (r.version || rec.version)) : ("⚠ " + ((r && (r.summary || r.error)) || "未完成，请查看日志"));
    });
    rec.bGo = bGo;
    row.append(ckMulti, ckTrusted, bPick, bEdit, bRunTest, bSave, bGo);
    return box;
  }

  function renderVersionList(rec) {
    rec.versEl.hidden = false;
    rec.versEl.innerHTML = '<div class="art-v-loading">加载中…</div>';
    fetch(api("/api/ext/artifact/versions?id=" + rec.art.id), { headers: hdr() }).then((r) => r.json()).then((d) => {
      rec.versEl.innerHTML = "";
      if (!d || !d.ok || !Array.isArray(d.versions)) { rec.versEl.textContent = "无法加载版本历史"; return; }
      d.versions.slice().reverse().forEach((v) => {
        const row = el('<div class="art-v-row"><div class="art-v-meta"><b></b><span></span></div><button type="button" class="art-btn">回退</button></div>');
        row.querySelector("b").textContent = "v" + v.version + (Number(v.version) === Number(d.current) ? "（当前）" : "");
        row.querySelector("span").textContent = String(v.note || "").slice(0, 40);
        const btn = row.querySelector("button");
        if (Number(v.version) === Number(d.current)) btn.disabled = true;
        btn.addEventListener("click", async () => {
          btn.disabled = true; btn.textContent = "…";
          try {
            const rr = await fetch(api("/api/ext/artifact/rollback"), {
              method: "POST", headers: hdr(),
              body: JSON.stringify({ id: rec.art.id, target_version: v.version }),
            }).then((x) => x.json());
            if (rr && rr.ok) {
              rec.version = rr.version;
              rec.vEl.textContent = "v" + rr.version;
              renderVersionList(rec);
              loadCardFrameHtml(rec, true);
            } else { btn.textContent = "失败"; btn.disabled = false; }
          } catch (_) { btn.textContent = "失败"; btn.disabled = false; }
        });
        rec.versEl.appendChild(row);
      });
    }).catch(() => { rec.versEl.textContent = "版本历史请求失败"; });
  }
  function renderArtifact(sh, art) {
    if (!art || typeof art !== "object") return;
    let wrap = sh.root.querySelector(".art-wrap");
    if (!wrap) { wrap = el('<div class="art-wrap"></div>'); sh.root.insertBefore(wrap, sh.foot); }
    const kind = String(art.kind || "html");
    const kindLabel = kind === "chart" ? "图表" : kind === "excel" ? "Excel" : kind === "report" ? "报表" : "HTML";
    const aid = String(art.id || "");
    const isHtmlKind = kind !== "chart" && kind !== "excel" && !!art.url;

    const isReadonlyReport = isHtmlKind && !!art.readonly_report;

    // 同一 aid 的卡片已存在 → 原地复用并移动到新气泡容器，更新版本与预览，不重复 append、不闪动（v0.39.0）
    if (!isReadonlyReport && isHtmlKind && aid && _studioCards[aid] && _studioCards[aid].card && _studioCards[aid].card.isConnected) {
      const rec = _studioCards[aid];
      rec.rootEl = sh.root;
      if (rec.card.parentElement !== wrap) wrap.appendChild(rec.card);
      rec.art = Object.assign({}, rec.art, art);
      rec.titleEl.textContent = rec.art.title || kindLabel;
      if (art.version) rec.version = Number(art.version);
      rec.vEl.textContent = "v" + (rec.version || 1);
      rec.metaEl.textContent = `v${rec.version || 1} · ` + (rec.art.bytes ? (rec.art.bytes / 1024).toFixed(1) + " KB · " : "") + "可实时改字 / 点选 / 一句话修改";
      if (!rec.busy) loadCardFrameHtml(rec, false);
      emitArtifactAutoOpen(rec.art);
      return;
    }

    const card = el(`<div class="art-card ${esc(kind)}"><div class="art-hd"><div class="art-hd-l"><span class="art-badge">${esc(kindLabel)}</span><span class="art-title"></span></div><div class="art-hd-r"></div></div><div class="art-body"></div><div class="art-acts"></div></div>`);
    const titleEl = card.querySelector(".art-title"), bodyEl = card.querySelector(".art-body"), actsEl = card.querySelector(".art-acts"), hdR = card.querySelector(".art-hd-r");
    titleEl.textContent = art.title || kindLabel;
    titleEl.title = art.title || "";
    const fbase = String(art.filename_base || art.id || kind).replace(/[\\/:*?"<>|]+/g, "_");
    if (isReadonlyReport) {
      // 深度调研成品报告：干净只读卡片，不自动挂载「运营工作室 v1」控制台遮挡正文（v0.52.0 / fixed v0.55.0）
      card.querySelector(".art-badge").textContent = "深度报告";
      const meta = el('<div class="art-meta"></div>');
      meta.textContent = (art.bytes ? (art.bytes / 1024).toFixed(1) + " KB · " : "") + "杂志级只读报告 · 支持目录跳转 / 明暗切换 / 引用悬浮预览";
      bodyEl.appendChild(meta);
      const fr = el('<iframe class="art-frame" hidden sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-popups"></iframe>');
      bodyEl.appendChild(fr);
      let loaded = false;
      const bOpenClean = el('<button type="button" class="art-btn pri">全屏阅读报告 ↗</button>');
      bOpenClean.addEventListener("click", () => {
        try { chrome.tabs.create({ url: api(art.url) }); } catch (_) { window.open(api(art.url), "_blank"); }
      });
      const bStudio = el('<button type="button" class="art-btn">打开工作室精修</button>');
      bStudio.addEventListener("click", async () => {
        try { await chrome.runtime.sendMessage({ type: "studioOpen", url: api(art.url), artifactId: aid, focus: true }); } catch (_) {}
      });
      const bPrevClean = el('<button type="button" class="art-btn">侧栏预览</button>');
      bPrevClean.addEventListener("click", () => {
        const show = fr.hidden;
        if (show && !loaded) { fr.src = api(art.url); loaded = true; }
        fr.hidden = !show;
        bPrevClean.textContent = show ? "收起预览" : "侧栏预览";
      });
      actsEl.append(bOpenClean, bStudio, bPrevClean);
      if (art.download_url) {
        const bDown = el('<button type="button" class="art-btn">下载 HTML</button>');
        bDown.addEventListener("click", () => downloadArtifact(art.download_url, fbase + ".html"));
        actsEl.appendChild(bDown);
      }
      wrap.appendChild(card);
      scrollBottom();
      return;
    }
    if (kind === "chart" && art.svg) {
      const box = el('<div class="art-svg-box"></div>');
      box.innerHTML = art.svg;
      box.addEventListener("click", () => {
        const u = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(art.svg);
        openLightbox(u);
      });
      bodyEl.appendChild(box);
      const bPng = el('<button type="button" class="art-btn pri">下载 PNG</button>');
      bPng.addEventListener("click", () => svgToPngDownload(art.svg, fbase));
      const bSvg = el('<button type="button" class="art-btn">下载 SVG</button>');
      bSvg.addEventListener("click", () => {
        if (art.svg_url) downloadArtifact(art.svg_url, fbase + ".svg");
        else { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([art.svg], { type: "image/svg+xml;charset=utf-8" })); a.download = fbase + ".svg"; a.click(); }
      });
      actsEl.append(bPng, bSvg);
      if (art.url) {
        const bOpen = el('<button type="button" class="art-btn">交互查看 ↗</button>');
        bOpen.addEventListener("click", () => { try { chrome.tabs.create({ url: api(art.url) }); } catch (_) { window.open(api(art.url), "_blank"); } });
        actsEl.appendChild(bOpen);
      }
    } else if (kind === "excel") {
      const meta = el('<div class="art-meta"></div>');
      meta.textContent = `${art.sheet_count || 1} 个工作表 · 共 ${art.total_rows || 0} 行${art.bytes ? " · " + (art.bytes / 1024).toFixed(1) + " KB" : ""}`;
      bodyEl.appendChild(meta);
      const ph = Array.isArray(art.preview_headers) ? art.preview_headers : [];
      const pr = Array.isArray(art.preview_rows) ? art.preview_rows : [];
      if (ph.length || pr.length) {
        const sc = el('<div class="art-tbl-scroll"><table class="art-tbl"><thead></thead><tbody></tbody></table></div>');
        if (ph.length) {
          const tr = document.createElement("tr");
          ph.forEach((h) => { const th = document.createElement("th"); th.textContent = String(h); tr.appendChild(th); });
          sc.querySelector("thead").appendChild(tr);
        }
        pr.forEach((row) => {
          const tr = document.createElement("tr");
          (Array.isArray(row) ? row : [row]).forEach((c) => { const td = document.createElement("td"); td.textContent = String(c); tr.appendChild(td); });
          sc.querySelector("tbody").appendChild(tr);
        });
        bodyEl.appendChild(sc);
      }
      const bXlsx = el('<button type="button" class="art-btn pri">下载 Excel (.xlsx)</button>');
      bXlsx.addEventListener("click", () => art.download_url && downloadArtifact(art.download_url, fbase + ".xlsx"));
      const bCsv = el('<button type="button" class="art-btn">下载 CSV</button>');
      bCsv.addEventListener("click", () => art.csv_url && downloadArtifact(art.csv_url, fbase + ".csv"));
      actsEl.append(bXlsx, bCsv);
    } else {
      // HTML / 报表：侧栏内直接展开可见 + 内嵌工作室控制台 + 版本徽标 + 多方案对比/历史（v0.39.0）
      const vPill = el('<span class="art-ver-pill">v' + (art.version || 1) + '</span>');
      hdR.appendChild(vPill);
      const autoBtn = el('<button type="button" class="art-btn art-auto-btn" title="新生成网页时自动在浏览器打开工作室大舞台">自动打开</button>');
      hdR.appendChild(autoBtn);
      const meta = el('<div class="art-meta"></div>');
      meta.textContent = `v${art.version || 1} · ` + (art.bytes ? (art.bytes / 1024).toFixed(1) + " KB · " : "") + "可实时改字 / 点选 / 一句话修改";
      bodyEl.appendChild(meta);
      const fr = el('<iframe class="art-frame studio" sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-popups"></iframe>');
      fr.name = "yh-studio-embed:" + aid;
      bodyEl.appendChild(fr);

      const rec = { art, card, rootEl: sh.root, fr, titleEl, metaEl: meta, vEl: vPill, autoBtn, version: Number(art.version || 1), loadSeq: 0, ready: false, busy: false, isAutoOpenedTab: false };
      const studioBox = buildStudioConsole(card, art, rec);
      bodyEl.appendChild(studioBox);

      const bPrev = el('<button type="button" class="art-btn">收起预览</button>');
      bPrev.addEventListener("click", () => {
        const show = fr.hidden;
        fr.hidden = !show;
        studioBox.hidden = !show;
        bPrev.textContent = show ? "展开预览" : "收起预览";
      });
      actsEl.appendChild(bPrev);

      const bStage = el('<button type="button" class="art-btn pri">打开工作室 ↗</button>');
      bStage.addEventListener("click", async () => {
        try { await chrome.runtime.sendMessage({ type: "studioOpen", url: api(art.url), artifactId: aid, focus: true }); } catch (_) {}
      });
      actsEl.appendChild(bStage);

      const bLab = el('<button type="button" class="art-btn" title="并排生成 3 个风格方案同时改并测试，挑选最满意的一个">多方案对比</button>');
      bLab.addEventListener("click", async () => {
        try { await chrome.runtime.sendMessage({ type: "studioOpenLab", artifactId: aid }); } catch (_) {}
      });
      actsEl.appendChild(bLab);

      const bHist = el('<button type="button" class="art-btn" title="查看历史版本并一键回退">历史</button>');
      bHist.addEventListener("click", () => {
        if (rec.versEl.hidden) renderVersionList(rec);
        else rec.versEl.hidden = true;
      });
      actsEl.appendChild(bHist);

      if (art.download_url) {
        const bDown = el('<button type="button" class="art-btn">下载 HTML</button>');
        bDown.addEventListener("click", () => downloadArtifact(art.download_url, fbase + ".html"));
        actsEl.appendChild(bDown);
      }

      const syncAutoBtn = () => {
        chrome.storage.local.get({ artifactAutoOpen: true }, (st) => {
          autoBtn.classList.toggle("on", st.artifactAutoOpen !== false);
          autoBtn.textContent = st.artifactAutoOpen !== false ? "自动打开:开" : "自动打开:关";
        });
      };
      autoBtn.addEventListener("click", () => {
        chrome.storage.local.get({ artifactAutoOpen: true }, (st) => {
          const next = st.artifactAutoOpen === false;
          chrome.storage.local.set({ artifactAutoOpen: next }, syncAutoBtn);
        });
      });
      syncAutoBtn();

      _studioCards[aid] = rec;
      wrap.appendChild(card);
      loadCardFrameHtml(rec, false);
      emitArtifactAutoOpen(art);
      scrollBottom();
      return;
    }
    wrap.appendChild(card);
    scrollBottom();
  }

  function emitArtifactAutoOpen(art) {
    if (!art || !art.id || !art.url) return;
    const key = String(art.id);
    if (_autoOpenedArt.has(key)) return;
    chrome.storage.local.get({ artifactAutoOpen: true }, (st) => {
      if (st.artifactAutoOpen === false) return;
      if (_autoOpenedArt.has(key)) return;
      _autoOpenedArt.add(key);
      try { chrome.runtime.sendMessage({ type: "studioOpen", url: api(art.url), artifactId: key, focus: true }); } catch (_) {}
    });
  }

  function renderImages(sh, images, prompt) {
    let gallery = sh.root.querySelector(".gen-images");
    if (!gallery) { gallery = el(`<div class="gen-images"></div>`); sh.root.insertBefore(gallery, sh.foot); }
    for (const item of images || []) {
      if (!item || !/^\/api\/ext\/duck\/image\?id=[a-f0-9]+$/i.test(item.url || "")) continue;
      const card = el(`<figure class="gen-card"><div class="gen-loading">图片加载中…</div><img alt=""><figcaption><span class="gen-name"></span><span class="gen-meta"></span><span class="gen-acts"></span></figcaption></figure>`);
      gallery.appendChild(card);
      const img = card.querySelector("img"), name = card.querySelector(".gen-name"), meta = card.querySelector(".gen-meta"), acts = card.querySelector(".gen-acts");
      const imgTag = PROFILE.imageTag || "AI 图片";
      name.textContent = item.name || (imgTag + " 图片"); name.title = prompt || item.name || "";
      meta.textContent = imgTag + (item.bytes ? " · " + (item.bytes / 1024).toFixed(1) + " KB" : "");
      img.alt = prompt || item.name || (imgTag + " 生成图片");
      fetch(api(item.url), { headers: hdr() }).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.blob(); }).then((blob) => {
        const url = URL.createObjectURL(blob);
        img.src = url; card.classList.add("ready");
        const open = el(`<a target="_blank" rel="noopener">打开</a>`); open.href = url;
        const down = el(`<a download="">下载</a>`); down.href = url; down.download = item.name || "generated-image.png";
        img.addEventListener("click", () => openLightbox(url));
        acts.append(open, down);
      }).catch((e) => { card.querySelector(".gen-loading").textContent = "图片加载失败：" + e.message; card.classList.add("load-error"); });
    }
    scrollBottom();
  }
  function renderShot(sh, data) {
    const src = String((data && data.image) || "");
    if (!/^data:image\/(jpeg|png|webp);base64,/i.test(src)) return;
    let gallery = sh.root.querySelector(".gen-images");
    if (!gallery) { gallery = el(`<div class="gen-images"></div>`); sh.root.insertBefore(gallery, sh.foot); }
    const card = el(`<figure class="gen-card shot-card"><img alt="网页截图（带编号标注）"><figcaption><span class="gen-name"></span><span class="gen-meta"></span><span class="gen-acts"></span></figcaption></figure>`);
    gallery.appendChild(card);
    const img = card.querySelector("img"); img.src = src; img.alt = "网页截图（Set-of-Mark 编号 " + ((data && data.marks) || []).length + " 个）";
    if (data && data.label && !((data.marks) || []).length) {
      const stp = data.step != null ? (" · 步骤 " + (Number(data.step) + 1)) : "";
      img.alt = String(data.label) + stp;
      card.querySelector(".gen-name").textContent = String(data.label).slice(0, 60);
      card.querySelector(".gen-meta").textContent = (data.url ? String(data.url).slice(0, 96) + " · " : "") + "页面实拍（未标注编号）";
      if (data.fail) {
        card.classList.add("shot-fail");
        card.querySelector(".gen-meta").textContent = "未成功截图/动作异常" + (data.url ? " · " + String(data.url).slice(0, 80) : "") + (data.shot_saved ? " · 已存 " + data.shot_saved : "");
      }
    } else if (data && data.step != null && !((data.marks) || []).length) {
      img.alt = "动作后的页面截图（步骤 " + (Number(data.step) + 1) + "）";
      card.querySelector(".gen-name").textContent = "动作截图 · 步骤 " + (Number(data.step) + 1);
      card.querySelector(".gen-meta").textContent = "动作执行后的页面截图（未标注编号）";
      if (data.fail) {
        img.alt = "动作失败时的页面截图（步骤 " + (Number(data.step) + 1) + "）";
        card.classList.add("shot-fail");
        card.querySelector(".gen-name").textContent = "失败截图 · 步骤 " + (Number(data.step) + 1);
        card.querySelector(".gen-meta").textContent = "目标未找到 / 被遮挡 / 写入未生效 时的页面截图" + (data.shot_saved ? " · 已存 " + data.shot_saved : "");
      }
    } else {
      card.querySelector(".gen-name").textContent = "截图标注 · " + ((data && (data.title || data.url)) || "");
      card.querySelector(".gen-meta").textContent = ((data && data.marks) || []).length + " 个编号元素（编号=点击 index，按重要性排序）" + ((data && data.unmarked) ? "；另有 " + data.unmarked + " 个未标注" : "");
    }
    const open = el(`<a target="_blank" rel="noopener">查看大图</a>`); open.href = src;
    card.querySelector(".gen-acts").append(open);
    scrollBottom();
  }
  function addShotMsg(data) {
    const src = String((data && data.image) || "");
    const r = (data && data.rect) || {};
    const wrap = el(`<div class="msg user shot-msg"><img alt="圈选区域"><span></span></div>`);
    if (/^data:image\/(jpeg|png|webp);base64,/i.test(src)) wrap.querySelector("img").src = src; else wrap.querySelector("img").remove();
    wrap.querySelector("span").textContent = `圈选区域 ${Math.round(r.w || 0)}×${Math.round(r.h || 0)}（位置 ${Math.round(r.x || 0)},${Math.round(r.y || 0)}）`;
    msgs.appendChild(wrap); scrollBottom();
  }

  // ------------------------------------------------------------------ L2 动作确认 & 人机验证接管
  const CONFIRM_TOOLS = /^(browser_click|browser_type)$/;
  let pendingConfirm = null;
  let ghostShown = false;
  let pendingRegion = null;
  function updateRegionChip() {
    if (!pendingRegion) { regionChip.hidden = true; return; }
    regionChip.hidden = false;
    const r = pendingRegion.rect || {};
    regionLabel.textContent = `已圈选 ${Math.round(r.w || 0)}×${Math.round(r.h || 0)}`;
    if (/^data:image\/(jpeg|png|webp);base64,/i.test(pendingRegion.image || "")) {
      regionThumb.src = pendingRegion.image; regionThumb.style.display = "";
    } else {
      regionThumb.style.display = "none";
    }
  }
  regionClear.addEventListener("click", () => { pendingRegion = null; updateRegionChip(); });

  function ghost(phase, action, extra) {
    ghostShown = (phase === "show");
    const tabId = (action && action.args && action.args.tab_id) || (lastCtx && lastCtx.tab_id) || 0;
    try { return chrome.runtime.sendMessage({ type: "ghost", phase, tab_id: tabId, action, dismiss: !!(extra && extra.dismiss) }).catch(() => ({})); }
    catch (_) { return Promise.resolve({}); }
  }
  function confirmCard(sh, data) {
    ensureExecVisible(sh);
    sh.execGroup.classList.remove("collapsed");
    sh.execHd.setAttribute("aria-expanded", "true");
    sh.execTitle.textContent = "等待你的确认…";
    pendingConfirm = data;
    const a = data.args || {};
    const isType = data.tool === "browser_type";
    const where = a.selector ? `目标：<code>${esc(String(a.selector))}</code>` : (a.index ? `目标：快照第 <b>${esc(String(a.index))}</b> 项` : (a.text && !isType ? `目标：含「${esc(String(a.text).slice(0, 40))}」的元素` : "目标：页面上框出的元素"));
    const detail = isType
      ? `在输入框输入：<b>${esc(String(a.text || "").slice(0, 120))}</b>${a.submit ? "，然后<b>提交表单</b>" : "（不提交）"}<br>${where}`
      : `点击页面元素：<b>${esc(String(a.text || a.selector || ("快照第 " + (a.index || "?") + " 项")))}</b><br>${where}`;
    const card = el(`<div class="confirm"><div class="confirm-h">需要你确认</div><div class="confirm-b">${detail}</div>
      <div class="confirm-acts"><button class="cbtn deny" type="button">拒绝</button><button class="cbtn once" type="button">允许一次</button><button class="cbtn sess" type="button">本次会话都允许</button></div>
      <div class="confirm-t">${Math.round(data.timeout || 120)} 秒内未处理按拒绝计</div></div>`);
    sh.procs.appendChild(card); scrollBottom();
    ghost("show", { tool: data.tool, args: a });
    const decide = async (d) => {
      card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      card.classList.add(d === "deny" ? "denied" : "allowed");
      card.querySelector(".confirm-t").textContent = d === "deny" ? "已拒绝" : (d === "allow_session" ? "已允许（本次会话同类操作不再询问）" : "已允许");
      try { await fetch(api("/api/ext/ai/decision"), { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify({ id: data.id, decision: d }) }); } catch (_) {}
      ghost("hide", null, { dismiss: d === "deny" });
      pendingConfirm = null;
      agentState(d === "deny" ? "thinking" : "acting", d === "deny" ? "已拒绝，正在收尾…" : "正在执行…");
    };
    card.querySelector(".deny").addEventListener("click", () => decide("deny"));
    card.querySelector(".once").addEventListener("click", () => decide("allow"));
    card.querySelector(".sess").addEventListener("click", () => decide("allow_session"));
  }
  function _renderHardCooldownCard(sh, data, card) {
    card.classList.add("hard-cooldown");
    card.style.cssText = "border:1.5px solid rgba(220,38,38,.45);background:linear-gradient(180deg,rgba(254,242,242,.95),rgba(255,255,255,.95));border-radius:12px;padding:12px;margin:8px 0;";
    const host = String(data.host || "");
    const rawMsg = data.message || "检测到平台硬风控/限制访问提示，已自动开启保护性冷却。";
    const fallbackUntil = Date.now() + (Number(data.cooldown_sec || 1200) * 1000);
    const until = Number(data.cooldown_until || fallbackUntil);
    card.innerHTML = `
      <div style="display:flex;gap:10px;align-items:flex-start">
        <div style="font-size:22px;line-height:1">🛡️</div>
        <div style="flex:1;min-width:0;color:#7f1d1d">
          <b style="font-size:13.5px;color:#991b1b">已触发平台硬风控 · 自动冷却保护</b>
          <p style="margin:6px 0;font-size:12px;line-height:1.55;color:#7f1d1d">${esc(rawMsg)}</p>
          <div style="font-size:11.5px;color:#991b1b">保护站点：<code>${esc(host || "当前站点")}</code></div>
          <div class="ho-cd-timer" style="font-size:13px;font-weight:700;margin:6px 0;color:#b91c1c">冷却剩余 --:--</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
            <button type="button" class="ho-cd-wait" disabled style="padding:5px 10px;border-radius:8px;border:1px solid #fca5a5;background:#fee2e2;color:#991b1b;font-size:11.5px">冷却倒计时中（自动锁定）</button>
            <button type="button" class="ho-cd-release" style="padding:5px 10px;border-radius:8px;border:1px solid #dc2626;background:#dc2626;color:#fff;font-size:11.5px;cursor:pointer">我已了解风险 · 解除冷却并继续</button>
          </div>
        </div>
      </div>`;
    sh.procs.appendChild(card);
    if (!sh.execGroup.hidden) { sh.execGroup.classList.remove("collapsed"); sh.execHd.setAttribute("aria-expanded", "true"); }
    proc(sh, "hard-cooldown-" + Date.now(), "硬风控保护性冷却 · 自动点击已锁定", "needs_human", null);
    const timerEl = card.querySelector(".ho-cd-timer");
    const relBtn = card.querySelector(".ho-cd-release");
    const tick = () => {
      if (card.dataset.done === "1") return;
      const rem = Math.max(0, until - Date.now());
      const mm = String(Math.floor(rem / 60000)).padStart(2, "0"), ss = String(Math.floor((rem % 60000) / 1000)).padStart(2, "0");
      timerEl.textContent = rem > 0 ? ("冷却剩余 " + mm + ":" + ss + "（期间禁止一切自动点击与接口重放）") : "冷却倒计时已结束 · 可先手动确认页面恢复，或点击下方按钮安全续跑";
      if (rem <= 0 && relBtn) relBtn.textContent = "冷却已结束 · 确认继续任务";
    };
    tick();
    const iv = setInterval(tick, 1000);
    card.dataset.cdIv = String(iv);
    relBtn.addEventListener("click", async () => {
      if (card.dataset.done === "1") return;
      relBtn.disabled = true;
      try { await chrome.runtime.sendMessage({ type: "clearCooldown", host }); } catch (_) {}
      card.dataset.done = "1";
      clearInterval(iv);
      timerEl.textContent = "已解除冷却保护（恢复操作时请保持慢节奏）";
      timerEl.style.color = "#0f766e";
      card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      card.style.opacity = ".8";
      ledgerPartial = false;
      renderLedger();
      const resumeTxt = "硬风控冷却已由人工确认解除。请先 browser_snapshot 确认当前页面已恢复正常（若仍显示限制访问或安全提示，立刻停止不要点击），再保持慢节奏继续完成我刚才的任务。";
      if (!busy) { needsHistorySummary = true; send(resumeTxt); }
      else { timerEl.textContent = "冷却已解除；当前回合收尾完成后发送「继续」即可"; }
    });
    // 若冷却中途被其他端解除或倒计时到点，保持可点（不再轮询 snapshot 触发验证误判）
  }

  function handoffCard(sh, data) {
    data = data || {};
    const card = el(`<div class="handoff"></div>`);
    const kind = String(data.kind || "verification");
    if (kind === "hard_risk" || kind === "cooldown" || data.hard_risk) {
      _renderHardCooldownCard(sh, data, card);
      return;
    }    const isSkillHeal = kind === "skill_heal" || data.source === "skill_engine";
    const rawMsg = data.message || (isSkillHeal ? "确定性技能暂停，可人工处理后继续执行。" : "当前页面遇到滑块/验证码等安全验证，需要人工完成。");
    const resumeDefault = data.resume_text || (isSkillHeal ? "继续执行技能" : "我已完成页面验证，请先确认页面已进入正常状态，再继续完成我刚才的任务。");
    card.innerHTML = `
      <div class="ho-ic">${isSkillHeal ? "⚡" : "🧑‍✈️"}</div>
      <div class="ho-bd">
        <b>${isSkillHeal ? "技能执行已暂停 · 交回人工" : (kind === "login" ? "需要登录账号" : "需要人工完成页面验证")}</b>
        <p>${esc(rawMsg)}</p>
        <div class="ho-sig" style="font-size:11.5px;margin:4px 0;color:var(--text-tertiary,#94a3b8)">${isSkillHeal ? "可直接在页面处理后点下方按钮续跑，或手动调整后让 AI 自愈接管" : "信号 1/2：服务端已检测到异常 · 正在复核页面实时状态…"}</div>
        <div class="ho-acts" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
          <button type="button" class="ho-btn" ${isSkillHeal ? "" : "disabled"}>${isSkillHeal ? "已完成处理 · 继续执行" : "复核中…"}</button>
          ${isSkillHeal ? "" : '<button type="button" class="ho-alt-btn" style="padding:5px 10px;border-radius:8px;border:1px solid var(--border,rgba(148,163,184,.35));background:transparent;font-size:11.5px;cursor:pointer">页面没有验证？直接继续</button>'}
        </div>
      </div>`;
    sh.procs.appendChild(card);
    if (!sh.execGroup.hidden) { sh.execGroup.classList.remove("collapsed"); sh.execHd.setAttribute("aria-expanded", "true"); }
    proc(sh, "handoff-" + Date.now(), isSkillHeal ? "技能暂停等待人工 · 完成后点「继续执行」" : "等待你手动完成页面验证 · 完成后点下方按钮续跑", "needs_human", null);

    const btn = card.querySelector(".ho-btn");
    const altBtn = card.querySelector(".ho-alt-btn");
    const sigEl = card.querySelector(".ho-sig");
    let liveSignal2 = isSkillHeal;
    let pollTimer = null;
    const handoffTabId = Number(data.tab_id || 0) || null;
    let verifiedHandoffUrl = "";

    async function confirmSignal2() {
      if (card.dataset.done === "1") return;
      try {
        const ctx = lastCtx || {};
        const targetTid = handoffTabId || ctx.tab_id || undefined;
        const snap = await chrome.runtime.sendMessage({ type: "browserOp", op: "snapshot", args: { tab_id: targetTid, max_chars: 700 } });
        if (snap && snap.url) verifiedHandoffUrl = String(snap.url);
        const cap = (snap && snap.capabilities) || {};
        const u = String((snap && (snap.url || (snap.page && snap.page.url))) || ctx.url || "");
        const hasOv = !!(cap.verification_overlay || cap.has_verification_overlay || (snap && snap.verification_overlay));
        if (cap.risk_level === "hard" || cap.hard_risk || (snap && (snap.needs_human === "hard_risk" || snap.error === "cooldown_active"))) {
          sigEl.textContent = "⚠ 复核发现页面仍处平台硬风控（限制访问），请勿立即继续点击，建议先保持冷却";
          sigEl.style.color = "#dc2626";
          btn.disabled = true;
          btn.textContent = "硬风控保护中 · 请先在冷却卡处理";
          return;
        }
        const loginUrl = /login|signin|passport/i.test(u) && kind === "login";
        liveSignal2 = !!(hasOv || loginUrl);
        if (liveSignal2) {
          sigEl.textContent = "✓ 已双重确认页面确有验证/登录遮挡（信号 2/2 复核通过）· 请在页面完成操作";
          sigEl.style.color = "#d97706";
          btn.disabled = false;
          btn.textContent = "已完成验证 · 继续任务";
        } else {
          sigEl.textContent = "✓ 信号 2/2 复核：当前页面未检测到可见验证弹层（可能已完成或误报）";
          sigEl.style.color = "#0f766e";
          btn.disabled = false;
          btn.textContent = "页面已正常 · 立即继续任务";
        }
      } catch (_) {
        sigEl.textContent = "信号 2/2 复核超时（标签页可能未响应）· 确认已完成验证后可直接点击继续";
        btn.disabled = false;
        btn.textContent = "已完成验证 · 继续任务";
      }
    }

    function fireResume(customTxt, triggerLabel) {
      if (card.dataset.done === "1" || busy) return;
      const now = Date.now();
      if (now - lastResumeSentAt < 8000) {
        sigEl.textContent = "刚发送过续跑指令（8 秒冷却保护中），请等待当前轮返回后再操作，避免重复触发。";
        sigEl.style.color = "#d97706";
        return;
      }
      lastResumeSentAt = now;
      card.dataset.done = "1";
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      btn.textContent = "已发送继续指令 ✓";
      card.style.opacity = ".78";
      ledgerPartial = false;
      renderLedger();
      const rt = customTxt || (btn.textContent.indexOf("立即") >= 0 || (liveSignal2 === false && !isSkillHeal)
        ? "当前页面已确认无验证弹层，请直接继续完成我刚才的任务（禁止再次声称存在验证，若遇失败请换定位方式继续执行）。"
        : resumeDefault);
      needsHistorySummary = true;
      send(rt || resumeDefault, handoffTabId ? { tab_id: handoffTabId, url: verifiedHandoffUrl || undefined } : undefined);
    }

    btn.addEventListener("click", () => fireResume(null));
    if (altBtn) altBtn.addEventListener("click", () => {
      fireResume("经我确认当前页面没有验证码或滑块遮挡，请立即继续执行原任务。若再次遇到操作失败，请优先换 text/selector 定位或滚动后重试，不要直接判定为风控验证。");
    });

    if (!isSkillHeal) {
      confirmSignal2();
      // 后台自动复查一次（4s 后）：若用户手快已完成验证，按钮文案自动变为「立即继续任务」
      let polls = 0;
      pollTimer = setInterval(() => {
        if (card.dataset.done === "1" || busy || ++polls >= 4) { clearInterval(pollTimer); pollTimer = null; return; }
        confirmSignal2();
      }, 4000);
    }
  }
  function proc(sh, key, label, st, ms) {
    ensureExecVisible(sh);
    let p = sh.items[key];
    if (!p) { p = sh.items[key] = el(`<div class="proc"><span class="sp"></span><span class="lbl"></span><span class="ms"></span></div>`); sh.procs.appendChild(p); }
    p.className = "proc " + (st === "ok" ? "ok" : (st === "fail" || st === "denied" || st === "blocked") ? "fail" : "");
    p.dataset.status = st || "";
    p.querySelector(".lbl").textContent = label; p.querySelector(".lbl").title = label;
    p.querySelector(".ms").textContent = ms ? (ms >= 1000 ? (ms / 1000).toFixed(1) + "s" : ms + "ms") : "";
    if (st === "fail" || st === "denied" || st === "blocked") sh.hasFail = true;
    // v0.39.3：长任务步骤自动折叠（只展开最近 10 个已完成步骤，保留运行中/卡片元素，避免几百步 DOM 臃肿卡顿）
    try {
      const allRows = Array.from(sh.procs.querySelectorAll(":scope > .proc"));
      const doneRows = allRows.filter((r) => r.dataset.status && r.dataset.status !== "running");
      if (doneRows.length > 12) {
        const foldN = doneRows.length - 10;
        for (let fi = 0; fi < doneRows.length; fi++) doneRows[fi].classList.toggle("proc-folded", fi < foldN);
        let fb = sh.procs.querySelector(":scope > .proc-fold-btn");
        if (!fb) {
          fb = el(`<button type="button" class="proc-fold-btn"></button>`);
          fb.addEventListener("click", () => {
            const on = sh.procs.classList.toggle("show-all-procs");
            fb.textContent = on ? "收起早期步骤" : ("已折叠 " + (fb.dataset.n || 0) + " 个早期步骤 · 点击展开全部");
          });
          sh.procs.insertBefore(fb, sh.procs.firstChild);
        }
        fb.dataset.n = String(foldN);
        if (!sh.procs.classList.contains("show-all-procs")) fb.textContent = "已折叠 " + foldN + " 个早期步骤 · 点击展开全部";
      }
    } catch (_) {}
    sh.execTitle.textContent = label || "正在执行…";
    updateExecSummary(sh);
    scrollBottom();
  }
  let _lastThinkFxAt = 0;
  function closeLiveThink(sh) {
    if (!sh || !sh.liveThink) return;
    sh.liveThink.classList.remove("live");
    sh.liveThink.open = false;
    const sum = sh.liveThink.querySelector("summary");
    if (sum && /正在思考/.test(sum.textContent || "")) sum.textContent = "思考过程";
    sh.liveThink = null;
  }
  function thinkDelta(sh, chunk) {
    const s = String(chunk || "");
    if (!s) return;
    ensureExecVisible(sh);
    if (!sh.liveThink) {
      sh.liveThink = el(`<details class="think live" open><summary><span class="th-dot" aria-hidden="true"></span>正在思考…</summary><pre></pre></details>`);
      sh.liveThinkBuf = "";
      sh.procs.appendChild(sh.liveThink);
    }
    sh.liveThinkBuf = (sh.liveThinkBuf || "") + s;
    const pre = sh.liveThink.querySelector("pre");
    pre.textContent = sh.liveThinkBuf.slice(-2400);
    pre.scrollTop = pre.scrollHeight;
    sh.execTitle.textContent = "正在思考…";
    const now = Date.now();
    if (now - _lastThinkFxAt > 600) {
      _lastThinkFxAt = now;
      const snip = sh.liveThinkBuf.replace(/\s+/g, " ").trim().slice(-24);
      if (snip) syncPageFx(true, "thinking", "思考中 · " + snip);
    }
    scrollBottom();
  }
  function think(sh, text, ms, isReview) {
    const dur = ms ? Math.round(ms / 100) / 10 + "s" : "";
    const revTitle = "阶段复盘 · 已拿到 / 缺口 / 下一步" + (dur ? " · " + dur : "");
    if (sh.liveThink) {
      const d = sh.liveThink;
      d.classList.remove("live");
      d.open = !!isReview;
      if (isReview) d.classList.add("review-think");
      const sum = d.querySelector("summary");
      if (sum) sum.textContent = isReview ? revTitle : (dur ? `思考 ${dur}` : "思考过程");
      if (text) d.querySelector("pre").textContent = text;
      sh.liveThink = null;
      sh.liveThinkBuf = "";
      sh.execTitle.textContent = isReview ? "阶段复盘" : "正在思考…";
      scrollBottom();
      return;
    }
    if (!text && !isReview) return;
    ensureExecVisible(sh);
    const d = el(`<details class="think${isReview ? " review-think" : ""}"${isReview ? " open" : ""}><summary>${isReview ? esc(revTitle) : ("思考 " + dur)}</summary><pre>${esc(text || "")}</pre></details>`);
    sh.procs.appendChild(d);
    sh.execTitle.textContent = isReview ? "阶段复盘" : "正在思考…";
    scrollBottom();
  }
  function welcome() {
    const def = MODES[mode] || MODES.chat || {};
    const wrap = el(`<div class="welcome">
      <div class="welcome-emblem" aria-hidden="true">${def.icon || '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2.5L14.4 9.6L21.5 12L14.4 14.4L12 21.5L9.6 14.4L2.5 12L9.6 9.6L12 2.5Z"/></svg>'}</div>
      <div class="welcome-t">${esc(def.title || "今天查点什么？")}</div>
      <p class="welcome-d">${def.welcome || ""}</p>
      <div class="welcome-sec">试试这样问</div>
      <div class="welcome-grid"></div>
    </div>`);
    const grid = wrap.querySelector(".welcome-grid");
    const researchPlaybooks = [
      ["路线压测", "深度调研 2026–2027 开源浏览器 Agent 框架在真实生产环境的可靠性、成本与反风控天花板，展开 8+ 方向并经红队二审闭环与 Python 算账。", "P1–P4 · 30m", "research"],
      ["竞品深挖", "深度调研目标品类的 Top 5 竞品真实口碑、差评痛点、核心参数差异与价格带机会，全部以一手来源实读验证并输出对比表。", "多源交叉 · 30m", "research"],
      ["TCO 算账", "对比自建本地 4090 推理、混合路由与纯商用 API 在月 10 万次调用下的真实 TCO 与失败重试敏感性曲线，用 Python 沙盒验算。", "定量建模 · 30m", "research"],
      ["前沿情报", "调研近 7 天全球最值得关注的 AI Agent 开源项目、关键 Paper 与社区真实踩坑复盘，区分宣传稿与一手实测。", "T1 验真 · 15m", "research"],
    ];
    const items = (mode === "research" ? researchPlaybooks : (def.items || []));
    items.forEach(([tag, q, hint, goto]) => {
      const b = el(`<button class="ex" type="button"><span class="ex-q"><span class="ex-tag">${esc(tag)}</span>${esc(q)}${hint ? `<span class="ex-hint">${esc(hint)}</span>` : ""}</span><span class="ex-go" aria-hidden="true">→</span></button>`);
      b.dataset.q = q;
      b.addEventListener("click", () => {
        if (goto && MODES[goto]) setMode(goto, false);
        input.value = q; autoGrow(); input.focus(); updateSend();
      });
      grid.appendChild(b);
    });
    msgs.appendChild(wrap);
  }

  // ------------------------------------------------------------------ 模式切换 / 发送 / SSE
  function setMode(next, announce) {
    if (!MODES[next]) next = "chat";
    if (next !== "research") lastNonResearchMode = next;
    mode = next;
    for (const b of document.querySelectorAll(".mode")) b.classList.toggle("active", b.dataset.mode === mode);
    const def = MODES[mode] || {};
    const baseDef = MODES[lastNonResearchMode] || MODES.chat || def;
    if (mode === "research") {
      if (modeIco) modeIco.innerHTML = baseDef.icon || def.icon || "";
      if (modeLabel) modeLabel.textContent = baseDef.label || lastNonResearchMode;
      if (modeTrigger) {
        modeTrigger.classList.add("compact");
        modeTrigger.title = "切换基础模式（点击右侧深度调研按钮可关闭）";
      }
    } else {
      if (modeIco) modeIco.innerHTML = def.icon || "";
      if (modeLabel) modeLabel.textContent = def.label || next;
      if (modeTrigger) {
        modeTrigger.classList.remove("compact");
        modeTrigger.title = "切换工作模式";
      }
    }
    const rBar = $("#research-bar");
    if (rBar) rBar.hidden = true;
    if (researchCfgBtn) { researchCfgBtn.hidden = (mode !== "research"); researchCfgBtn.setAttribute("aria-expanded", "false"); }
    if (researchToggleBtn) {
      const on = (mode === "research");
      researchToggleBtn.dataset.on = on ? "1" : "0";
      researchToggleBtn.setAttribute("aria-pressed", on ? "true" : "false");
      researchToggleBtn.classList.toggle("active", on);
    }
    updateResearchPillLabel();
    $("#mode-desc").textContent = def.desc || "";
    input.placeholder = def.placeholder || "";
    input.title = def.desc || "";
    closePopovers();
    try { chrome.runtime.sendMessage({ type: "fxIdle", on: true, label: IDLE_TEXT[mode] || IDLE_TEXT.chat }); } catch (_) {}
    if (announce && !busy && !msgs.querySelector(".msg") && !input.value.trim()) { msgs.innerHTML = ""; welcome(); }
    input.focus();
  }
  if (researchToggleBtn) {
    researchToggleBtn.addEventListener("click", () => {
      setMode(mode === "research" ? lastNonResearchMode : "research", true);
    });
  }
  window.addEventListener("pagehide", () => { try { chrome.runtime.sendMessage({ type: "fxIdle", on: false }); } catch (_) {} });
  document.querySelectorAll(".mode").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode, true)));
  chrome.runtime.onMessage.addListener((msg) => {
    if (!msg) return;
    if (msg.type === "sidePanelMode" && msg.mode && msg.mode !== mode) setMode(msg.mode, true);
    if (msg.type === "sidePanelStop" && busy) stopNow();
    if (msg.type === "aiFocusTab" && busy) showAiTabChip(msg);
    if (msg.type === "browserLaneState" && busy) updateBrowserLaneFromSw(msg);
    if (msg.type === "activeTabChanged" && msg.tabId) {
      lastCtx = Object.assign({}, lastCtx || {}, { tab_id: Number(msg.tabId), url: msg.url || "", title: msg.title || "" });
      const tTxt = (lastCtx.title || lastCtx.url || "—") + (lastCtx.item_id ? " · 商品 " + lastCtx.item_id : "");
      if (ctxV) { ctxV.textContent = tTxt; ctxV.title = lastCtx.url || ""; }
      if (busy && aiTabId) showAiTabChip({ tabId: aiTabId, title: aiTabV ? aiTabV.textContent.replace(/^AI：/, "") : "" });
    }
    if (msg.type === "updateInfo") { renderUpd(msg.state); updBusy = !!(msg.state && msg.state.busy); }
    if (msg.type === "studioEventBroadcast" && msg.event) {
      const ev = msg.event;
      const rec = _studioCards[String(ev.id || "")];
      if (rec) {
        const br = ev.branch == null ? "main" : String(ev.branch);
        if (br === "main") {
          // 事件来自大舞台主控制器（srcdoc 不发 SW studioEvent，不会重复）
          onStudioCardEvent(rec, ev);
        } else if (ev.version) {
          rec.version = ev.version; rec.vEl.textContent = "v" + ev.version;
        }
      }
    }
    if (msg.type === "recordTick") {
      recActive = true;
      recCount = Number(msg.count) || recCount + 1;
      syncRecBarUI();
    }
    if (msg.type === "recordDone") {
      recActive = false;
      recCount = 0;
      syncRecBarUI();
      if (Array.isArray(msg.steps) && msg.steps.length) {
        const draft = draftFromRecordedSteps(msg.steps, msg.startUrl || "");
        openFlowEditorWithDraft(draft);
      }
    }
  });

  async function pageContext() {
    try { return (await chrome.runtime.sendMessage({ type: "pageContext" })) || {}; } catch (_) { return {}; }
  }
  function updateSend() {
    const newBtn = $("#btn-new");
    if (newBtn) {
      newBtn.disabled = !!busy;
      newBtn.title = busy ? "任务执行中，请先停止再新建对话" : "新对话";
    }
    if (busy) {
      sendBtn.disabled = false;
      sendBtn.title = "停止本轮（Esc）";
      sendBtn.setAttribute("aria-label", "停止");
      sendBtn.dataset.act = "stop";
    } else {
      sendBtn.disabled = !input.value.trim() && !pendingImages.length;
      sendBtn.title = "发送（Enter）";
      sendBtn.setAttribute("aria-label", "发送");
      sendBtn.dataset.act = "send";
    }
  }
  async function stopNow() {
    try { chrome.runtime.sendMessage({ type: "panic", on: true, ms: 60000 }); } catch (_) {}
    syncPageFx(false, "idle", "已停止", { force: true });
    hideAiTabChip();
    turnStoppedManual = true; turnUnfinishedReason = "本轮已被手动停止"; ledgerPartial = true; renderLedger();
    sessSave();
    try { await fetch(api("/api/ext/ai/stop"), { method: "POST", headers: hdr(), body: JSON.stringify({ conversation_id: convId, run_id: activeRunId }) }); } catch (_) {}
    agentState("idle", "已停止");
    setTurnStatus("stopped", "已手动停止本轮（已保留进度，可断点续跑）", { resume: true, resumeReason: "手动停止" });
    try { if (curCtrl) curCtrl.abort(); } catch (_) {}
  }
  // BP_STUCK_GUARD_V1 BEGIN —— 输入框未发出：续跑提示词定制 + 侧栏顶部「未发出消息」实时提醒横幅
  function _sgResumeHint(reason) {
    const r = String(reason || "");
    if (/输入框|未点击发送|未发出|没有点发送|残留/.test(r)) {
      return "刚才系统核对到：文字已经写进了页面输入框，但最后一步「点发送」没有完成（输入框里还有文字残留）。请先只读检查当前输入框文字和目标会话：如果文字仍在那里，请定位页面真正的「发送」按钮并用 browser_click 点击它发出去（不要只用 submit=false 重复填字，也不要只靠 Enter 假发送）；如果输入框已经空了、新气泡已在聊天记录里，则说明刚才已发出，切勿重复发送。完成后先核对新出现的我方气泡，再如实告诉我发出结果。";
    }
    return undefined;
  }

  (function initImAttentionBanner() {
    let cur = { count: 0, copied_count: 0, items: [], copied_items: [], ts: 0 };
    let expanded = false;
    let mutedUntil = 0;
    let busyAct = false;
    let barEl = null;
    const escH = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

    function ensureBar() {
      if (barEl && barEl.isConnected) return barEl;
      barEl = document.createElement("div");
      barEl.id = "bp-im-attn-bar";
      barEl.style.cssText = "display:none;margin:8px 12px 4px;padding:10px 12px;border-radius:10px;border:1px solid rgba(234,88,12,.4);background:rgba(234,88,12,.10);font-size:12px;line-height:1.45;color:var(--text-primary,#1f2937);position:relative;z-index:15";
      const anchor = document.getElementById("msgs") || document.body.firstElementChild;
      if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(barEl, anchor);
      else document.body.prepend(barEl);
      return barEl;
    }

    function kindLabel(it) {
      if (it.kind_label) return String(it.kind_label);
      const k = String(it.effective_status || it.status || it.kind || "");
      if (k === "unsubmitted" || k === "typed") return "文字在输入框未发出";
      if (k === "copied") return "已复制草稿·待去千牛发送";
      if (k === "unknown") return "结果未知·待核对";
      if (k === "needs_reconcile") return "疑似相似·待核对";
      if (k === "failed") return "确认未发出";
      if (k === "step_unknown") return "任务步骤结果未知";
      return k || "待处理";
    }

    function render() {
      const b = ensureBar();
      const items = (Array.isArray(cur.items) ? cur.items : []).concat(Array.isArray(cur.copied_items) ? cur.copied_items : []);
      const cnt = Number(cur.count || 0);
      const ccnt = Number(cur.copied_count || 0);
      const tot = items.length ? Math.max(cnt + ccnt, items.length) : (cnt + ccnt);
      if (!tot || Date.now() < mutedUntil) { b.style.display = "none"; b.innerHTML = ""; return; }
      b.style.display = "block";
      let h = '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px">';
      h += '<div style="font-weight:700;color:#c2410c;font-size:12.5px">⚠ ' + cnt + ' 条消息卡在发送前/未确认' + (ccnt ? '（另 ' + ccnt + ' 条复制待发）' : '') + '</div>';
      h += '<div style="display:flex;gap:6px;align-items:center">';
      h += '<button type="button" data-sg="toggle" style="border:1px solid rgba(234,88,12,.4);background:#fff;color:#c2410c;border-radius:6px;padding:2px 8px;font-size:11px;cursor:pointer">' + (expanded ? "收起" : "详情") + '</button>';
      h += '<button type="button" data-sg="hub" style="border:0;background:#ea580c;color:#fff;border-radius:6px;padding:3px 9px;font-size:11px;font-weight:600;cursor:pointer">去处理</button>';
      h += '<button type="button" data-sg="mute" title="10 分钟内不再在本侧栏提醒（不会删除记录）" style="border:0;background:transparent;color:#9a3412;font-size:13px;padding:0 3px;cursor:pointer">×</button>';
      h += '</div></div>';
      h += '<div style="color:#7c2d12;font-size:11px;margin-top:2px">字写进输入框 ≠ 已发给对方；确认发出后此处提醒自动消失。</div>';
      if (expanded) {
        h += '<div style="margin-top:8px;display:flex;flex-direction:column;gap:6px;max-height:260px;overflow:auto">';
        for (const it of items.slice(0, 12)) {
          const sid = escH(it.send_id || "");
          const jid = escH(it.job_id || "");
          const eff = escH(it.effective_status || it.status || "");
          const pv = escH(String(it.preview || it.text || "").slice(0, 64)) || "（无文本预览）";
          const pk = escH(String(it.peer_key || it.spec_id || it.env_id || "").slice(0, 24));
          h += '<div style="background:rgba(255,255,255,.9);border:1px solid rgba(234,88,12,.2);border-radius:8px;padding:7px 8px">';
          h += '<div style="font-size:11px;font-weight:600;color:#9a3412">[' + escH(kindLabel(it)) + (pk ? " · " + pk : "") + ']</div>';
          h += '<div style="font-size:12px;color:#1f2937;margin:3px 0;word-break:break-all">' + pv + '</div>';
          h += '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px">';
          if (eff === "copied") {
            h += '<button type="button" data-sg-copy="' + escH(it.text || "") + '" style="border:0;background:#2563eb;color:#fff;border-radius:5px;padding:2px 7px;font-size:11px;cursor:pointer">复制全文</button>';
            h += '<button type="button" data-sg-act="mark_sent" data-sg-sid="' + sid + '" data-sg-jid="' + jid + '" style="border:1px solid #16a34a;background:#f0fdf4;color:#15803d;border-radius:5px;padding:2px 7px;font-size:11px;cursor:pointer">已在千牛发出</button>';
          } else {
            h += '<button type="button" data-sg-act="mark_sent" data-sg-sid="' + sid + '" data-sg-jid="' + jid + '" style="border:1px solid #16a34a;background:#f0fdf4;color:#15803d;border-radius:5px;padding:2px 7px;font-size:11px;cursor:pointer">已在页面发出</button>';
          }
          h += '<button type="button" data-sg-act="open" style="border:1px solid #cbd5e1;background:#fff;color:#334155;border-radius:5px;padding:2px 7px;font-size:11px;cursor:pointer">去 Hub 补发/重开</button>';
          h += '</div></div>';
        }
        h += '</div>';
      }
      b.innerHTML = h;
      b.querySelectorAll("button[data-sg]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const a = btn.getAttribute("data-sg");
          if (a === "toggle") { expanded = !expanded; render(); }
          else if (a === "mute") { mutedUntil = Date.now() + 10 * 60 * 1000; render(); }
          else if (a === "hub") openHubAttn();
        });
      });
      b.querySelectorAll("button[data-sg-copy]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const t = btn.getAttribute("data-sg-copy") || "";
          try { await navigator.clipboard.writeText(t); btn.textContent = "✓ 已复制"; } catch (_) { openHubAttn(); }
        });
      });
      b.querySelectorAll("button[data-sg-act]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (busyAct) return;
          const act = btn.getAttribute("data-sg-act");
          if (act === "open") { openHubAttn(); return; }
          busyAct = true;
          btn.disabled = true;
          btn.textContent = "提交中…";
          try {
            const body = {
              action: act,
              send_id: btn.getAttribute("data-sg-sid") || "",
              job_id: btn.getAttribute("data-sg-jid") || "",
              note: "侧栏横幅人工确认已在页面手动发出"
            };
            const r = await fetch(api("/api/ext/im/attention"), {
              method: "POST",
              headers: hdr({ "Content-Type": "application/json" }),
              body: JSON.stringify(body)
            });
            const j = await r.json().catch(() => ({}));
            if (!r.ok || j.ok === false) throw new Error((j && (j.message || j.error)) || ("HTTP " + r.status));
            btn.textContent = "✓ 已更新";
            setTimeout(refreshFromSw, 600);
          } catch (e) {
            btn.textContent = "失败，去 Hub";
            btn.disabled = false;
          } finally {
            setTimeout(() => { busyAct = false; }, 600);
          }
        });
      });
    }

    function openHubAttn() {
      const url = api("/api/ext/hub") + "#focus=im-attn";
      try { chrome.tabs.create({ url }); } catch (_) { window.open(url, "_blank"); }
    }

    function _applyData(d) {
      if (!d || typeof d !== "object") return;
      cur = {
        count: Number(d.count || 0),
        copied_count: Number(d.copied_count || 0),
        items: Array.isArray(d.items) ? d.items : [],
        copied_items: Array.isArray(d.copied_items) ? d.copied_items : [],
        ts: Date.now()
      };
      render();
    }

    async function refreshFromSw() {
      try {
        const r = await chrome.runtime.sendMessage({ type: "imAttentionNow" });
        const d = (r && r.attention) ? r.attention : r;
        _applyData(d);
      } catch (_) {}
    }

    try {
      chrome.runtime.onMessage.addListener((msg) => {
        if (msg && msg.type === "imAttentionChanged" && msg.payload) _applyData(msg.payload);
      });
    } catch (_) {}
    setTimeout(refreshFromSw, 1800);
    setInterval(() => { if (document.visibilityState !== "hidden") refreshFromSw(); }, 25000);
  })();
  // BP_STUCK_GUARD_V1 END

  function renderAttachStrip() {
    if (!attachStrip) return;
    if (!pendingImages.length) { attachStrip.hidden = true; attachStrip.innerHTML = ""; return; }
    attachStrip.hidden = false;
    attachStrip.innerHTML = "";
    pendingImages.forEach((im) => {
      const item = el(`<div class="attach-item"><img alt=""><button type="button" class="attach-rm" title="移除图片" aria-label="移除图片">×</button></div>`);
      const imgEl = item.querySelector("img");
      imgEl.src = im.dataUrl; imgEl.alt = im.name || "图片"; imgEl.title = im.name || "点击查看大图";
      imgEl.addEventListener("click", () => openLightbox(im.dataUrl));
      item.querySelector(".attach-rm").addEventListener("click", () => {
        pendingImages = pendingImages.filter((x) => x.id !== im.id);
        renderAttachStrip(); updateSend();
      });
      attachStrip.appendChild(item);
    });
  }
  function compressImageFile(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("读取图片失败"));
      reader.onload = () => {
        const rawUrl = String(reader.result || "");
        const img = new Image();
        img.onerror = () => reject(new Error("图片格式不支持"));
        img.onload = () => {
          const encode = (maxEdge, quality) => {
            let w = img.naturalWidth || img.width || 1, h = img.naturalHeight || img.height || 1;
            const scale = Math.min(1, maxEdge / Math.max(w, h));
            w = Math.max(1, Math.round(w * scale)); h = Math.max(1, Math.round(h * scale));
            const cv = document.createElement("canvas"); cv.width = w; cv.height = h;
            const cx = cv.getContext("2d"); cx.fillStyle = "#fff"; cx.fillRect(0, 0, w, h); cx.drawImage(img, 0, 0, w, h);
            return cv.toDataURL("image/jpeg", quality);
          };
          let out = encode(1440, 0.84);
          if (out.length > 600000) out = encode(1024, 0.68);
          if (out.length > 900000) out = encode(800, 0.56);
          resolve(out);
        };
        img.src = rawUrl;
      };
      reader.readAsDataURL(file);
    });
  }
  async function addPendingImageFiles(files) {
    const arr = Array.from(files || []).filter((f) => f && /^image\/(png|jpeg|jpg|webp|gif)$/i.test(f.type || ""));
    if (!arr.length) return;
    for (const f of arr) {
      if (pendingImages.length >= 4) { agentState("idle", "单次最多上传 4 张图片"); break; }
      try {
        const dataUrl = await compressImageFile(f);
        pendingImages.push({ id: "img_" + Date.now() + "_" + Math.random().toString(36).slice(2, 6), name: f.name || "image.jpg", dataUrl });
      } catch (e) { agentState("idle", "图片处理失败：" + ((e && e.message) || e)); }
    }
    renderAttachStrip(); updateSend();
  }
  if (uploadImgBtn && imgFileInput) {
    uploadImgBtn.addEventListener("click", () => { if (!busy) imgFileInput.click(); });
    imgFileInput.addEventListener("change", async () => {
      await addPendingImageFiles(imgFileInput.files);
      imgFileInput.value = "";
      input.focus();
    });
  }
  input.addEventListener("paste", (e) => {
    const items = (e.clipboardData && e.clipboardData.items) ? Array.from(e.clipboardData.items) : [];
    const imgFiles = items.filter((it) => it && it.kind === "file" && /^image\//i.test(it.type || "")).map((it) => it.getAsFile()).filter(Boolean);
    if (imgFiles.length) {
      e.preventDefault();
      addPendingImageFiles(imgFiles);
    }
  });
  if (composerIsland) {
    composerIsland.addEventListener("dragover", (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) {
        e.preventDefault(); composerIsland.classList.add("drag-over");
      }
    });
    composerIsland.addEventListener("dragleave", (e) => {
      if (!composerIsland.contains(e.relatedTarget)) composerIsland.classList.remove("drag-over");
    });
    composerIsland.addEventListener("drop", (e) => {
      composerIsland.classList.remove("drag-over");
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files.length) { e.preventDefault(); addPendingImageFiles(files); }
    });
  }

  function createTurnStreamHandler(sh, text, opts) {
    opts = opts || {};
    const state = { gotFinalAnswer: false, gotDone: false, gotError: false, gotHandoff: false, streamTxt: "", bbSteps: [], usedBrowserInResearch: false, nonBrowserStreak: 0 };
    const handle = (ev, data) => {
      if (data && typeof data === "object") {
        if (Number(data._seq) > lastEventSeq) lastEventSeq = Number(data._seq);
        if (data._run_id) activeRunId = String(data._run_id);
        if (data.run_id && (ev === "meta" || ev === "research_brain")) activeRunId = String(data.run_id);
        _syncStore();
      }
      if (ev === "meta") {
        if (data && data.run_id) activeRunId = String(data.run_id);
        _syncStore();
      }
      else if (ev === "delta") { closeLiveThink(sh); state.streamTxt += String(data.text || ""); sh.bub.style.display = ""; sh.bub.innerHTML = md(state.streamTxt) + '<span class="stream-cur">▍</span>'; }
      else if (ev === "think_delta") { thinkDelta(sh, data && data.text); }
      else if (ev === "think") { think(sh, data.text, data.ms, !!data.review); agentState("thinking", data.review ? "阶段复盘…" : "正在思考…"); }
      else if (ev === "confirm") { confirmCard(sh, data); agentState("confirm", "等你确认：" + (data.label || data.tool)); }
      else if (ev === "handoff") { state.gotHandoff = true; handoffCard(sh, data); ledgerPartial = true; renderLedger(); syncPageFx(false, "idle", "等你完成页面验证"); agentState("idle", "等你完成页面验证…"); setTurnStatus("handoff", "等待你手动完成页面验证/登录"); }
      else if (ev === "ledger") {
        if (data && Array.isArray(data.items)) mergeLedgerItems(data.items);
        else if (data && data.latest) mergeLedgerItems([data.latest]);
        sessSave();
      }
      else if (ev === "plan") { renderPlan(sh, data); }
      else if (ev === "research_brain") { renderResearchBrain(sh, data); }
      else if (ev === "research_lanes") { renderLaneBar(data); }
      else if (ev === "research_rsi") { renderResearchRsi(sh, data); }
      else if (ev === "step") {
        closeLiveThink(sh);
        if (data && data.status === "running" && data.tool !== "guard" && state.streamTxt.trim()) {
          // v0.51.0: render inline bold/code cleanly & click to expand
          ensureExecVisible(sh);
          const pn = el('<div class="proc-note" title="点击展开/收起"></div>');
          pn.innerHTML = renderProcNoteHtml(state.streamTxt);
          pn.addEventListener("click", () => pn.classList.toggle("open"));
          sh.procs.appendChild(pn);
          state.streamTxt = ""; sh.bub.innerHTML = ""; sh.bub.style.display = "none";
        }
        if (data && data.reset_stream) { state.streamTxt = ""; sh.bub.innerHTML = ""; sh.bub.style.display = "none"; }
        const key = data.seq != null ? data.tool + ":" + data.seq : data.tool;
        proc(sh, key, data.label, data.status, data.ms);
        const bIdx = state.bbSteps.findIndex((s) => s.tool === data.tool && s.seq === data.seq);
        const bStep = { tool: data.tool, seq: data.seq, status: data.status, label: data.label, ms: data.ms,
          t_observe: data.t_observe, t_act: data.t_act, t_wait: data.t_wait, t_model: data.t_model, model: data.model, outcome: data.outcome };
        if (bIdx >= 0) state.bbSteps[bIdx] = bStep; else state.bbSteps.push(bStep);
        if (data.status !== "running") {
          telTotal.steps += data.status === "ok" ? 1 : 0;
          telTotal.model += Number(data.t_model) || 0; telTotal.obs += Number(data.t_observe) || 0; telTotal.act += Number(data.t_act) || 0; telTotal.wait += Number(data.t_wait) || 0;
        }
        const prow = sh.items[key];
        if (prow) prow.title = "定位 " + Math.round(data.t_observe || 0) + "ms · 动作 " + Math.round(data.t_act || 0) + "ms · 等待 " + Math.round(data.t_wait || 0) + "ms · 模型 " + Math.round(data.t_model || 0) + "ms";
        const acting = /^(browser_)/.test(data.tool || "");
        if (data.status === "running") {
          if (acting) {
            state.usedBrowserInResearch = true;
            state.nonBrowserStreak = 0;
          } else if (mode === "research" && followAi && !envBgMode && state.usedBrowserInResearch) {
            state.nonBrowserStreak += 1;
            if (state.nonBrowserStreak >= 2) {
              state.usedBrowserInResearch = false;
              state.nonBrowserStreak = 0;
              try {
                chrome.runtime.sendMessage({
                  type: "openResearchStage",
                  url: stageUrlFor(convId),
                  focus: true,
                  reuseOnly: true
                }).catch(() => {});
              } catch (_) {}
            }
          }
        }
        agentState(acting ? "acting" : "thinking", data.status === "running" ? (data.label || "正在处理…") : (data.status === "denied" ? "已按你的拒绝跳过" : "整理结果中…"));
        if (ghostShown && data.status !== "running" && CONFIRM_TOOLS.test(data.tool || "")) ghost("hide", null, { dismiss: data.status !== "ok" });
      }
      else if (ev === "skill_match") {
        closeLiveThink(sh);
        proc(sh, "skill:match:" + String(data.skill_id || "x"), "⚡ 命中确定性技能「" + (data.title || "") + "」，0 Token 直接回放（" + (data.steps || 0) + " 步）", "ok", 0);
        agentState("acting", "正在按确定性技能回放（0 模型 Token）…");
      }
      else if (ev === "skill_heal_start") {
        closeLiveThink(sh);
        proc(sh, "skill:heal:" + String(data.step_index), "🩹 第 " + (Number(data.step_index) + 1) + " 步定位失效，高速模型局部自愈中…", "running", null);
        agentState("thinking", "DOM 结构有变化，正在局部自愈定位器…");
      }
      else if (ev === "skill_healed") {
        proc(sh, "skill:heal:" + String(data.step_index), "✓ 第 " + (Number(data.step_index) + 1) + " 步已自愈并热更新技能库，继续 0 Token 回放", "ok", null);
        agentState("acting", "自愈完成，继续确定性回放…");
      }
      else if (ev === "skill_heal_fail") {
        proc(sh, "skill:heal:" + String(data.step_index), "局部自愈未完成，已把断点上下文交给完整模型接管", "fail", data.ms);
        agentState("thinking", "正在切换完整模型继续任务…");
      }
      else if (ev === "skill_done") {
        agentState("idle", "确定性技能回放完成（节省约 " + ((data.tokens_saved || 0) || "") + " tokens）");
      }
      else if (ev === "job") { agentState("acting", data.label || "正在操作页面…"); }
      else if (ev === "images") { renderImages(sh, data.images, data.prompt); agentState("thinking", "已生成 " + ((data.images || []).length) + " 张图片"); }
      else if (ev === "artifact") { renderArtifact(sh, data); agentState("thinking", "已生成交付物：" + ((data && data.title) || "")); }
      else if (ev === "shot") { renderShot(sh, data); agentState("thinking", "已截图并标注 " + (((data && data.marks) || []).length) + " 个元素"); }
      else if (ev === "answer") {
        state.gotFinalAnswer = true;
        closeLiveThink(sh);
        sh.bub.style.display = ""; sh.bub.innerHTML = md(data.content); sh.foot.style.display = "";
        const count = Array.isArray(data.steps) ? data.steps.length : (data.steps || 0);
        const _abortedOrErr = turnStoppedManual || state.gotError;
        const _isUnfinished = _abortedOrErr || (data.completed === false) || !!(data.incomplete_reason && String(data.incomplete_reason).trim());
        if (turnStoppedManual) turnUnfinishedReason = turnUnfinishedReason || "本轮已被手动停止";
        else if (_isUnfinished) turnUnfinishedReason = String(data.incomplete_reason || (state.gotError ? "本轮执行中发生错误（详见上方错误提示）" : "有内容未确认发出/步骤未完成")).slice(0, 160);
        const parts = [_isUnfinished ? "未完成" : (opts.resumed ? "已从后台续接完成" : "完成"), `${count} 步`, `${((Date.now() - sh.t0) / 1000).toFixed(1)}s`];
        if (data.model) { parts.push(String(data.model)); try { modelEl.textContent = String(data.model); } catch (_) {} }
        if (telTotal.model || telTotal.obs || telTotal.act || telTotal.wait) parts.push(`模型 ${(telTotal.model / 1000).toFixed(1)}s / 定位 ${(telTotal.obs / 1000).toFixed(1)}s / 动作 ${(telTotal.act / 1000).toFixed(1)}s / 等待 ${(telTotal.wait / 1000).toFixed(1)}s`);
        sh.foot.textContent = parts.join(" · ");
        sh.foot.title = "模型=各步模型返回耗时累计；定位=页面查找/读快照；动作=点击/输入/滚动；等待=页面稳定与显式等待";
        if (!sh.execGroup.hidden) {
          sh.execGroup.classList.remove("running");
          sh.execGroup.classList.add(_isUnfinished ? "has-fail" : (sh.hasFail ? "has-fail" : "done"));
          updateExecSummary(sh, _isUnfinished ? `本轮未完成（已执行 ${count || Object.keys(sh.items).length} 步，结果需人工确认）` : `已完成 ${count || Object.keys(sh.items).length} 步${sh.hasFail ? "（含跳过/失败）" : ""}`);
          const hasActiveCard = !!sh.procs.querySelector(".handoff:not([data-done])") || !!pendingConfirm;
          if (!hasActiveCard) {
            sh.execGroup.classList.add("collapsed");
            sh.execHd.setAttribute("aria-expanded", "false");
          }
        }
        bbPut({ conv: convId, at: Date.now(), mode, q: text, answer: data.content, sec: (Date.now() - sh.t0) / 1000, tel: Object.assign({}, telTotal), steps: state.bbSteps.slice() });
        if (state.bbSteps.length) {
          let det = sh.root.querySelector(".trace-replay");
          if (!det) { det = el('<details class="trace-replay"><summary></summary><ol></ol></details>'); sh.root.appendChild(det); }
          det.querySelector("summary").textContent = `回放本轮 ${state.bbSteps.length} 步`;
          const clean = (s) => String(s == null ? "" : s).replace(/[<>&]/g, "");
          det.querySelector("ol").innerHTML = state.bbSteps.map((s) => {
            const seg = [];
            if (s.t_observe != null) seg.push(`定位 ${Math.round(s.t_observe)}ms`);
            if (s.t_act != null) seg.push(`动作 ${Math.round(s.t_act)}ms`);
            if (s.t_wait != null) seg.push(`等待 ${Math.round(s.t_wait)}ms`);
            if (s.t_model != null) seg.push(`模型 ${Math.round(s.t_model)}ms`);
            const st = s.status === "running" ? "…" : clean(s.status);
            return `<li class="tr-${clean(s.status)}"><b>${clean(s.tool)}</b> ${clean(s.label)} <span class="tr-meta">${st}${s.outcome ? " · " + clean(s.outcome) : ""}${s.ms != null ? " · " + Math.round(s.ms) + "ms" : ""}${seg.length ? " · " + seg.join(" / ") : ""}</span></li>`;
          }).join("");
        }
        if (!opts.resumed && !sh.root.querySelector(".fb-bar")) {
          let host = "";
          try { host = lastCtx.url ? new URL(lastCtx.url).hostname : ""; } catch (_) {}
          const fbBar = el(`<div class="fb-bar">
            <div class="fb-acts">
              <button type="button" class="fb-btn fb-copy">复制</button>
              <button type="button" class="fb-btn fb-up">👍 好用</button>
              <button type="button" class="fb-btn fb-down">👎 报问题</button>
              ${state.bbSteps.length ? '<button type="button" class="fb-btn fb-flow">⚡ 存为工作流</button>' : ""}
              ${state.bbSteps.length >= 2 ? '<button type="button" class="fb-btn fb-skill" style="color:var(--accent,#0a84ff)">🧬 编译为技能</button>' : ""}
              ${state.bbSteps.length ? '<button type="button" class="fb-btn fb-sop">📌 记为共享流程</button>' : ""}
              <span class="fb-msg"></span>
            </div>
            <div class="fb-form" hidden></div>
          </div>`);
          const copyBtn = fbBar.querySelector(".fb-copy"), upBtn = fbBar.querySelector(".fb-up"), downBtn = fbBar.querySelector(".fb-down"), flowBtn = fbBar.querySelector(".fb-flow"), sopBtn = fbBar.querySelector(".fb-sop"), fbMsg = fbBar.querySelector(".fb-msg"), fbForm = fbBar.querySelector(".fb-form");
          const skillBtn = fbBar.querySelector(".fb-skill");
          if (skillBtn) skillBtn.addEventListener("click", async () => {
            skillBtn.disabled = true; fbMsg.textContent = "正在编译…";
            try {
              const rr = await fetch(api("/api/ext/skills"), { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify({ action: "compile_conversation", conversation_id: convId, title: text.slice(0, 28), host }) });
              const jj = await rr.json();
              if (jj && jj.ok && jj.skill) { skillBtn.textContent = "✓ 已编译(" + jj.skill.steps.length + "步)"; fbMsg.textContent = "已编译为确定性技能，下次相似指令自动 0 Token 回放"; }
              else { skillBtn.disabled = false; fbMsg.textContent = "编译失败：" + ((jj && jj.error) || "有效工具步骤不足 2 步"); }
            } catch (_) { skillBtn.disabled = false; fbMsg.textContent = "编译请求失败"; }
          });
          copyBtn.addEventListener("click", () => copyText(String(data.content || ""), copyBtn));
          if (flowBtn) flowBtn.addEventListener("click", () => {
            openFlowEditorWithDraft({ title: text.slice(0, 24), host, mode: state.bbSteps.some((s) => /^browser_/.test(s.tool || "")) ? "browser" : mode, prompt: text, steps: state.bbSteps.map((s) => ({ op: s.tool, label: s.label })) });
          });
          const basePayload = () => ({ conv_id: convId, host, url: String(lastCtx.url || "").slice(0, 300), q: text.slice(0, 300), answer_head: String(data.content || "").slice(0, 300), steps: state.bbSteps.map((s) => ({ tool: s.tool, label: s.label, status: s.status, outcome: s.outcome })), operator: cfg.operatorName || cfg.clientId || "", client_id: cfg.clientId || "", ext_version: chrome.runtime.getManifest().version });
          upBtn.addEventListener("click", async () => { upBtn.disabled = true; try { await fetch(api("/api/ext/evolve/feedback"), { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify(Object.assign(basePayload(), { rating: "up" })) }); upBtn.textContent = "已赞"; upBtn.classList.add("ok"); fbMsg.textContent = "感谢反馈"; } catch (_) { upBtn.disabled = false; fbMsg.textContent = "回传失败"; } });
          downBtn.addEventListener("click", () => { fbForm.hidden = false; fbForm.innerHTML = '<input type="text" class="fb-in" placeholder="哪里不对或卡在哪？（可留空直接回传）"><button type="button" class="fb-sub">提交问题</button>'; const inp = fbForm.querySelector(".fb-in"), sub = fbForm.querySelector(".fb-sub"); inp.focus(); sub.addEventListener("click", async () => { sub.disabled = true; try { const rr = await fetch(api("/api/ext/evolve/feedback"), { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify(Object.assign(basePayload(), { rating: "down", note: inp.value.trim().slice(0, 300) })) }); if (rr.ok) { fbForm.hidden = true; downBtn.disabled = true; fbMsg.textContent = "已回传团队问题池"; } else { sub.disabled = false; fbMsg.textContent = "提交失败"; } } catch (_) { sub.disabled = false; fbMsg.textContent = "网络错误"; } }); });
          if (sopBtn) sopBtn.addEventListener("click", () => { fbForm.hidden = false; fbForm.innerHTML = '<input type="text" class="fb-in" placeholder="给这个共享流程起个名字"><button type="button" class="fb-sub">保存SOP</button>'; const inp = fbForm.querySelector(".fb-in"), sub = fbForm.querySelector(".fb-sub"); inp.value = text.slice(0, 24); inp.focus(); sub.addEventListener("click", async () => { const title = inp.value.trim(); if (!title) { fbMsg.textContent = "请填写流程名称"; return; } sub.disabled = true; try { const rr = await fetch(api("/api/ext/evolve/sops"), { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify({ action: "create", host, title, q: text.slice(0, 200), author: cfg.operatorName || cfg.clientId || "", steps: state.bbSteps.map((s) => ({ tool: s.tool, label: s.label, status: s.status })) }) }); if (rr.ok) { fbForm.hidden = true; sopBtn.disabled = true; fbMsg.textContent = "已存入团队共享流程，全员可用"; } else { sub.disabled = false; fbMsg.textContent = "保存失败"; } } catch (_) { sub.disabled = false; fbMsg.textContent = "网络错误"; } }); });
          sh.root.appendChild(fbBar);
        }
        if (_isUnfinished) { sh.root.querySelectorAll(".fb-skill, .fb-sop, .fb-flow").forEach((b) => { b.hidden = true; }); }
        curMessages.push({ role: "ai", text: String(data.content || ""), foot: sh.foot.textContent, at: Date.now() });
        sessSave();
        if (_isUnfinished) {
          ledgerPartial = true; attachInlineResume(sh, turnUnfinishedReason, _sgResumeHint(turnUnfinishedReason)); renderLedger(); sessSave();
          syncPageFx(false, "idle", "任务未完成", { error: true }); agentState("idle", "未完成");
          setTurnStatus(turnStoppedManual ? "stopped" : "unfinished", (turnStoppedManual ? "已手动停止：" : "任务未完成：") + (turnUnfinishedReason || "部分步骤未完成"), { resume: true, resumeReason: turnUnfinishedReason });
        } else {
          const _plLeft = Array.isArray(data.plan_pending) ? data.plan_pending.filter((x) => x && x.status !== "done" && x.status !== "skipped") : [];
          if (_plLeft.length) {
            syncPageFx(false, "idle", "本轮已回复（清单未勾完）"); agentState("idle", "部分完成");
            const _firstIds = _plLeft.slice(0, 3).map((x) => "第" + x.id + "步").join("、");
            setTurnStatus("plan_left", "本轮已回复 · 清单还有 " + _plLeft.length + " 步未标记完成（" + _firstIds + (_plLeft.length > 3 ? " 等" : "") + "）", { resume: true, resumeReason: "清单未勾完", btnText: "继续剩余步骤", customPrompt: buildResumePrompt("清单未勾完", "请对照对话进展和当前计划清单，继续推进清单里还未完成、且对你的目标仍需要的步骤（不要重做已完成的工作；你认为不必要或已完成的步骤，用 plan_update 标记 done/skipped 并写明依据）。核对完成后请直接给出完整的最终答复。") });
          } else {
            syncPageFx(false, "idle", "任务完成"); agentState("idle", "完成");
            setTurnStatus("done", "本轮已完成 · 共执行 " + (count || Object.keys(sh.items).length) + " 个动作 · 用时 " + ((Date.now() - sh.t0) / 1000).toFixed(1) + "s");
          }
        }
      }
      else if (ev === "done") { state.gotDone = true; }
      else if (ev === "error") {
        state.gotError = true;
        const em = data.message || "出错了";
        turnUnfinishedReason = String(em || "").slice(0, 160);
        addMsg("err", em);
        curMessages.push({ role: "err", text: em, at: Date.now() });
        ledgerPartial = true; attachInlineResume(sh, em); renderLedger(); sessSave();
        syncPageFx(false, "idle", "任务未完成", { error: true }); agentState("idle", "未完成");
        setTurnStatus("unfinished", "任务未完成：" + em, { resume: true, resumeReason: em });
      }
      scrollBottom();
    };
    return { state, handle };
  }

  async function send(text, extraCtx) {
    if (busy) return;
    const upImgs = pendingImages.slice();
    text = cleanUiPromptPrefix((text || input.value).trim());
    if (!text && !upImgs.length) return;
    if (!text && upImgs.length) text = upImgs.length > 1 ? "请帮我分析这几张图片的内容。" : "请帮我分析这张图片的内容。";
    pendingImages = []; renderAttachStrip();
    lastUserPrompt = text;
    try { chrome.runtime.sendMessage({ type: "panic", on: false }); } catch (_) {}
    busy = true; activeRunId = ""; lastEventSeq = 0; ledgerPartial = false; turnUnfinishedReason = ""; turnStoppedManual = false; _syncStore(); if (ledgerResume) ledgerResume.hidden = true;
    // 0.46.1：新一轮开始时保留计划坞（不闪没），新计划到达时自然覆盖，完成后按 done/skipped 汇总
    if (planDockData) { try { renderPlan(null, planDockData); } catch (_) {} }
    setTurnStatus("running", "正在执行 · 正在理解任务…");
    input.value = ""; autoGrow(); telTotal = { model: 0, obs: 0, act: 0, wait: 0, steps: 0 }; updateSend(); agentState("thinking", "理解问题中…");
    const region = pendingRegion; pendingRegion = null; updateRegionChip();
    if (region) addShotMsg(region);
    if (!curTitle) curTitle = text.slice(0, 32);
    curMessages.push({ role: "user", text, at: Date.now() });
    sessSave();
    addMsg("user", text, upImgs);
    const sh = aiShell();
    lastCtx = Object.assign({}, await pageContext(), extraCtx || {});
    lastCtx.mode = mode;
    lastCtx.deep_research = (mode === "research");
    lastCtx.safety_mode = safetyMode;
    lastCtx.readonly_domains = parseReadonlyDomains(cfg.readonlyDomains);
    if (mode === "research") {
      const rbEl = $("#research-budget"), rsEl = $("#research-scope");
      lastCtx.research_budget_min = rbEl ? (parseInt(rbEl.value, 10) || 30) : 30;
      lastCtx.research_scope = rsEl ? String(rsEl.value || "public") : "public";
      // v0.50.0: auto-summon the left-viewport Live Research Command Stage!
      try {
        chrome.runtime.sendMessage({
          type: "openResearchStage",
          url: stageUrlFor(convId),
          focus: true
        }).catch(() => {});
      } catch (_) {}
    }
    if (upImgs.length) {
      lastCtx.images = upImgs.map((x) => ({ name: x.name, data_url: x.dataUrl }));
    }
    const turns = buildHistoryTurns();
    if (turns.length) lastCtx.history_turns = turns;
    if (needsHistorySummary || curMessages.length > 1 || curLedger.length) {
      lastCtx.history_summary = buildHistorySummary();
      needsHistorySummary = false;
    }
    syncPageFx(true, "thinking", "AI 正在理解任务…");
    resetLaneBar(true);
    lastCtx.operator = cfg.operatorName || cfg.clientId || "";
    lastCtx.ext_version = chrome.runtime.getManifest().version;
    if (region) {
      lastCtx.region = Object.assign({}, region.rect || {}, { vw: region.vw, vh: region.vh, title: region.title || "", url: region.url || "" });
      const regImg = String(region.image || "");
      if (/^data:image\/(jpeg|png|webp);base64,/i.test(regImg) && regImg.length <= 450000) lastCtx.region.image = regImg;
    }
    const body = { client_id: cfg.clientId, message: text, context: lastCtx, conversation_id: convId, reset: false };
    const ctrl = new AbortController();
    curCtrl = ctrl;
    let _th = null;
    try {
      const res = await fetch(api("/api/ext/ai/chat"), { method: "POST", headers: hdr({ Accept: "text/event-stream" }), body: JSON.stringify(body), signal: ctrl.signal });
      if (!res.ok) throw new Error("看板返回 " + res.status + "：" + (await res.text()).slice(0, 300));
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
      if (text && !/^(请继续|我已完成|经我确认|当前页面已确认)/.test(text)) lastNonResumePrompt = text;
      _th = createTurnStreamHandler(sh, text);
      const handle = _th.handle;
      for (;;) {
        const { value, done } = await reader.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        let idx; while ((idx = buf.indexOf("\n\n")) >= 0) { const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2); parseSse(chunk, handle); }
      }
      if (buf.trim()) parseSse(buf, handle);
      // v0.51.0: Auto-reconnect to detached background run bus if stream closed mid-task
      const backoffMs = [1000, 2000, 3000, 5000, 5000];
      for (let rc = 0; rc < backoffMs.length && !_th.state.gotFinalAnswer && !_th.state.gotDone && !_th.state.gotError && !_th.state.gotHandoff && !turnStoppedManual; rc++) {
        agentState("thinking", "连接抖动，正在无损续接后台任务…(" + (rc + 1) + "/5)");
        await new Promise((r) => setTimeout(r, backoffMs[rc]));
        if (turnStoppedManual) break;
        try {
          const r2 = await fetch(api("/api/ext/ai/stream?conversation_id=" + encodeURIComponent(convId) + (activeRunId ? "&run_id=" + encodeURIComponent(activeRunId) : "") + "&after=" + lastEventSeq), { headers: hdr({ Accept: "text/event-stream" }), signal: ctrl.signal });
          if (!r2.ok) break;
          const rd2 = r2.body.getReader(); let b2 = "";
          for (;;) {
            const { value, done } = await rd2.read(); if (done) break;
            b2 += dec.decode(value, { stream: true });
            let i2; while ((i2 = b2.indexOf("\n\n")) >= 0) { const ck = b2.slice(0, i2); b2 = b2.slice(i2 + 2); parseSse(ck, handle); }
          }
          if (b2.trim()) parseSse(b2, handle);
        } catch (_) { /* continue retry */ }
      }
      const { gotFinalAnswer, gotDone, gotError, gotHandoff } = _th.state;
      if (!gotFinalAnswer && !gotDone && !gotError && !gotHandoff) {
        // v0.30.0 核心修复：SSE 连接被干净关闭（FIN / 代理超时）但未收到 answer/done 时，明确标记部分完成并提供断点续跑
        ledgerPartial = true;
        const note = "与服务端的实时流提前结束（未收到最终回答，可能网络波动或服务刚重启）。";
        if (sh.bub.style.display === "none" || !sh.bub.textContent.trim()) {
          sh.bub.style.display = "";
          sh.bub.innerHTML = '<span style="color:var(--text-tertiary)">（未收到最终回答，上方已执行步骤与已采集结果均已保留）</span>';
        } else {
          sh.bub.insertAdjacentHTML("beforeend", '<div style="margin-top:6px;font-size:12px;color:#d97706">⚠ ' + note + '</div>');
        }
        turnUnfinishedReason = note.slice(0, 160);
        attachInlineResume(sh, note);
        setTurnStatus("unfinished", "任务未完成：与服务端的实时流提前结束", { resume: true, resumeReason: note });
      }
      if (turnStatusState === "running" && gotDone && !gotFinalAnswer && !gotError && !turnStoppedManual) setTurnStatus("done", "任务已完成（服务端已结束本轮）");
      if (sh.bub.style.display === "none" && (gotDone || gotHandoff)) { sh.bub.style.display = ""; sh.bub.innerHTML = '<span style="color:var(--text-tertiary)">（本轮已挂起等待人工操作，完成后点上方按钮继续）</span>'; }
      Object.keys(sh.items).forEach((k) => { const row = sh.items[k]; if (row && (!row.dataset.status || row.dataset.status === "running")) proc(sh, k, row.querySelector(".lbl").textContent || "", gotHandoff ? "needs_human" : "ok"); });
    } catch (e) {
      if (e.name === "AbortError" || turnStoppedManual) {
        turnStoppedManual = true;
        turnUnfinishedReason = turnUnfinishedReason || "本轮已被手动停止";
        ledgerPartial = true;
      } else {
        const rawErr = (e && e.message) || String(e);
        const friendly = /network error|failed to fetch|load failed/i.test(rawErr)
          ? "与服务端连接中断（可能是看板刚更新重启或网络波动），已保留已执行进度，请点击下方「断点续跑」继续"
          : rawErr;
        turnUnfinishedReason = String(friendly || "").slice(0, 160);
        ledgerPartial = true;
        addMsg("err", friendly);
        attachInlineResume(sh, friendly);
        syncPageFx(false, "idle", "任务未完成", { error: true });
        agentState("idle", "未完成");
        setTurnStatus("unfinished", "任务未完成：" + friendly, { resume: true, resumeReason: friendly });
      }
    } finally {
      if (sh && sh.timer) { clearInterval(sh.timer); sh.timer = null; } busy = false; curCtrl = null; _syncStore(); hideAiTabChip(); resetLaneBar(false);
      const _hadHo = !!(_th && _th.state && _th.state.gotHandoff);
      const _fxEndLabel = turnStoppedManual ? "已停止" : (_hadHo ? "等待人工处理" : (turnUnfinishedReason ? "任务未完成" : "任务完成"));
      const _fxEndOpts = (turnUnfinishedReason || _hadHo) && !turnStoppedManual ? { error: true } : undefined;
      if (planDockData) { try { renderPlan(null, planDockData); } catch (_) {} } if (_fxSessionOn) syncPageFx(false, "idle", _fxEndLabel, _fxEndOpts); if (pendingConfirm || ghostShown) { pendingConfirm = null; ghost("hide", null, { dismiss: true }); } updateSend(); input.focus();
      // busy 变为 false 后必须重算 ledgerResume.hidden，否则 handoff/error 期间调用 renderLedger 时 busy 仍为 true
      renderLedger();
      sessSave();
    }
  }

  // ------------------------------------------------------------------ 状态 / 上下文 (parseSse provided by sp_markdown.js)
  async function refreshStatus() {
    try {
      const r = await fetch(api("/api/ext/status"), { headers: hdr() }); const j = await r.json();
      const ai = j.ai || {};
      if (j.ok && ai.pending && ai.ok == null) {
        if (!/\bdot (ok|err)\b/.test(dot.className)) dot.className = "dot";
        dot.title = "看板已连接（AI 探活中…）";
      } else {
        dot.className = "dot " + (j.ok && ai.ok ? "ok" : "err");
        dot.title = j.ok ? (ai.ok ? "看板已连接" : "看板已连接（AI 未就绪" + (ai.error ? "：" + ai.error : "") + "）" + (ai.age_s != null ? " · 探活缓存 " + Math.round(ai.age_s) + "s 前" : "")) : "看板异常";
      }
      modelEl.textContent = (j.model || "") + (j.version ? " · " + j.version : "");
      modelEl.title = "扩展 v" + chrome.runtime.getManifest().version + " · 服务端 " + (j.version || "未知") + " · 模型 " + (j.model || "未知");
    } catch (e) { dot.className = "dot err"; dot.title = "看板未连接：" + (e.message || e); modelEl.textContent = "未连接"; }
    try { lastCtx = await pageContext(); ctxV.textContent = (lastCtx.title || lastCtx.url || "—") + (lastCtx.item_id ? " · 商品 " + lastCtx.item_id : ""); ctxV.title = lastCtx.url || ""; } catch (_) {}
  }
  let mpLoadGroupsHook = null;
  $("#model-pill").addEventListener("click", (e) => {
    e.stopPropagation();
    if (!modelPop) return;
    const open = modelPop.hidden;
    closePopovers();
    modelPop.hidden = !open;
    if (modelBtn) modelBtn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open && mpLoadGroupsHook) mpLoadGroupsHook(false);
  });
  function initModelSwitch() {
    if (!modelPop || !modelBtn) return;
    modelPop.addEventListener("click", (e) => e.stopPropagation());
    const mpGroups = $("#mp-groups"), mpSub = $("#mp-current-sub"), mpMsg = $("#mp-msg"), mpThink = $("#mp-think-toggle");
    let mpData = null, mpSwitching = false;
    mpLoadGroupsHook = loadModelGroups;
    async function mpFetch(path, method, bodyObj, timeoutMs) {
      const ctrl = new AbortController();
      const timer = setTimeout(() => { try { ctrl.abort(); } catch (_) {} }, timeoutMs || 35000);
      try {
        const res = await fetch(api(path), { method: method || "GET", headers: hdr(), body: bodyObj ? JSON.stringify(bodyObj) : undefined, signal: ctrl.signal });
        let j = null;
        try { j = await res.json(); } catch (_) { j = { ok: false, error: "HTTP " + res.status }; }
        if (!res.ok && !j.error) j.error = "HTTP " + res.status;
        return j || { ok: false, error: "空响应" };
      } finally {
        clearTimeout(timer);
      }
    }
    function mpSetMsg(text, kind) {
      if (!text) { mpMsg.hidden = true; mpMsg.textContent = ""; return; }
      mpMsg.textContent = text;
      mpMsg.className = "mp-msg" + (kind ? " " + kind : "");
      mpMsg.hidden = false;
    }
    function fillCustomForm(url, proto) {
      $("#mp-custom").open = true;
      $("#mp-custom").scrollIntoView({ block: "nearest" });
      if (url) $("#mp-url").value = url;
      if (proto) $("#mp-protocol").value = proto;
    }
    function renderModelGroups(d) {
      mpData = d;
      if (mpThink) mpThink.checked = !!(d.current && d.current.think);
      const curM = (d.current && d.current.model) || "";
      if (mpSub) mpSub.textContent = "当前：" + curM + " @ " + ((d.current && d.current.ai_url) || "");
      const groups = Array.isArray(d.groups) ? d.groups : [];
      if (!groups.length) { mpGroups.innerHTML = '<div class="mp-empty">后端未返回模型分组，可在下方自定义接口添加</div>'; return; }
      mpGroups.innerHTML = "";
      groups.forEach((g) => {
        const box = el('<div class="mp-group"></div>');
        const h = el('<div class="mp-g-head"></div>');
        const nm = el('<div class="mp-g-name"><span class="mp-g-dot ' + (g.reachable ? "on" : "off") + '"></span><span></span></div>');
        nm.querySelector("span:last-child").textContent = g.label || "模型服务";
        nm.title = (g.ai_url || "") + (g.reachable ? (" · " + (g.ms || 0) + "ms") : (" · " + (g.error || "不可达")));
        if (g.is_current) nm.appendChild(el('<span class="mp-cur-tag">当前</span>'));
        h.appendChild(nm);
        box.appendChild(h);
        const u = el('<div class="mp-g-url"></div>');
        u.textContent = (g.ai_url || "") + (g.reachable ? "" : "（离线）");
        u.title = g.ai_url || "";
        box.appendChild(u);
        if (g.models && g.models.length) {
          const items = el('<div class="mp-items"></div>');
          const thMap = {};
          (g.model_details || []).forEach((x) => { if (x && x.id) thMap[x.id] = x.thinking; });
          g.models.forEach((mid) => {
            const isCur = !!(g.is_current && mid === curM);
            const b = el('<button type="button" class="mp-item' + (isCur ? " active" : "") + '"></button>');
            b.title = "切换到模型 " + mid + "\n服务：" + (g.ai_url || "");
            const sp = document.createElement("span");
            sp.textContent = mid;
            b.appendChild(sp);
            if (thMap[mid] === true) {
              const tb = el('<span class="mp-th-badge">思考</span>');
              b.appendChild(tb);
            }
            b.addEventListener("click", () => switchModel({
              model: mid,
              ai_url: g.ai_url,
              ai_protocol: g.ai_protocol,
              preset_id: (g.is_current && g.matched_preset_id) ? null : (g.preset_id || null),
              is_current: !!g.is_current,
              thinking: thMap[mid]
            }));
            items.appendChild(b);
          });
          box.appendChild(items);
          if (g.unverified_models) {
            const un = el('<div class="mp-g-url" style="margin:4px 0 0;color:var(--text-tertiary)">提示：接口未在线，显示为预设候选模型名</div>');
            box.appendChild(un);
          }
        } else {
          const errRow = el('<div style="display:flex;align-items:center;justify-content:space-between;gap:6px"></div>');
          const em = el('<div class="mp-g-err" style="flex:1"></div>');
          em.textContent = g.error ? ("连接失败：" + g.error) : "未获取到模型";
          errRow.appendChild(em);
          const cfgB = el('<button type="button" class="mp-link">手动填</button>');
          cfgB.addEventListener("click", () => fillCustomForm(g.ai_url, g.ai_protocol));
          errRow.appendChild(cfgB);
          box.appendChild(errRow);
        }
        mpGroups.appendChild(box);
      });
      const tpls = Array.isArray(d.templates) ? d.templates : [];
      tpls.forEach((t) => {
        const line = el('<div style="display:flex;align-items:center;justify-content:space-between;font-size:10.5px;color:var(--text-secondary);padding:1px 2px"></div>');
        const s = document.createElement("span");
        s.textContent = t.label || "自定义接口";
        line.appendChild(s);
        const lb = el('<button type="button" class="mp-link">填入</button>');
        lb.addEventListener("click", () => fillCustomForm(t.ai_url, t.ai_protocol));
        line.appendChild(lb);
        mpGroups.appendChild(line);
      });
    }
    async function loadModelGroups(force) {
      mpSetMsg("", "");
      if (!mpData || force) mpGroups.innerHTML = '<div class="mp-empty">正在拉取各模型服务的可用模型列表…</div>';
      try {
        const d = await mpFetch("/api/ext/models" + (force ? "?refresh=1" : ""), "GET", null, 30000);
        if (!d || !d.ok) throw new Error((d && d.error) || "获取失败");
        renderModelGroups(d);
      } catch (err) {
        mpGroups.innerHTML = '<div class="mp-empty">未能连接看板后端，请检查看板地址与网络</div>';
        mpSetMsg("拉取模型列表失败：" + (err && err.message || err), "err");
      }
    }
    async function switchModel(opts) {
      if (mpSwitching) return;
      mpSwitching = true;
      modelPop.classList.add("mp-busy");
      mpSetMsg("正在切换到模型 " + opts.model + " …", "");
      try {
        const body = { model: opts.model, persist: true, persist_key: true, reset_routes: !!($("#mp-reset-routes") || {}).checked };
        if (opts.preset_id) body.preset_id = opts.preset_id;
        if (opts.key) body.ai_api_key = opts.key;
        else { body.ai_url = opts.ai_url; body.ai_protocol = opts.ai_protocol; }
        if (opts.thinking === false) body.think = false;
        else if (mpThink) body.think = !!mpThink.checked;
        const r = await mpFetch("/api/ext/config", "POST", body, 35000);
        if (!r || !r.ok) throw new Error((r && r.error) || "切换失败");
        modelEl.textContent = r.model || opts.model;
        modelEl.title = "当前模型 " + (r.model || opts.model) + " · " + (r.ai_url || "");
        try { await refreshStatus(); } catch (_) {}
        mpSetMsg("已切换到 " + (r.model || opts.model), "ok");
        setTimeout(() => {
          modelPop.hidden = true;
          if (modelBtn) modelBtn.setAttribute("aria-expanded", "false");
        }, 420);
        try { agentState("idle", "模型已切换为 " + (r.model || opts.model)); } catch (_) {}
      } catch (err) {
        mpSetMsg("切换失败：" + (err && err.message || err) + "（可改选其他模型或在下方填新接口）", "err");
      } finally {
        mpSwitching = false;
        modelPop.classList.remove("mp-busy");
      }
    }
    $("#mp-refresh").addEventListener("click", (e) => { e.stopPropagation(); loadModelGroups(true); });
    $("#mp-open-options").addEventListener("click", (e) => {
      e.stopPropagation();
      try { chrome.tabs.create({ url: chrome.runtime.getURL("options.html#ai-card") }); }
      catch (_) { try { chrome.runtime.openOptionsPage(); } catch (__) {} }
    });
    if (mpThink) mpThink.addEventListener("change", async () => {
      try {
        const r = await mpFetch("/api/ext/config", "POST", { think: !!mpThink.checked, persist: true }, 15000);
        if (r && r.ok) mpSetMsg("深度思考已" + (mpThink.checked ? "开启" : "关闭"), "ok");
      } catch (_) {}
    });
    $("#mp-fetch-models").addEventListener("click", async () => {
      const u = $("#mp-url").value.trim(), pr = $("#mp-protocol").value, k = $("#mp-key").value.trim();
      if (!u) { mpSetMsg("请先填写 AI 服务地址", "err"); return; }
      const btn = $("#mp-fetch-models");
      btn.disabled = true;
      mpSetMsg("正在从 " + u + " 拉取模型列表…", "");
      try {
        const body = { action: "probe_models", ai_url: u, ai_protocol: pr };
        if (k) body.ai_api_key = k;
        const r = await mpFetch("/api/ext/config", "POST", body, 30000);
        const ms = (r && (r.models || (r.probe && r.probe.models))) || [];
        if (r && r.probe && r.probe.ok) {
          $("#mp-dl").innerHTML = ms.map((m) => '<option value="' + String(m).replace(/"/g, "&quot;") + '"></option>').join("");
          if (!$("#mp-model").value.trim() && ms.length) $("#mp-model").value = ms[0];
          mpSetMsg("连接成功（" + (r.probe.ms || 0) + "ms），可用模型 " + ms.length + " 个" + (ms.length ? "；已填入 " + $("#mp-model").value : ""), "ok");
        } else {
          mpSetMsg("连接失败：" + ((r && r.error) || (r && r.probe && r.probe.error) || "请检查地址与 Key"), "err");
        }
      } catch (err) {
        mpSetMsg("拉取异常：" + (err && err.message || err), "err");
      } finally {
        btn.disabled = false;
      }
    });
    $("#mp-custom-apply").addEventListener("click", async () => {
      const u = $("#mp-url").value.trim(), pr = $("#mp-protocol").value, m = $("#mp-model").value.trim(), k = $("#mp-key").value.trim();
      if (!u || !m) { mpSetMsg("请填写 AI 服务地址和模型名", "err"); return; }
      const btn = $("#mp-custom-apply");
      btn.disabled = true;
      mpSetMsg("正在验证模型 " + m + " 能否真实对话（首次加载大模型可能需十几秒）…", "");
      try {
        const body = { action: "probe_models", ai_url: u, ai_protocol: pr, ping_model: m };
        if (k) body.ai_api_key = k;
        const r = await mpFetch("/api/ext/config", "POST", body, 55000);
        if (!r || !r.ok) {
          throw new Error((r && r.error) || "模型对话验证失败");
        }
        await switchModel({ model: m, ai_url: u, ai_protocol: pr, preset_id: null, key: k, thinking: (mpThink ? mpThink.checked : undefined) });
      } catch (err) {
        mpSetMsg("验证未通过，未修改当前配置：" + (err && err.message || err), "err");
      } finally {
        btn.disabled = false;
      }
    });
  }
  initModelSwitch();
  async function refreshCfg() { await loadCfg(); await refreshStatus(); }

  // ------------------------------------------------------------------ 轨迹抽屉
  let tracePanel = null;
  async function loadTraceRows(onlyFail) {
    const r = await fetch(api("/api/ext/trace/events?kind=step&limit=40"), { headers: hdr() });
    const j = await r.json();
    const rows = (j && Array.isArray(j.events)) ? j.events : ((j && Array.isArray(j.steps)) ? j.steps : []);
    return onlyFail ? rows.filter((s) => s && s.ok === false) : rows;
  }
  async function renderTracePanel() {
    if (!tracePanel) {
      tracePanel = el('<div class="trace-panel" id="trace-panel" role="dialog" aria-label="最近轨迹"><div class="tp-head"><b>最近轨迹</b><label><input type="checkbox" id="tp-fail"> 仅失败</label><span class="tp-acts"><button class="tp-btn" id="tp-hub" title="打开全员问题与共享流程总控看板">团队看板 ↗</button><button class="tp-btn" id="tp-refresh">刷新</button><button class="tp-btn" id="tp-export">导出</button><button class="tp-btn" id="tp-close">关闭</button></span></div><ol class="tp-list" id="tp-list"></ol><div class="tp-empty" id="tp-empty">暂无轨迹记录</div></div>');
      document.body.appendChild(tracePanel);
      tracePanel.querySelector("#tp-hub").addEventListener("click", () => { try { chrome.tabs.create({ url: api("/api/ext/hub") }); } catch (_) { window.open(api("/api/ext/hub"), "_blank"); } });
      tracePanel.querySelector("#tp-close").addEventListener("click", () => tracePanel.classList.remove("on"));
      tracePanel.querySelector("#tp-refresh").addEventListener("click", () => renderTracePanel(true));
      tracePanel.querySelector("#tp-fail").addEventListener("change", () => renderTracePanel(true));
      tracePanel.querySelector("#tp-export").addEventListener("click", async () => {
        try {
          const rows = await loadTraceRows(tracePanel.querySelector("#tp-fail").checked);
          const blob = new Blob([JSON.stringify(rows, null, 2)], { type: "application/json" });
          const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "ops-trace-" + new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-") + ".json"; a.click();
        } catch (e) { alert("导出失败：" + (e.message || e)); }
      });
    }
    const on = tracePanel.classList.contains("on");
    if (on && !arguments.length) { tracePanel.classList.remove("on"); return; }
    if (acctPanel) acctPanel.classList.remove("on");
    if (histPanel) histPanel.classList.remove("on");
    if (flowPanel) flowPanel.classList.remove("on");
    if (genomePanel) genomePanel.classList.remove("on");
    tracePanel.classList.add("on");
    const list = tracePanel.querySelector("#tp-list"), empty = tracePanel.querySelector("#tp-empty");
    list.innerHTML = ""; empty.style.display = "none";
    let rows = [];
    try { rows = await loadTraceRows(tracePanel.querySelector("#tp-fail").checked); } catch (e) { empty.textContent = "轨迹读取失败：" + (e.message || e); empty.style.display = ""; return; }
    if (!rows.length) { empty.textContent = "暂无轨迹记录"; empty.style.display = ""; return; }
    for (const s of rows.slice().reverse()) {
      const good = s.ok !== false;
      const li = el('<li class="tp-row ' + (good ? "tr-ok" : "tr-fail") + '"><b></b><span class="tp-label"></span><span class="tp-meta"></span><span class="tp-shot"></span></li>');
      li.querySelector("b").textContent = s.tool || "";
      li.querySelector(".tp-label").textContent = s.label || "";
      let when = "";
      if (s.ts != null) { const ms = Number(s.ts) > 1e12 ? Number(s.ts) : Number(s.ts) * 1000; if (ms > 0) when = new Date(ms).toLocaleTimeString(); }
      const bits = [good ? "ok" : "fail", s.outcome, s.target ? "目标 " + s.target : "", s.ms != null ? Math.round(s.ms) + "ms" : "", s.host || "", when].filter(Boolean);
      li.querySelector(".tp-meta").textContent = bits.join(" · ");
      list.appendChild(li);
      if (s.shot) {
        try {
          const rr = await fetch(api("/api/ext/trace/shot?id=" + encodeURIComponent(s.shot)), { headers: hdr() });
          if (rr.ok) {
            const b = await rr.blob();
            const url = URL.createObjectURL(b);
            const img = document.createElement("img");
            img.className = "tr-shot"; img.alt = "失败截图"; img.src = url;
            img.addEventListener("click", () => openLightbox(url));
            li.querySelector(".tp-shot").appendChild(img);
          }
        } catch (_) {}
      }
    }
  }
  chrome.storage.onChanged.addListener((_ch, area) => { if (area === "local") refreshCfg(); });

  // ------------------------------------------------------------------ 自动更新
  const upd = $("#upd"), updT = $("#upd-t"), updS = $("#upd-s"), updApply = $("#upd-apply"), updDir = $("#upd-dir"), updClose = $("#upd-close");
  let updBusy = false, updDismissed = null;
  function idbOpenUpd() {
    return new Promise((res, rej) => { const q = indexedDB.open("yh-ops-updater", 1);
      q.onupgradeneeded = () => q.result.createObjectStore("kv");
      q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
  }
  async function idbGetDir() { const db = await idbOpenUpd(); return await new Promise((res) => { const r = db.transaction("kv").objectStore("kv").get("installDir"); r.onsuccess = () => res(r.result || null); r.onerror = () => res(null); }); }
  async function idbSetDir(h) { const db = await idbOpenUpd(); return await new Promise((res, rej) => { const t = db.transaction("kv", "readwrite"); t.objectStore("kv").put(h, "installDir"); t.oncomplete = () => res(); t.onerror = () => rej(t.error); }); }
  async function pickDir() {
    try {
      const h = await window.showDirectoryPicker({ id: "installDir", mode: "readwrite" });
      await idbSetDir(h);
      updS.textContent = "已记住安装目录：" + (h.name || "") + "，点「立即更新」";
      updS.title = updS.textContent;
      updApply.style.display = "";
      return h;
    } catch (e) {
      if ((e && e.name) !== "AbortError") {
        updS.textContent = "选择目录失败：" + ((e && e.message) || e);
        updS.title = updS.textContent;
      }
      return null;
    }
  }
  function updShow(kind, title, sub, showApply, showDir) {
    upd.hidden = false; upd.className = "upd" + (kind ? " " + kind : "");
    updT.textContent = title; updS.textContent = sub || ""; updS.title = sub || "";
    updApply.style.display = showApply ? "" : "none"; updDir.style.display = showDir ? "" : "none";
  }
  function updHide() { upd.hidden = true; upd.className = "upd"; }
  function renderUpd(st) {
    if (!st || !st.latest) { updHide(); return; }
    if (st.error && !st.busy) { updShow("err", "更新失败", st.error, true, true); return; }
    if (st.busy) { updShow("", "正在更新…", "下载并写入 " + (st.latest.version || ""), false, false); updApply.disabled = true; return; }
    updApply.disabled = false;
    if (!st.available) { if (st.applied && Date.now() - (st.appliedAt || 0) < 86400000) updShow("ok", "已是最新版本 " + st.applied, "", false, false); else updHide(); return; }
    if (updDismissed === st.latest.version) { updHide(); return; }
    updShow("", "发现新版本 v" + st.latest.version, "当前 v" + chrome.runtime.getManifest().version + " · " + ((st.latest.size || 0) / 1024).toFixed(1) + " KB · 点一下自动升级", true, true);
  }
  async function updRefresh() { try { const r = await chrome.runtime.sendMessage({ type: "updateStatus" }); if (r && r.ok) renderUpd(r.state); } catch (_) {} }
  updApply.addEventListener("click", async () => {
    if (updBusy) return;
    const dir = await idbGetDir();
    if (!dir) { updShow("", "先选一次安装目录", "首次更新需要选中插件所在的文件夹，以后不再询问", false, true); return; }
    try {
      if ((await dir.queryPermission({ mode: "readwrite" })) !== "granted" && (await dir.requestPermission({ mode: "readwrite" })) !== "granted") {
        updShow("err", "没有安装目录的写权限", "请点「选目录」重新选一次", true, true); return;
      }
    } catch (e) { updShow("err", "安装目录不可用", (e && e.message) || String(e), true, true); return; }
    updBusy = true; updApply.disabled = true; updShow("", "正在更新…", "下载并写入新版本…", false, false);
    const r = await chrome.runtime.sendMessage({ type: "updateApply" }).catch((e) => ({ ok: false, error: e.message }));
    updBusy = false;
    if (!r || !r.ok) { updShow("err", "更新失败", (r && r.error) || "未知错误", true, true); }
  });
  updDir.addEventListener("click", () => pickDir());
  updClose.addEventListener("click", async () => { const r = await chrome.runtime.sendMessage({ type: "updateStatus" }).catch(() => null); if (r && r.state && r.state.latest) updDismissed = r.state.latest.version; updHide(); });

  setInterval(async () => { try { await chrome.runtime.sendMessage({ type: "ping" }); } catch (_) {} try { const c = await pageContext(); const t = (c.title || c.url || "—") + (c.item_id ? " · 商品 " + c.item_id : ""); if (t !== ctxV.textContent) { lastCtx = c; ctxV.textContent = t; ctxV.title = c.url || ""; } } catch (_) {} }, 15000);
  setInterval(refreshStatus, 60000);
  updRefresh(); setTimeout(() => chrome.runtime.sendMessage({ type: "updateCheck" }).catch(() => null), 2500);

  // 空间圈选
  $("#btn-region").addEventListener("click", async () => {
    if (busy) return;
    const btn = $("#btn-region"); if (btn.disabled) return;
    btn.disabled = true; agentState("acting", "在网页上拖框圈选区域…（Esc 取消）");
    try {
      const r = await chrome.runtime.sendMessage({ type: "regionPick", tabId: (lastCtx && lastCtx.tab_id) || 0 });
      if (!r || !r.ok) { agentState("idle", r && r.error === "cancelled" ? "已取消圈选" : "圈选未完成：" + ((r && r.error) || "无响应")); return; }
      pendingRegion = r; updateRegionChip();
      if (!input.value.trim()) { input.value = "请分析我圈选的这块区域"; autoGrow(); }
      agentState("idle", "已圈选 " + Math.round((r.rect && r.rect.w) || 0) + "×" + Math.round((r.rect && r.rect.h) || 0));
      input.focus(); updateSend();
    } catch (e) { agentState("idle", "圈选失败：" + ((e && e.message) || e)); }
    finally { btn.disabled = false; }
  });

  sendBtn.addEventListener("click", () => { if (busy) stopNow(); else send(); });
  input.addEventListener("input", () => { autoGrow(); updateSend(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    else if (e.key === "ArrowUp" && !input.value && lastUserPrompt) { e.preventDefault(); input.value = lastUserPrompt; autoGrow(); updateSend(); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!lightbox.hidden) { closeLightbox(); return; }
    if (!modeMenu.hidden || !themePop.hidden || (modelPop && !modelPop.hidden) || (moreMenu && !moreMenu.hidden) || (safetyMenu && !safetyMenu.hidden) || (researchBarPop && !researchBarPop.hidden)) { closePopovers(); return; }
    if (acctPanel && acctPanel.classList.contains("on")) { acctPanel.classList.remove("on"); return; }
    if (tracePanel && tracePanel.classList.contains("on")) { tracePanel.classList.remove("on"); return; }
    if (histPanel && histPanel.classList.contains("on")) { histPanel.classList.remove("on"); return; }
    if (flowPanel && flowPanel.classList.contains("on")) { flowPanel.classList.remove("on"); return; }
    if (genomePanel && genomePanel.classList.contains("on")) { genomePanel.classList.remove("on"); return; }
    if (busy) stopNow();
  });

  $("#btn-history").addEventListener("click", () => renderHistPanel());
  $("#btn-flows").addEventListener("click", () => renderFlowPanel());

  // ------------------------------------------------------------------ 0.26.0 快捷工作流卡片 + 演示录制
  const FLOW_KEY = "savedWorkflows";
  let flowEditId = "", flowDraftSteps = [];
  async function flowList() {
    const r = await chrome.storage.local.get({ [FLOW_KEY]: [] });
    return Array.isArray(r[FLOW_KEY]) ? r[FLOW_KEY] : [];
  }
  async function flowSaveAll(arr) {
    await chrome.storage.local.set({ [FLOW_KEY]: arr.slice(0, 50) });
  }
  function extractFlowVars(prompt) {
    const seen = [];
    const re = /\{\{([^}]+)\}\}/g;
    let m;
    while ((m = re.exec(String(prompt || "")))) {
      const k = m[1].trim();
      if (k && !seen.includes(k)) seen.push(k);
    }
    return seen;
  }
  function draftFromRecordedSteps(steps, startUrl) {
    let host = "";
    try { host = startUrl ? new URL(startUrl).hostname : ""; } catch (_) {}
    const lines = [];
    (steps || []).forEach((s, i) => {
      if (!s || typeof s !== "object") return;
      if (s.op === "open" && s.url) lines.push(`${i + 1}. 打开 ${s.url}`);
      else if (s.op === "click") lines.push(`${i + 1}. 点击「${s.text || s.sel || "按钮"}」${s.sel ? ` (${s.sel})` : ""}`);
      else if (s.op === "type") {
        const val = s.masked ? "{{密码}}" : (s.value || "");
        lines.push(`${i + 1}. 在「${s.field || s.sel || "输入框"}」输入「${val}」${s.sel ? ` (${s.sel})` : ""}`);
      }
    });
    return {
      title: (host ? host + " " : "") + "录制流程",
      host,
      mode: "browser",
      prompt: "请按以下录制步骤执行（若遇验证码/密码占位请提示我）：\n" + lines.join("\n"),
      steps: steps || []
    };
  }
  function syncRecBarUI() {
    if (!flowPanel) return;
    const bar = flowPanel.querySelector("#flow-rec-bar");
    const txt = flowPanel.querySelector("#flow-rec-txt");
    const btn = flowPanel.querySelector("#flow-rec-btn");
    if (!bar || !txt || !btn) return;
    bar.classList.toggle("rec", recActive);
    btn.classList.toggle("rec-on", recActive);
    btn.textContent = recActive ? "停止录制" : "录制新流程";
    txt.textContent = recActive ? `正在录制 · 已捕获 ${recCount} 步（密码自动脱敏）` : "像演示一样操作网页，自动生成可复用工作流";
  }
  function resetFlowEditor() {
    flowEditId = ""; flowDraftSteps = [];
    if (!flowPanel) return;
    flowPanel.querySelector("#flow-title").value = "";
    flowPanel.querySelector("#flow-host").value = "";
    flowPanel.querySelector("#flow-mode").value = "browser";
    flowPanel.querySelector("#flow-prompt").value = "";
    flowPanel.querySelector("#flow-editor").hidden = true;
    flowPanel.querySelector("#flow-msg").textContent = "";
  }
  async function openFlowEditorWithDraft(draft) {
    if (!flowPanel) await renderFlowPanel(true);
    else {
      if (acctPanel) acctPanel.classList.remove("on");
      if (tracePanel) tracePanel.classList.remove("on");
      if (histPanel) histPanel.classList.remove("on");
      if (genomePanel) genomePanel.classList.remove("on");
      flowPanel.classList.add("on");
    }
    const d = draft || {};
    flowEditId = d.id || "";
    flowDraftSteps = Array.isArray(d.steps) ? d.steps : [];
    flowPanel.querySelector("#flow-title").value = d.title || "";
    flowPanel.querySelector("#flow-host").value = d.host || "";
    flowPanel.querySelector("#flow-mode").value = MODES[d.mode] ? d.mode : "browser";
    flowPanel.querySelector("#flow-prompt").value = d.prompt || "";
    flowPanel.querySelector("#flow-editor").hidden = false;
    flowPanel.querySelector("#flow-title").focus();
  }
  async function loadFlowListUI() {
    if (!flowPanel) return;
    const listEl = flowPanel.querySelector("#flow-list"), empty = flowPanel.querySelector("#flow-empty");
    const arr = await flowList();
    listEl.innerHTML = "";
    empty.style.display = arr.length ? "none" : "";
    for (const f of arr) {
      const vars = extractFlowVars(f.prompt);
      const li = el(`<li class="flow-card">
        <div class="flow-card-top"><b></b><span class="flow-tag"></span></div>
        <div class="flow-prompt"></div>
        <div class="flow-vars" hidden></div>
        <div class="flow-acts">
          <button type="button" class="acct-btn-pri flow-run" style="height:26px;padding:0 11px;font-size:11.5px">运行</button>
          <button type="button" class="tp-btn flow-skill-run" style="color:var(--accent,#0a84ff);border-color:var(--accent,#0a84ff)">0 Token 直跑</button>
          <button type="button" class="tp-btn flow-edit">编辑</button>
          <button type="button" class="tp-btn flow-del">删除</button>
        </div>
      </li>`);
      li.querySelector("b").textContent = f.title || "未命名工作流";
      const tag = (MODES[f.mode] && MODES[f.mode].label) || f.mode || "操作浏览器";
      li.querySelector(".flow-tag").textContent = vars.length ? `${tag} · ${vars.length}变量` : tag;
      li.querySelector(".flow-prompt").textContent = f.prompt || "";
      const varsBox = li.querySelector(".flow-vars");
      const runBtn = li.querySelector(".flow-run");
      runBtn.addEventListener("click", () => {
        if (busy) return;
        if (!vars.length) {
          if (f.mode && MODES[f.mode]) setMode(f.mode, false);
          flowPanel.classList.remove("on");
          send(f.prompt || "");
          return;
        }
        if (!varsBox.hidden) {
          let resolved = String(f.prompt || "");
          for (const k of vars) {
            const inp = varsBox.querySelector(`input[data-var="${k.replace(/"/g, '\\"')}"]`);
            const val = inp ? inp.value : "";
            resolved = resolved.split(`{{${k}}}`).join(val);
          }
          if (f.mode && MODES[f.mode]) setMode(f.mode, false);
          flowPanel.classList.remove("on");
          send(resolved);
          return;
        }
        varsBox.innerHTML = "";
        for (const k of vars) {
          const lb = el(`<label><span></span><input type="text"></label>`);
          lb.querySelector("span").textContent = k;
          const inp = lb.querySelector("input");
          inp.dataset.var = k;
          inp.placeholder = `填入 ${k}`;
          varsBox.appendChild(lb);
        }
        varsBox.hidden = false;
        runBtn.textContent = "立即执行";
        const first = varsBox.querySelector("input");
        if (first) first.focus();
      });
      const skRunBtn = li.querySelector(".flow-skill-run");
      if (skRunBtn) {
        if (!f.skill_id) skRunBtn.style.display = "none";
        skRunBtn.title = "跳过模型规划，按技能库确定性步骤直接回放（遇 DOM 改版自动局部自愈）";
        skRunBtn.addEventListener("click", () => {
          if (busy) return;
          flowPanel.classList.remove("on");
          send(f.prompt || ("执行技能 " + (f.title || "")), { skill_id: f.skill_id });
        });
      }
      li.querySelector(".flow-edit").addEventListener("click", () => openFlowEditorWithDraft(f));
      li.querySelector(".flow-del").addEventListener("click", async () => {
        const cur = await flowList();
        await flowSaveAll(cur.filter((x) => x.id !== f.id));
        await loadFlowListUI();
      });
      listEl.appendChild(li);
    }
  }
  async function renderFlowPanel(forceOpen) {
    if (!flowPanel) {
      flowPanel = el(`<div class="flow-panel" id="flow-panel" role="dialog" aria-label="快捷工作流与录制">
        <div class="tp-head"><b>快捷工作流</b><span class="tp-acts"><button class="tp-btn" id="flow-new-btn" type="button">+ 新建</button><button class="tp-btn" id="flow-close" type="button">关闭</button></span></div>
        <div class="flow-body">
          <div class="flow-rec-bar" id="flow-rec-bar"><span id="flow-rec-txt">像演示一样操作网页，自动生成可复用工作流</span><button type="button" class="tp-btn" id="flow-rec-btn">录制新流程</button></div>
          <div class="flow-editor" id="flow-editor" hidden>
            <label>名称<input type="text" id="flow-title" placeholder="例如：每日抓取竞品价格"></label>
            <div style="display:grid;grid-template-columns:1fr 120px;gap:6px">
              <label>适用域名（可选）<input type="text" id="flow-host" placeholder="example.com"></label>
              <label>工作模式<select id="flow-mode">${Object.keys(MODES).map((k) => `<option value="${esc(k)}">${esc((MODES[k] && MODES[k].label) || k)}</option>`).join("")}</select></label>
            </div>
            <label>执行指令（支持 {{变量}} 占位，运行前自动弹窗填值）<textarea id="flow-prompt" placeholder="例如：打开搜索页搜索 {{关键词}}，提取前 10 条商品价格"></textarea></label>
            <div class="acct-form-acts"><button type="button" class="acct-btn-pri" id="flow-save">保存卡片</button><button type="button" class="tp-btn" id="flow-cancel">取消</button><span class="acct-msg" id="flow-msg"></span></div>
          </div>
          <ul class="flow-list" id="flow-list"></ul>
          <div class="tp-empty" id="flow-empty">还没有快捷工作流，可点「录制新流程」或「+ 新建」</div>
        </div>
      </div>`);
      document.body.appendChild(flowPanel);
      flowPanel.querySelector("#flow-close").addEventListener("click", () => flowPanel.classList.remove("on"));
      flowPanel.querySelector("#flow-new-btn").addEventListener("click", () => openFlowEditorWithDraft({ mode: "browser" }));
      flowPanel.querySelector("#flow-cancel").addEventListener("click", () => resetFlowEditor());
      flowPanel.querySelector("#flow-rec-btn").addEventListener("click", async () => {
        if (recActive) {
          await chrome.runtime.sendMessage({ type: "recordStop" }).catch(() => null);
          return;
        }
        const ctx = await pageContext();
        const r = await chrome.runtime.sendMessage({ type: "recordStart", tabId: ctx.tab_id || 0 }).catch((e) => ({ ok: false, error: e.message }));
        if (r && r.ok) {
          recActive = true;
          recCount = Number(r.count) || 1;
          syncRecBarUI();
        } else {
          flowPanel.querySelector("#flow-rec-txt").textContent = "无法录制：" + ((r && r.error) || "请先切到普通网页");
        }
      });
      flowPanel.querySelector("#flow-save").addEventListener("click", async () => {
        const title = flowPanel.querySelector("#flow-title").value.trim();
        const prompt = flowPanel.querySelector("#flow-prompt").value.trim();
        const msgEl = flowPanel.querySelector("#flow-msg");
        if (!title || !prompt) { msgEl.textContent = "请填写名称和指令"; msgEl.className = "acct-msg err"; return; }
        const cur = await flowList();
        const rec = {
          id: flowEditId || ("wf-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 6)),
          title: title.slice(0, 48),
          host: flowPanel.querySelector("#flow-host").value.trim().slice(0, 80),
          mode: flowPanel.querySelector("#flow-mode").value || "browser",
          prompt: prompt.slice(0, 4000),
          steps: flowDraftSteps.slice(0, 80),
          updatedAt: Date.now()
        };
        // v0.30.0: 同时编译为服务端 Trace-to-Skill 技能（支持 0 Token 回放与局部自愈）
        if (flowDraftSteps && flowDraftSteps.length) {
          try {
            msgEl.textContent = "正在编译确定性技能…"; msgEl.className = "acct-msg";
            const payload = (flowDraftSteps[0] && (flowDraftSteps[0].tool || String(flowDraftSteps[0].op || "").indexOf("browser_") === 0))
              ? { action: "from_steps", title: rec.title, host: rec.host, steps: flowDraftSteps, conversation_id: convId, keywords: [rec.title.slice(0, 12)] }
              : { action: "from_record", title: rec.title, host: rec.host, start_url: (flowDraftSteps[0] && flowDraftSteps[0].url) || "", steps: flowDraftSteps };
            const rr = await fetch(api("/api/ext/skills"), { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify(payload) });
            const jj = await rr.json();
            if (jj && jj.ok && jj.skill) { rec.skill_id = jj.skill.id; msgEl.textContent = "已编译为确定性技能（可 0 Token 直跑）"; }
            else { msgEl.textContent = "已保存卡片（技能编译跳过：" + ((jj && jj.error) || "") + "）"; }
          } catch (_) { msgEl.textContent = "已保存卡片（技能服务离线）"; }
        }
        const next = [rec, ...cur.filter((x) => x.id !== rec.id)];
        await flowSaveAll(next);
        setTimeout(() => { resetFlowEditor(); loadFlowListUI(); }, 700);
        return;
        resetFlowEditor();
        await loadFlowListUI();
      });
    }
    const on = flowPanel.classList.contains("on");
    if (on && !forceOpen) { flowPanel.classList.remove("on"); return; }
    if (acctPanel) acctPanel.classList.remove("on");
    if (tracePanel) tracePanel.classList.remove("on");
    if (histPanel) histPanel.classList.remove("on");
    if (genomePanel) genomePanel.classList.remove("on");
    flowPanel.classList.add("on");
    try {
      const rs = await chrome.runtime.sendMessage({ type: "recordStatus" });
      if (rs && rs.ok) { recActive = !!rs.active; recCount = Number(rs.count) || 0; }
    } catch (_) {}
    syncRecBarUI();
    await loadFlowListUI();
  }
  $("#btn-new").addEventListener("click", () => {
    if (busy) return;
    convId = newConv();
    activeRunId = "";
    curTitle = ""; curMessages = []; curLedger = []; ledgerPartial = false; needsHistorySummary = false;
    turnUnfinishedReason = ""; turnStoppedManual = false; lastNonResumePrompt = "";
    if (store) store.resetForNewChat(convId);
    hidePlanDock();
    setTurnStatus("");
    _syncStore();
    msgs.innerHTML = "";
    renderLedger();
    welcome();
    input.focus();
  });
  $("#btn-opt").addEventListener("click", () => chrome.runtime.openOptionsPage());

  // ------------------------------------------------------------------ 站点账号保险箱抽屉
  let acctPanel = null, acctEditId = "";
  function acctMsg(text, kind) {
    if (!acctPanel) return;
    const m = acctPanel.querySelector("#acct-msg");
    m.textContent = text || "";
    m.className = "acct-msg" + (kind ? " " + kind : "");
  }
  function resetAcctForm() {
    acctEditId = "";
    if (!acctPanel) return;
    acctPanel.querySelector("#acct-label").value = "";
    acctPanel.querySelector("#acct-domains").value = "";
    acctPanel.querySelector("#acct-user").value = "";
    acctPanel.querySelector("#acct-pass").value = "";
    acctPanel.querySelector("#acct-pass").placeholder = "仅保存在本机浏览器";
    acctPanel.querySelector("#acct-note").value = "";
    acctPanel.querySelector("#acct-save").textContent = "保存账号";
    acctPanel.querySelector("#acct-cancel").hidden = true;
  }
  async function loadAcctList() {
    if (!acctPanel) return;
    const listEl = acctPanel.querySelector("#acct-list"), empty = acctPanel.querySelector("#acct-empty");
    listEl.innerHTML = "";
    let res = null;
    try { res = await chrome.runtime.sendMessage({ type: "accountsList" }); } catch (e) { acctMsg("读取失败：" + ((e && e.message) || e), "err"); return; }
    const arr = (res && Array.isArray(res.accounts)) ? res.accounts : [];
    acctPanel.querySelector("#acct-allow").checked = !res || res.allowPasswordAutoFill !== false;
    empty.style.display = arr.length ? "none" : "";
    for (const a of arr) {
      const li = el('<li class="acct-item"><div class="acct-item-top"><b></b><span class="acct-badge">已存密码</span></div><div class="acct-meta"></div><div class="acct-acts"><button class="tp-btn acct-login" type="button">登录当前页</button><button class="tp-btn acct-edit" type="button">编辑</button><button class="tp-btn acct-del" type="button">删除</button></div></li>');
      li.querySelector("b").textContent = a.label || (a.domains && a.domains[0]) || "未命名";
      li.querySelector(".acct-meta").textContent = "域名：" + ((a.domains || []).join(", ") || "—") + " · 账号：" + (a.username || "") + (a.note ? " · " + a.note : "");
      li.querySelector(".acct-login").addEventListener("click", async () => {
        acctMsg("正在尝试自动登录 " + (a.label || "") + "…", "");
        const ctx = await pageContext();
        const r = await chrome.runtime.sendMessage({ type: "accountsTestLogin", tabId: ctx.tab_id || 0, accountId: a.id }).catch((e) => ({ ok: false, error: e.message }));
        if (r && r.ok) acctMsg(r.already_logged_in ? "当前页面可能已登录" : "自动登录成功", "ok");
        else if (r && r.needs_human) acctMsg(r.message || "需手动完成验证", "err");
        else acctMsg((r && (r.message || r.error)) || "登录未完成", "err");
      });
      li.querySelector(".acct-edit").addEventListener("click", () => {
        acctEditId = a.id;
        acctPanel.querySelector("#acct-label").value = a.label || "";
        acctPanel.querySelector("#acct-domains").value = (a.domains || []).join(", ");
        acctPanel.querySelector("#acct-user").value = a.username || "";
        acctPanel.querySelector("#acct-pass").value = "";
        acctPanel.querySelector("#acct-pass").placeholder = "留空则保留原密码";
        acctPanel.querySelector("#acct-note").value = a.note || "";
        acctPanel.querySelector("#acct-save").textContent = "更新账号";
        acctPanel.querySelector("#acct-cancel").hidden = false;
        acctMsg("正在编辑「" + (a.label || "") + "」", "");
      });
      li.querySelector(".acct-del").addEventListener("click", async () => {
        await chrome.runtime.sendMessage({ type: "accountsDelete", id: a.id });
        if (acctEditId === a.id) resetAcctForm();
        acctMsg("已删除", "ok");
        await loadAcctList();
      });
      listEl.appendChild(li);
    }
  }
  let lsWatchUrls = [], lsItems = [], lsChecking = false, lsInitDone = false;
  function lsNormUrl(raw) {
    let s = String(raw || "").trim();
    if (!s) return "";
    if (!/^https?:\/\//i.test(s)) s = "https://" + s.replace(/^\/+/, "");
    try { const u = new URL(s); return (u.protocol === "http:" || u.protocol === "https:") ? u.href : ""; } catch (_) { return ""; }
  }
  function lsHostOf(u) {
    try { return new URL(u).hostname.toLowerCase(); } catch (_) { return String(u || ""); }
  }
  async function lsLoadWatch() {
    try {
      const st = await chrome.storage.local.get(["loginWatchSites"]);
      if (Array.isArray(st.loginWatchSites)) lsWatchUrls = st.loginWatchSites.map(lsNormUrl).filter(Boolean);
    } catch (_) {}
  }
  async function lsSaveWatch() {
    try { await chrome.storage.local.set({ loginWatchSites: lsWatchUrls.slice(0, 40) }); } catch (_) {}
  }
  async function lsOpenSite(url) {
    const full = lsNormUrl(url);
    if (!full) return;
    const h = lsHostOf(full).replace(/^www\./, "");
    try {
      const tabs = await chrome.tabs.query({});
      const hit = (tabs || []).find((t) => {
        try { return new URL(t.url).hostname.toLowerCase().replace(/^www\./, "") === h; } catch (_) { return false; }
      });
      if (hit) {
        await chrome.tabs.update(hit.id, { active: true });
        if (hit.windowId != null) await chrome.windows.update(hit.windowId, { focused: true });
        return;
      }
      await chrome.tabs.create({ url: full, active: true });
    } catch (e) { acctMsg("打开网站失败：" + ((e && e.message) || e), "err"); }
  }
  function lsRender() {
    if (!acctPanel) return;
    const listEl = acctPanel.querySelector("#ls-list");
    const sumEl = acctPanel.querySelector("#ls-summary");
    const btn = acctPanel.querySelector("#ls-refresh");
    if (!listEl || !sumEl) return;
    if (btn) btn.textContent = lsChecking ? "检测中…" : "刷新检测";
    const cIn = lsItems.filter((x) => x.logged_in === true).length;
    const cOut = lsItems.filter((x) => x.logged_in === false).length;
    const cUnk = lsItems.length - cIn - cOut;
    sumEl.textContent = lsItems.length
      ? ("共 " + lsItems.length + " 个网站：" + cIn + " 已登录 · " + cOut + " 未登录" + (cUnk ? " · " + cUnk + " 待确认" : "") + (lsChecking ? "（更新中…）" : ""))
      : "点击「刷新检测」摸清各网站登录情况";
    listEl.innerHTML = "";
    if (!lsItems.length) {
      const li0 = el('<li class="ls-empty">还没有检测到网站记录</li>');
      listEl.appendChild(li0);
      return;
    }
    for (const it of lsItems) {
      const li = el('<li class="ls-item"><div class="ls-item-main"><span class="ls-dot"></span><div class="ls-txt"><b></b><div class="ls-meta"></div></div></div><div class="ls-acts"></div></li>');
      const dot = li.querySelector(".ls-dot");
      const badgeCls = it.logged_in === true ? "ls-on" : (it.logged_in === false ? "ls-off" : "ls-unk");
      dot.classList.add(badgeCls);
      const statusTxt = it.logged_in === true ? "已登录" : (it.logged_in === false ? "未登录" : (it.checked === false ? "未检测" : "待确认"));
      li.querySelector("b").textContent = (it.host || lsHostOf(it.url || it.input) || "未知站点");
      const metaParts = [statusTxt];
      if (it.confidence === "high" && it.logged_in !== null) metaParts[0] += " · 确定";
      metaParts.push(it.has_saved_account ? ("已存账号：" + (it.account_label || it.account_username || "")) : "未存账密");
      li.querySelector(".ls-meta").textContent = metaParts.join(" | ");
      if (it.reason) li.title = it.reason + (it.url ? "\n当前地址：" + it.url : "");
      const acts = li.querySelector(".ls-acts");
      const urlTarget = it.url || ("https://" + (it.host || ""));
      const bOpen = el('<button class="tp-btn ls-go" type="button">打开</button>');
      bOpen.addEventListener("click", () => lsOpenSite(urlTarget));
      acts.appendChild(bOpen);
      if (it.logged_in !== true) {
        if (it.has_saved_account && it.can_auto_login !== false) {
          const bAuto = el('<button class="tp-btn ls-auto" type="button">自动登录</button>');
          bAuto.addEventListener("click", async () => {
            bAuto.disabled = true; bAuto.textContent = "登录中…";
            acctMsg("正在打开并自动登录 " + (it.host || "") + "…", "");
            try {
              const r = await chrome.runtime.sendMessage({ type: "loginSiteAuto", url: urlTarget, accountId: it.account_id || "" });
              if (r && r.ok) acctMsg(r.already_logged_in ? (it.host + " 已是登录态") : (it.host + " 自动登录成功"), "ok");
              else if (r && (r.needs_human || r.needs_qr)) acctMsg((it.host + " 已填表/打开登录页，请在新打开的页面完成验证码或扫码后再点「刷新检测」"), "err");
              else acctMsg((r && (r.message || r.note || r.error)) || "登录未完成，请手动处理", "err");
            } catch (e) { acctMsg("自动登录异常：" + ((e && e.message) || e), "err"); }
            finally { bAuto.disabled = false; bAuto.textContent = "自动登录"; }
            // 3.5 秒后对仍开着的登录标签补查一次登录态（不新起临时标签）
            setTimeout(() => { if (acctPanel && acctPanel.classList.contains("on")) lsRefreshOne(urlTarget); }, 3500);
          });
          acts.appendChild(bAuto);
        } else {
          const bLogin = el('<button class="tp-btn ls-to-login" type="button">去登录</button>');
          bLogin.addEventListener("click", () => lsOpenSite(urlTarget));
          acts.appendChild(bLogin);
        }
      }
      const isWatched = lsWatchUrls.some((w) => lsHostOf(w).replace(/^www\./, "") === (it.host || "").replace(/^www\./, ""));
      if (isWatched) {
        const bRm = el('<button class="ls-rm" type="button" title="移出常查检测列表">×</button>');
        bRm.addEventListener("click", async (ev) => {
          ev.stopPropagation();
          lsWatchUrls = lsWatchUrls.filter((w) => lsHostOf(w).replace(/^www\./, "") !== (it.host || "").replace(/^www\./, ""));
          await lsSaveWatch();
          lsRefreshOverview();
        });
        acts.appendChild(bRm);
      }
      listEl.appendChild(li);
    }
  }
  async function lsRefreshOne(urlTarget) {
    try {
      const r = await chrome.runtime.sendMessage({ type: "loginSiteState", url: urlTarget, openTab: false, keepOpen: false });
      if (!r || !r.ok) return;
      const h = lsHostOf(r.url || urlTarget).replace(/^www\./, "");
      lsItems = lsItems.filter((x) => (x.host || lsHostOf(x.url || "")).replace(/^www\./, "") !== h);
      lsItems.push(r);
      lsRender();
    } catch (_) {}
  }
  async function lsEnsureSeedRows() {
    // 先用已保存账号列表秒开显示占位行，再由 loginOverview 替换为真实探测结果
    try {
      const res = await chrome.runtime.sendMessage({ type: "accountsList" });
      const arr = (res && Array.isArray(res.accounts)) ? res.accounts : [];
      const seed = new Map();
      for (const a of arr) {
        const d = Array.isArray(a.domains) && a.domains[0] ? a.domains[0] : "";
        const u = lsNormUrl(d);
        if (!u) continue;
        const h = lsHostOf(u);
        if (!seed.has(h)) {
          seed.set(h, {
            host: h, url: u, input: u, checked: false, logged_in: null,
            has_saved_account: true, can_auto_login: a.autoLogin !== false && a.auto_login !== false,
            account_id: a.id || "", account_label: a.label || "", account_username: a.username || "",
            reason: "待检测：正在后台读取真实登录状态…"
          });
        }
      }
      for (const w of lsWatchUrls) {
        const h = lsHostOf(w);
        if (!seed.has(h)) seed.set(h, { host: h, url: w, input: w, checked: false, logged_in: null, has_saved_account: false, reason: "待检测…" });
      }
      if (!lsChecking) lsItems = Array.from(seed.values());
      lsRender();
    } catch (_) {}
  }
  async function lsRefreshOverview() {
    if (lsChecking) return;
    lsChecking = true;
    if (!lsItems.length) await lsEnsureSeedRows();
    else lsRender();
    try {
      const res = await chrome.runtime.sendMessage({
        type: "loginOverview",
        urls: lsWatchUrls,
        includeOpenTabs: true,
        openTemp: true,
        maxSites: 20
      });
      if (res && Array.isArray(res.sites)) {
        lsItems = res.sites;
      } else {
        acctMsg("登录态检测未返回结果：" + ((res && (res.message || res.error)) || "请确认扩展已更新到 0.46.0"), "err");
      }
    } catch (e) {
      acctMsg("登录态检测异常：" + ((e && e.message) || e), "err");
    } finally {
      lsChecking = false;
      lsRender();
    }
  }

  async function renderAcctPanel() {
    if (!acctPanel) {
      const acctPh = PROFILE.accountPlaceholder || { label: "如：管理后台 · 主账号", domains: "app.example.com, login.example.com" };
      acctPanel = el(`<div class="acct-panel" id="acct-panel" role="dialog" aria-label="站点账号与登录态管理">
        <div class="tp-head"><b>站点账号与登录态</b><span class="tp-acts"><button class="tp-btn" id="acct-close" type="button">关闭</button></span></div>
        <div class="acct-body">
          <label class="acct-policy"><input type="checkbox" id="acct-allow" checked><span>允许 AI 在登录页自动填写密码并登录（验证码/扫码仍交给你手动完成）</span></label>
          <div class="ls-box">
            <div class="ls-head">
              <b>登录态总览</b>
              <button class="tp-btn ls-refresh-btn" id="ls-refresh" type="button">刷新检测</button>
            </div>
            <div class="ls-summary" id="ls-summary">正在汇总已存账号与当前打开的网站…</div>
            <div class="ls-add-row">
              <input type="text" id="ls-add-url" placeholder="添加常查网站域名，如 example.com" autocomplete="off">
              <button class="tp-btn" id="ls-add-btn" type="button">添加检测</button>
            </div>
            <ul class="ls-list" id="ls-list"></ul>
            <div class="ls-tip">规则：已登录直接复用；未登录且任务必须登录时优先自动登录，扫码/验证码由你完成。临时检测标签在后台打开测完即关，不会切走你正在看的页面。</div>
          </div>
          <div class="acct-form">
            <label>名称<input type="text" id="acct-label" placeholder="${esc(acctPh.label)}"></label>
            <label>域名（多个逗号分隔）<div class="acct-dom-row"><input type="text" id="acct-domains" placeholder="${esc(acctPh.domains)}"><button class="tp-btn" id="acct-fill-dom" type="button">当前域名</button></div></label>
            <label>账号<input type="text" id="acct-user" placeholder="登录用户名 / 手机号 / 邮箱"></label>
            <label>密码<input type="password" id="acct-pass" placeholder="仅保存在本机浏览器"></label>
            <label>备注（可选）<input type="text" id="acct-note" placeholder="如：主账号 / 货品部"></label>
            <div class="acct-form-acts"><button class="acct-btn-pri" id="acct-save" type="button">保存账号</button><button class="tp-btn" id="acct-cancel" type="button" hidden>取消</button></div>
            <div class="acct-msg" id="acct-msg"></div>
          </div>
          <div class="acct-note">密码只保存在本机浏览器的 <code>chrome.storage.local</code> 中，不会出现在页面快照、轨迹或服务端日志里。</div>
          <ul class="acct-list" id="acct-list"></ul>
          <div class="tp-empty" id="acct-empty">暂未保存任何站点账号</div>
        </div>
      </div>`);
      document.body.appendChild(acctPanel);
      acctPanel.querySelector("#acct-close").addEventListener("click", () => acctPanel.classList.remove("on"));
      acctPanel.querySelector("#ls-refresh").addEventListener("click", () => lsRefreshOverview());
      acctPanel.querySelector("#ls-add-btn").addEventListener("click", async () => {
        const inp = acctPanel.querySelector("#ls-add-url");
        const full = lsNormUrl(inp.value);
        if (!full) { acctMsg("请输入合法的网站域名或网址，如 example.com", "err"); return; }
        const h = lsHostOf(full);
        if (!lsWatchUrls.some((w) => lsHostOf(w) === h)) {
          lsWatchUrls.push(full);
          await lsSaveWatch();
        }
        inp.value = "";
        acctMsg("已加入常查登录态检测：" + h, "ok");
        lsRefreshOne(full);
      });
      acctPanel.querySelector("#ls-add-url").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); acctPanel.querySelector("#ls-add-btn").click(); }
      });
      acctPanel.querySelector("#acct-allow").addEventListener("change", async (e) => {
        await chrome.runtime.sendMessage({ type: "accountsSetPolicy", allowPasswordAutoFill: !!e.target.checked });
        acctMsg(e.target.checked ? "已开启自动填写密码登录" : "已关闭密码自动填写", "ok");
      });
      acctPanel.querySelector("#acct-fill-dom").addEventListener("click", async () => {
        const ctx = await pageContext();
        try {
          const host = ctx.url ? new URL(ctx.url).hostname : "";
          if (host) { acctPanel.querySelector("#acct-domains").value = host; acctMsg("已填入域名：" + host, "ok"); }
          else acctMsg("当前页不是网页", "err");
        } catch (_) { acctMsg("无法解析当前页域名", "err"); }
      });
      acctPanel.querySelector("#acct-cancel").addEventListener("click", () => { resetAcctForm(); acctMsg("", ""); });
      acctPanel.querySelector("#acct-save").addEventListener("click", async () => {
        const payload = {
          id: acctEditId,
          label: acctPanel.querySelector("#acct-label").value,
          domains: acctPanel.querySelector("#acct-domains").value,
          username: acctPanel.querySelector("#acct-user").value,
          password: acctPanel.querySelector("#acct-pass").value,
          note: acctPanel.querySelector("#acct-note").value,
          autoLogin: true
        };
        const r = await chrome.runtime.sendMessage({ type: "accountsSave", account: payload });
        if (!r || !r.ok) { acctMsg((r && r.error) || "保存失败", "err"); return; }
        resetAcctForm();
        acctMsg("已保存到本机账号库", "ok");
        await loadAcctList();
      });
    }
    const on = acctPanel.classList.contains("on");
    if (on) { acctPanel.classList.remove("on"); return; }
    if (tracePanel) tracePanel.classList.remove("on");
    if (histPanel) histPanel.classList.remove("on");
    if (flowPanel) flowPanel.classList.remove("on");
    if (genomePanel) genomePanel.classList.remove("on");
    acctPanel.classList.add("on");
    await loadAcctList();
    if (!lsInitDone) { lsInitDone = true; await lsLoadWatch(); }
    lsEnsureSeedRows();
    lsRefreshOverview();
  }
  $("#btn-accounts").addEventListener("click", () => renderAcctPanel());
  $("#btn-trace").addEventListener("click", () => renderTracePanel());

  // ── v0.50.0 RSI Genome Evolution Drawer ────────────────────────────────
  async function renderGenomePanel() {
    if (!genomePanel) {
      genomePanel = el(`<section class="drawer genome-drawer" id="genome-panel" role="dialog" aria-label="策略基因进化">
        <div class="tp-head"><b>🧬 策略基因进化 (RSI)</b><span class="tp-acts"><button type="button" class="tp-btn" id="genome-refresh">刷新</button><button type="button" class="tp-btn dr-x" id="genome-close" aria-label="关闭">关闭</button></span></div>
        <div class="dr-body" id="genome-body"><div class="tp-empty">读取中…</div></div>
      </section>`);
      document.body.appendChild(genomePanel);
      genomePanel.querySelector("#genome-close").addEventListener("click", () => genomePanel.classList.remove("on"));
      genomePanel.querySelector("#genome-refresh").addEventListener("click", () => {
        genomePanel.classList.remove("on");
        renderGenomePanel();
      });
    }
    const on = genomePanel.classList.contains("on");
    if (on) { genomePanel.classList.remove("on"); return; }
    [tracePanel, histPanel, flowPanel, acctPanel].forEach((p) => { if (p) p.classList.remove("on"); });
    genomePanel.classList.add("on");
    const bodyEl = genomePanel.querySelector("#genome-body");
    try {
      const r = await fetch(api("/api/ext/research/genome"), { headers: hdr() });
      const d = await r.json();
      if (!d || !d.ok) throw new Error((d && d.error) || "读取失败");
      const a = d.active || {};
      const lin = Array.isArray(d.lineage) ? d.lineage.slice().reverse() : [];
      bodyEl.innerHTML =
        `<div class="gd-kpis">` +
          `<div class="gd-kpi"><div class="k">当前基因版本</div><div class="v">v${esc(a.version || 1)}</div></div>` +
          `<div class="gd-kpi"><div class="k">历史回放样本</div><div class="v">${esc(d.history_runs || 0)} 轮</div></div>` +
          `<div class="gd-kpi"><div class="k">红队步频 / 最低轮次</div><div class="v">${esc(a.red_team_every_steps || 8)}步 / ≥${esc(a.min_red_team_rounds || 2)}轮</div></div>` +
          `<div class="gd-kpi"><div class="k">UCT探索 / 浏览器优先域</div><div class="v">${esc(a.uct_c || 1.35)} / ${esc((a.browser_first_hosts || []).length)}</div></div>` +
        `</div>` +
        `<div style="font-size:11.5px;font-weight:700;margin:8px 0 6px;color:var(--text-secondary)">演化谱系（可一键回滚）</div>` +
        lin.map((x) =>
          `<div class="gd-row"><div><b>v${esc(x.version)}</b> · 得分 ${x.fitness_score != null ? esc(x.fitness_score) : "—"}<div style="font-size:10.5px;color:var(--text-tertiary)">${esc(x.note || "种子基因")}</div></div>` +
          (Number(x.version) === Number(a.version) ? `<span class="rbrain-pill ok">生效中</span>` : `<button type="button" class="rbrain-btn gd-rb" data-ver="${esc(x.version)}">回滚</button>`) +
          `</div>`
        ).join("");
      bodyEl.querySelectorAll(".gd-rb").forEach((btn) => btn.addEventListener("click", async () => {
        btn.disabled = true;
        await fetch(api("/api/ext/research/genome/rollback"), { method: "POST", headers: hdr(), body: JSON.stringify({ version: Number(btn.dataset.ver) }) });
        genomePanel.classList.remove("on");
        renderGenomePanel();
      }));
    } catch (e) {
      bodyEl.innerHTML = `<div class="empty">读取失败：${esc((e && e.message) || e)}</div>`;
    }
  }
  if (genomeBtn) genomeBtn.addEventListener("click", () => renderGenomePanel());
  const libraryBtn = $("#btn-library");
  if (libraryBtn) libraryBtn.addEventListener("click", () => openReportLibrary());

  // ── v0.51.0 Full Detached Run Re-Attachment (Unified Stream Handler) ────
  async function attachActiveRun(run) {
    if (!run || (!run.conversation_id && !run.run_id) || busy) return;
    if (run.conversation_id) convId = run.conversation_id;
    activeRunId = String(run.run_id || "");
    if (run.mode && MODES[run.mode]) setMode(run.mode, false);
    if (activeRunBar) { activeRunBar.hidden = true; activeRunBar.classList.remove("done-bar"); }
    busy = true; turnStoppedManual = false; turnUnfinishedReason = ""; lastEventSeq = 0;
    updateSend();
    const sh = aiShell();
    const ctrl = new AbortController(); curCtrl = ctrl;
    const _th2 = createTurnStreamHandler(sh, String(run.goal || ""), { resumed: true });
    try {
      const streamQs = (activeRunId ? "run_id=" + encodeURIComponent(activeRunId) + "&" : "") + "conversation_id=" + encodeURIComponent(convId);
      const res = await fetch(api("/api/ext/ai/stream?" + streamQs + "&after=0"), { headers: hdr({ Accept: "text/event-stream" }), signal: ctrl.signal });
      if (!res.ok) throw new Error("后台任务已过期");
      const rd = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        let idx; while ((idx = buf.indexOf("\n\n")) >= 0) { const ck = buf.slice(0, idx); buf = buf.slice(idx + 2); parseSse(ck, _th2.handle); }
      }
      if (buf.trim()) parseSse(buf, _th2.handle);
      const backoffMs = [1000, 2000, 3000, 5000];
      for (let rc = 0; rc < backoffMs.length && !_th2.state.gotFinalAnswer && !_th2.state.gotDone && !_th2.state.gotError && !_th2.state.gotHandoff && !turnStoppedManual; rc++) {
        agentState("thinking", "正在重连后台任务…(" + (rc + 1) + "/4)");
        await new Promise((r) => setTimeout(r, backoffMs[rc]));
        if (turnStoppedManual) break;
        try {
          const r2 = await fetch(api("/api/ext/ai/stream?" + streamQs + "&after=" + lastEventSeq), { headers: hdr({ Accept: "text/event-stream" }), signal: ctrl.signal });
          if (!r2.ok) break;
          const rd2 = r2.body.getReader(); let b2 = "";
          for (;;) {
            const { value, done } = await rd2.read(); if (done) break;
            b2 += dec.decode(value, { stream: true });
            let i2; while ((i2 = b2.indexOf("\n\n")) >= 0) { const ck = b2.slice(0, i2); b2 = b2.slice(i2 + 2); parseSse(ck, _th2.handle); }
          }
          if (b2.trim()) parseSse(b2, _th2.handle);
        } catch (_) {}
      }
      if (!_th2.state.gotFinalAnswer && !_th2.state.gotError && !_th2.state.gotHandoff && !_th2.state.gotDone && !turnStoppedManual) {
        setTurnStatus("unfinished", "与后台任务流断开，请稍后再试或点击刷新");
      }
    } catch (e) {
      if (e && e.name !== "AbortError") setTurnStatus("unfinished", "无法续接后台任务：" + ((e && e.message) || e));
    } finally {
      if (sh && sh.timer) { clearInterval(sh.timer); sh.timer = null; }
      busy = false; curCtrl = null; hideAiTabChip(); updateSend(); renderLedger(); sessSave(); _syncStore();
    }
  }
  async function checkActiveRunsOnBoot() {
    try {
      const r = await fetch(api("/api/ext/ai/active?client_id=" + encodeURIComponent(cfg.clientId || "")), { headers: hdr() });
      const d = await r.json();
      const runs = (d && Array.isArray(d.runs)) ? d.runs : [];
      const live = runs.find((x) => x && x.running);
      if (live && activeRunBar && activeRunTxt && activeRunAttach) {
        activeRunBar.classList.remove("done-bar");
        activeRunTxt.textContent = "后台仍在运行：" + (live.goal || "任务").slice(0, 22) + "（已 " + (live.steps || 0) + " 步）";
        activeRunAttach.textContent = "回到现场";
        activeRunBar.hidden = false;
        activeRunAttach.onclick = () => attachActiveRun(live);
        if (activeRunDismiss) activeRunDismiss.onclick = () => { activeRunBar.hidden = true; };
        return;
      }
      const nowSec = Date.now() / 1000;
      const fin = runs.find((x) => x && !x.running && x.finished_at && (nowSec - Number(x.finished_at)) <= 600 && x.conversation_id !== convId);
      if (fin && activeRunBar && activeRunTxt && activeRunAttach) {
        activeRunBar.classList.add("done-bar");
        activeRunTxt.textContent = "后台任务刚已完成：" + (fin.goal || "任务").slice(0, 20) + "（共 " + (fin.steps || 0) + " 步）";
        activeRunAttach.textContent = "查看结果";
        activeRunBar.hidden = false;
        activeRunAttach.onclick = () => attachActiveRun(fin);
        if (activeRunDismiss) activeRunDismiss.onclick = () => { activeRunBar.hidden = true; activeRunBar.classList.remove("done-bar"); };
      }
    } catch (_) {}
  }

  (async () => {
    await loadCfg();
    const st = await chrome.storage.local.get(["sidePanelMode", "sidePanelModeAt"]);
    const defaultMode = PROFILE.defaultMode && MODES[PROFILE.defaultMode] ? PROFILE.defaultMode : (MODES.chat ? "chat" : Object.keys(MODES)[0] || "browser");
    if (st.sidePanelMode && MODES[st.sidePanelMode] && Date.now() - (st.sidePanelModeAt || 0) < 60000) setMode(st.sidePanelMode, false);
    else setMode(defaultMode, false);
    const saved = await sessList();
    if (saved.length && Array.isArray(saved[0].messages) && saved[0].messages.length) {
      restoreSession(saved[0]);
    } else {
      welcome();
    }
    await refreshStatus(); updateSend(); autoGrow(); input.focus();
    checkActiveRunsOnBoot();
  })();
})();
