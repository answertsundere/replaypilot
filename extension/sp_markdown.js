// @ts-check
/**
 * Pure HTML escaping, enhanced Markdown rendering, and SSE frame parsing (v0.54.0).
 * Zero enterprise-specific tokens; shared by both Enterprise and Open editions.
 */
(function (root) {
  "use strict";

  /** @param {any} s @returns {string} */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c] || c));
  }

  /** @param {string} html @returns {Element} */
  function el(html) {
    const d = document.createElement("div");
    d.innerHTML = String(html || "").trim();
    return /** @type {Element} */ (d.firstChild);
  }

  /** @param {string} text @returns {string} */
  function cleanUiPromptPrefix(text) {
    let s = String(text || "").trim();
    s = s.replace(/^(?:任务已完成|本轮已完成)\s*[·•]\s*/, "");
    s = s.replace(/^[·•\s]*共\s*\d+\s*步\s*[·•\s]+用时\s*[\d.]+\s*s\s*/i, "");
    s = s.replace(/^共执行\s*\d+\s*个动作\s*[·•]\s*用时\s*[\d.]+\s*s\s*/i, "");
    return s.trim();
  }

  /** @param {any} raw @returns {string} */
  function renderProcNoteHtml(raw) {
    return esc(String(raw || "").trim().slice(0, 800))
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  /** @param {string} src @returns {string} */
  function md(src) {
    const lines = String(src || "").replace(/\r\n?/g, "\n").split("\n");
    /** @type {string[]} */
    const out = [];
    let i = 0;
    /** @type {"ul"|"ol"|null} */
    let list = null;
    /** @param {string} s */
    const inline = (s) => esc(s)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
      .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<i>$2</i>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    const closeList = () => {
      if (list) {
        out.push(list === "ul" ? "</ul>" : "</ol>");
        list = null;
      }
    };
    while (i < lines.length) {
      const l = lines[i];
      if (/^```/.test(l)) {
        closeList();
        const lang = l.slice(3).trim() || "code";
        const buf = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
        i++;
        out.push(`<div class="md-code-wrap"><div class="md-code-hd"><span>${esc(lang)}</span><button type="button" class="md-mini-btn md-copy-code">复制</button></div><pre><code>${esc(buf.join("\n"))}</code></pre></div>`);
        continue;
      }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        closeList();
        /** @param {string} row */
        const cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const th = cells(l);
        i += 2;
        const rows = [];
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
        const tbl = "<table><thead><tr>" + th.map((c) => "<th>" + inline(c) + "</th>").join("") + "</tr></thead><tbody>" +
          rows.map((r) => "<tr>" + r.map((c) => "<td>" + inline(c) + "</td>").join("") + "</tr>").join("") + "</tbody></table>";
        out.push(`<div class="md-table-wrap"><div class="md-tbl-bar"><button type="button" class="md-mini-btn md-copy-tbl">复制表格</button><button type="button" class="md-mini-btn md-csv-tbl">导出 CSV</button></div><div class="md-tbl-scroll">${tbl}</div></div>`);
        continue;
      }
      const h = l.match(/^(#{1,3})\s+(.*)$/);
      if (h) { closeList(); out.push("<h" + h[1].length + ">" + inline(h[2]) + "</h" + h[1].length + ">"); i++; continue; }
      if (/^\s*[-*•]\s+/.test(l)) {
        if (list !== "ul") { closeList(); out.push("<ul>"); list = "ul"; }
        out.push("<li>" + inline(l.replace(/^\s*[-*•]\s+/, "")) + "</li>");
        i++;
        continue;
      }
      const ol = l.match(/^\s*(\d+)[.)]\s+(.*)$/);
      if (ol) {
        if (list !== "ol") { closeList(); out.push("<ol>"); list = "ol"; }
        out.push("<li>" + inline(ol[2]) + "</li>");
        i++;
        continue;
      }
      if (/^\s*(---|\*\*\*)\s*$/.test(l)) { closeList(); out.push("<hr>"); i++; continue; }
      if (!l.trim()) { closeList(); i++; continue; }
      closeList();
      out.push("<p>" + inline(l) + "</p>");
      i++;
    }
    closeList();
    return out.join("");
  }

  /**
   * Parse one SSE block and invoke cb(eventName, parsedData).
   * @param {string} chunk
   * @param {(ev: string, data: any) => void} cb
   */
  function parseSse(chunk, cb) {
    let ev = "message";
    /** @type {string[]} */
    const data = [];
    for (const line of String(chunk || "").split(/\r?\n/)) {
      if (!line || line.startsWith(":")) continue;
      if (line.startsWith("event:")) ev = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trim());
    }
    if (!data.length) return;
    try { cb(ev, JSON.parse(data.join("\n"))); } catch (e) { if (typeof console !== "undefined" && console.warn) console.warn("sse parse", e, data.join("\n").slice(0, 200)); }
  }

  const api = { esc, el, md, renderProcNoteHtml, cleanUiPromptPrefix, parseSse };
  if (typeof root === "object" && root) root.__SPMarkdown = api;
  if (typeof module === "object" && module && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this));
