# -*- coding: utf-8 -*-
"""Standalone web search & safe HTTP text fetch tools (v0.54.0).

Extracted from `ext_api.py` so network fetching, gzip/deflate partial recovery,
HTML-to-text parsing, and Bing/DuckDuckGo fallback search live in one clean module.
"""
from __future__ import annotations

import re
import time

class _HTMLTextParser(__import__("html.parser", fromlist=["HTMLParser"]).HTMLParser):
    _SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "canvas", "iframe"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.title_parts = []
        self.in_title = False
        self.text_parts = []
        self.article_parts = None
        self.article_depth = 0
        self.links = []
        self._cur_a = None
        self._cur_a_txt = []
        self.meta_charset = ""

    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        ad = dict(attrs or [])
        if tag == "meta" and not self.meta_charset and ad.get("charset"):
            self.meta_charset = str(ad.get("charset"))
        if tag in self._SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = True
        if tag == "article":
            self.article_depth += 1
            if self.article_parts is None:
                self.article_parts = []
        if tag == "a" and ad.get("href"):
            self._cur_a = str(ad.get("href"))
            self._cur_a_txt = []
        if tag in ("p", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "br", "blockquote", "pre"):
            self.text_parts.append("\n")
            if self.article_parts is not None:
                self.article_parts.append("\n")

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if tag in self._SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = False
        if tag == "article" and self.article_depth > 0:
            self.article_depth -= 1
        if tag == "a" and self._cur_a is not None:
            anchor = re.sub(r"\s+", " ", "".join(self._cur_a_txt)).strip()
            if anchor:
                self.links.append((self._cur_a, anchor[:120]))
            self._cur_a = None
            self._cur_a_txt = []
        if tag in ("p", "div", "section", "article", "li", "tr", "blockquote"):
            self.text_parts.append("\n")
            if self.article_parts is not None:
                self.article_parts.append("\n")

    def handle_data(self, data):
        if self.skip_depth or not data:
            return
        if self.in_title:
            self.title_parts.append(data)
        self.text_parts.append(data)
        if self.article_parts is not None:
            self.article_parts.append(data)
        if self._cur_a is not None:
            self._cur_a_txt.append(data)


def _clean_html_to_text(raw_html, base_url=""):
    p = _HTMLTextParser()
    try:
        p.feed(raw_html or "")
    except Exception:
        pass

    def _norm(parts):
        txt = "".join(parts)
        txt = re.sub(r"[ \t\u00a0\r]+", " ", txt)
        txt = re.sub(r" *\n *", "\n", txt)
        txt = re.sub(r"\n{3,}", "\n\n", txt)
        return txt.strip()

    body_txt = _norm(p.text_parts)
    art_txt = _norm(p.article_parts or []) if p.article_parts else ""
    chosen = art_txt if len(art_txt) >= 800 else body_txt
    title = re.sub(r"\s+", " ", "".join(p.title_parts)).strip()
    links = []
    seen_l = set()
    for href, anchor in p.links:
        full = __import__("urllib.parse", fromlist=["urljoin"]).urljoin(base_url or "", href)
        if full.startswith(("http://", "https://")) and full not in seen_l:
            seen_l.add(full)
            links.append({"text": anchor, "url": full})
        if len(links) >= 50:
            break
    return title, chosen, links


class _HttpStatusError(Exception):
    """HTTP 非 2xx：携带状态码与（部分或完整）响应体，供上层区分 404/403/5xx，绝不盲目提示用浏览器反复重开。"""

    def __init__(self, code, body_text, url, ctype=""):
        Exception.__init__(self, "HTTP %s %s" % (code, url))
        self.code = int(code or 0)
        self.body_text = body_text or ""
        self.url = url
        self.ctype = ctype or ""


def _read_body_safe(resp, max_bytes):
    try:
        return resp.read(max_bytes), True
    except Exception as _re:
        _part = getattr(_re, "partial", b"")
        if isinstance(_part, (bytes, bytearray)) and _part:
            return bytes(_part), False
        # 有些连接在 SSL 层直接 EOF，由上层触发整请求重试
        raise


def _inflate_partial_bytes(raw, wbits):
    """流式解压：中途截断（IncompleteRead/Content-Length 不符）时最大化保留已解出的字节。
    用 max_length 循环排空 unconsumed_tail，再用空输入反复 decompress(b"") 排空内部窗口缓存，
    避免 d.flush() 在未完流上抛 zlib Error -5 而丢弃本次输出。
    """
    import zlib
    def _run(buf):
        d = zlib.decompressobj(wbits)
        out = []
        pos = 0
        n = len(buf)
        step = 1024
        while pos < n:
            seg = buf[pos:pos + step]
            pos += len(seg)
            try:
                while True:
                    out.append(d.decompress(seg, 65536))
                    seg = d.unconsumed_tail
                    if not seg:
                        break
            except Exception:
                if pos <= 1024:
                    return _inflate_partial_fine(buf, wbits)
                # 后半段某块坏掉：先用逐段细粒度把前面段喂完？前面已喂进 d，这里只对出错 seg 做 16B 细分重试不可行（已喂部分不可重复）
                # 因此在粗块出错时从头用细粒度重跑一遍，保证绝不重复喂字节也不丢前半段：
                return _inflate_partial_fine(buf, wbits)
        for _ in range(1000):
            try:
                tail = d.decompress(b"", 65536)
            except Exception:
                break
            if not tail:
                break
            out.append(tail)
        return b"".join(out)
    return _run(raw)


def _inflate_partial_fine(raw, wbits):
    import zlib
    d = zlib.decompressobj(wbits)
    out = []
    i = 0
    n = len(raw)
    while i < n:
        seg = raw[i:i + 32]
        i += len(seg)
        try:
            while True:
                out.append(d.decompress(seg, 65536))
                seg = d.unconsumed_tail
                if not seg:
                    break
        except Exception:
            # 对这 32 字节从头逐字节喂不可行（seg 前半已进 d）；直接结束循环保留此前全部 out
            break
    for _ in range(1000):
        try:
            tail = d.decompress(b"", 65536)
        except Exception:
            break
        if not tail:
            break
        out.append(tail)
    return b"".join(out)


def _decode_raw_body(raw, ctype, headers):
    import zlib
    ce = str((headers or {}).get("Content-Encoding") or "").lower()
    raw = raw or b""
    if "gzip" in ce or raw[:2] == b"\x1f\x8b":
        raw = _inflate_partial_bytes(raw, 16 + zlib.MAX_WBITS) or raw
    elif "deflate" in ce:
        dec = _inflate_partial_bytes(raw, zlib.MAX_WBITS) or _inflate_partial_bytes(raw, -15)
        if dec:
            raw = dec
    m = re.search(r"charset=([\w\-]+)", str(ctype or ""), re.I)
    enc = m.group(1) if m else ""
    if not enc:
        head_bytes = raw[:4096].decode("ascii", "ignore")
        m2 = re.search(r'charset=["\']?([\w\-]+)', head_bytes, re.I)
        if m2:
            enc = m2.group(1)
    for cand in ([enc] if enc else []) + ["utf-8", "gb18030"]:
        if not cand:
            continue
        try:
            return raw.decode(cand, "strict")
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def _http_get_text(url, timeout=20, max_bytes=5 * 1024 * 1024, max_total_sec=None):
    """带连接抖动重试的 HTTP 文本读取：
    - SSL EOF / Connection reset / RemoteDisconnected / 小体积 IncompleteRead / 408/429/5xx：最多 3 次尝试（换 Connection: close）；
    - 纯 read timeout（读取超时）：最多 2 次尝试（慢站点第 3 次大概率仍超时，避免串行卡 66 秒以上）；
    - 全程受 max_total_sec 墙钟预算约束，不会因重试无限拉长。
    """
    import urllib.error
    import urllib.request
    ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
    last_err = None
    t_start = time.time()
    try:
        t_base = float(timeout or 20)
    except Exception:
        t_base = 20.0
    total_budget = float(max_total_sec if max_total_sec else max(28.0, t_base * 2 + 10.0))
    timeouts_seen = 0
    for attempt in range(3):
        elapsed = time.time() - t_start
        if attempt > 0 and elapsed >= total_budget:
            break
        hdrs = {
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.9,text/plain;q=0.8,*/*;q=0.7",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip",
        }
        if attempt > 0:
            hdrs["Connection"] = "close"
        req = urllib.request.Request(url, headers=hdrs)
        try:
            eff_to = min(t_base, max(1.0, total_budget - (time.time() - t_start)))
            with urllib.request.urlopen(req, timeout=eff_to) as resp:
                raw, complete = _read_body_safe(resp, max_bytes)
                final_url = resp.geturl()
                ctype = str(resp.headers.get("Content-Type") or "")
                if not complete and attempt < 2 and len(raw) < 4096 and (time.time() - t_start) < total_budget:
                    raise IOError("incomplete_body_only_%d_bytes" % len(raw))
                return _decode_raw_body(raw, ctype, resp.headers), final_url, ctype
        except urllib.error.HTTPError as he:
            code_h = int(getattr(he, "code", 0) or 0)
            raw_h = b""
            try:
                raw_h, _ = _read_body_safe(he, min(max_bytes, 2 * 1024 * 1024))
            except Exception:
                raw_h = b""
            ctype_h = str((he.headers or {}).get("Content-Type") or "")
            body_h = _decode_raw_body(raw_h, ctype_h, he.headers) if raw_h else ""
            if (code_h in (408, 429) or code_h >= 500) and attempt < 2 and (time.time() - t_start) < total_budget - 0.5:
                last_err = _HttpStatusError(code_h, body_h, getattr(he, "url", url) or url, ctype_h)
                time.sleep(min(0.8 * (attempt + 1), max(0.05, total_budget - (time.time() - t_start))))
                continue
            raise _HttpStatusError(code_h, body_h, getattr(he, "url", url) or url, ctype_h)
        except Exception as ex:
            last_err = ex
            em_l = (str(ex) or type(ex).__name__).lower()
            is_timeout = isinstance(ex, (TimeoutError,)) or "timed out" in em_l or "timeout" in em_l
            if is_timeout:
                timeouts_seen += 1
                if timeouts_seen >= 2:
                    raise
            remain = total_budget - (time.time() - t_start)
            if attempt < 2 and remain > 0.6:
                time.sleep(min(0.4 * (attempt + 1), max(0.05, remain - 0.3)))
                continue
            break
    raise last_err if isinstance(last_err, Exception) else RuntimeError("http_get_failed")


def _unwrap_bing_url(href):
    import base64
    import urllib.parse
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    elif href.startswith("/"):
        href = "https://www.bing.com" + href
    try:
        pu = urllib.parse.urlparse(href)
        if "/aclick" in (pu.path or ""):
            return ""
        qs = urllib.parse.parse_qs(pu.query)
        u = (qs.get("u") or [""])[0]
        if u:
            u2 = u[2:] if u.startswith("a1") else u
            u2 += "=" * (-len(u2) % 4)
            dec = base64.urlsafe_b64decode(u2.encode("ascii")).decode("utf-8", "replace")
            if dec.startswith("http"):
                return dec
        return href if pu.netloc and "bing.com" not in pu.netloc else ""
    except Exception:
        return href if href.startswith("http") and "bing.com" not in href else ""


def _search_attr(tag_txt, name):
    m = re.search(r'\b' + re.escape(name) + r'\s*=\s*("([^"]*)"|\'([^\']*)\')', tag_txt or "", re.I)
    if not m:
        return ""
    return m.group(2) if m.group(2) is not None else (m.group(3) or "")


def _relax_search_query(q):
    """零结果时自动放宽关键词：去引号/OR、去时间噪音词，保留 site: 限定与核心实体词。"""
    t0 = str(q or "").strip()
    cands = []
    t1 = t0.replace('"', " ").replace("“", " ").replace("”", " ").replace("'", " ")
    t1 = re.sub(r"\s+\b(?:OR|AND)\b\s+", " ", t1, flags=re.I)
    t1 = re.sub(r"\s{2,}", " ", t1).strip(" -·,")
    if t1 and t1.lower() != t0.lower():
        cands.append(t1)
    # 第二个候选：去掉月份/年份与英文虚词，保留核心词（最多 8 个词）
    stop_words = {
        "december", "november", "october", "september", "august", "july", "june", "may", "april", "march", "february", "january",
        "dec", "nov", "oct", "sep", "aug", "jul", "jun", "apr", "mar", "feb", "jan", "2023", "2024", "2025", "2026", "2027",
        "the", "and", "for", "with", "from", "latest", "news", "new", "about",
    }
    toks = re.findall(r"site:[\w\.\-]+|[\u4e00-\u9fff]{2,}|[A-Za-z0-9][A-Za-z0-9\.\-_]{1,}", t1)
    keep = []
    for tk in toks:
        if not tk.lower().startswith("site:") and tk.lower() in stop_words:
            continue
        if tk not in keep:
            keep.append(tk)
    t2 = " ".join(keep[:8]).strip()
    if t2 and t2.lower() not in [x.lower() for x in cands + [t0]]:
        cands.append(t2)
    return cands


def t_web_search(query, max_results=8, engine="auto", http_get_fn=None, **kw):
    _get = http_get_fn or _http_get_text
    """联网搜索：Bing HTML 优先，DuckDuckGo HTML 回退；纯标准库，零结果自动放宽关键词重搜。"""
    import urllib.parse
    q = str(query or "").strip()[:300]
    if not q:
        return {"ok": False, "error": "empty_query", "message": "搜索关键词不能为空"}
    n_max = max(1, min(int(max_results or 8), 20))
    used_engine = ""
    errs = []

    def _parse_bing(html_txt):
        out = []
        seen_u = set()
        blocks = re.findall(r'<li[^>]*class="[^"]*b_algo[^"]*"[^>]*>(.*?)</li>', html_txt, re.S | re.I)
        if not blocks:
            # 兜底：抓 <ol id="b_results"> 下所有 <h2> 链接
            m_ol = re.search(r'<ol[^>]*id="b_results"[^>]*>(.*?)</ol>', html_txt, re.S | re.I)
            seg = m_ol.group(1) if m_ol else html_txt
            blocks = re.findall(r'(<h2.*?</h2>(?:.*?(?=<h2|$)))', seg, re.S | re.I)
        for blk in blocks:
            h2 = re.search(r"<h2[^>]*>(.*?)</h2>", blk, re.S | re.I)
            seg = h2.group(1) if h2 else blk
            am = re.search(r"<a\b[^>]*>(.*?)</a>", seg, re.S | re.I)
            if not am:
                continue
            href = _search_attr(am.group(0), "href")
            if not href:
                hm = re.search(r'href\s*=\s*["\']([^"\']+)["\']', am.group(0), re.I)
                href = hm.group(1) if hm else ""
            href = __import__("html").unescape(href)
            url = _unwrap_bing_url(href)
            if url.startswith("https://www.bing.com/") or url.startswith("https://bing.com/"):
                if "/ck/a" in url:
                    url = _unwrap_bing_url(url)
            if not url.startswith("http") or "bing.com/search" in url or "javascript:" in url:
                continue
            if url in seen_u:
                continue
            seen_u.add(url)
            title = __import__("html").unescape(re.sub(r"<[^>]+>", " ", am.group(1)))
            title = re.sub(r"\s+", " ", title).strip()
            pm = re.search(r"<p\b[^>]*>(.*?)</p>", blk, re.S | re.I)
            if not pm:
                pm = re.search(r'class="[^"]*b_caption[^"]*"[^>]*>(.*?)</(?:div|p)>', blk, re.S | re.I)
            snip = __import__("html").unescape(re.sub(r"<[^>]+>", " ", pm.group(1))) if pm else ""
            snip = re.sub(r"\s+", " ", snip).strip()
            if title:
                out.append({"title": title, "url": url, "snippet": snip[:400]})
        return out

    def _parse_ddg(html_txt):
        out = []
        seen_u = set()
        blocks = re.split(r'class=["\'][^"\']*\bresult\b[^"\']*["\']', html_txt)
        for blk in blocks[1:]:
            am = None
            for a_m in re.finditer(r"<a\b[^>]*>.*?</a>", blk, re.S | re.I):
                if "result__a" in _search_attr(a_m.group(0).split(">", 1)[0] + ">", "class"):
                    am = a_m
                    break
            if not am:
                continue
            href = __import__("html").unescape(_search_attr(am.group(0).split(">", 1)[0] + ">", "href"))
            u = (urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg") or [""])[0]
            url = urllib.parse.unquote(u) if u else href
            title = __import__("html").unescape(re.sub(r"<[^>]+>", " ", am.group(0)))
            # 去掉首尾标签文本干扰，仅取 </a> 内部文字
            inner = re.sub(r"^<a\b[^>]*>|</a>$", "", am.group(0), flags=re.I)
            title = __import__("html").unescape(re.sub(r"<[^>]+>", " ", inner))
            title = re.sub(r"\s+", " ", title).strip()
            sm = re.search(r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>', blk, re.S)
            snip = __import__("html").unescape(re.sub(r"<[^>]+>", " ", sm.group(1))) if sm else ""
            snip = re.sub(r"\s+", " ", snip).strip()
            if url.startswith("http") and title and url not in seen_u:
                seen_u.add(url)
                out.append({"title": title, "url": url, "snippet": snip[:400]})
        return out

    eng = str(engine or "auto").strip().lower()
    if eng in ("bing", "duckduckgo", "ddg"):
        order = ["bing", "duckduckgo"] if eng == "bing" else ["duckduckgo", "bing"]
    else:
        order = ["bing", "duckduckgo"]

    def _run_once(query_str):
        r_all, u_eng, r_errs = [], "", []
        for e in order:
            try:
                if e == "bing":
                    u = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query_str, "setlang": "zh-hans", "count": 20})
                    h, _, _ = _get(u, timeout=18)
                    if "b_captcha" in h or "Verify you are human" in h or "b_content" not in h and "b_results" not in h and len(_parse_bing(h)) == 0:
                        r_errs.append("bing: captcha_or_invalid_page")
                        continue
                    rr = _parse_bing(h)
                else:
                    u = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query_str})
                    h, _, _ = _get(u, timeout=18)
                    rr = _parse_ddg(h)
                if len(rr) > len(r_all):
                    r_all, u_eng = rr, e
                if len(rr) >= 2:
                    r_all, u_eng = rr, e
                    break
            except Exception as ex:
                _cd = getattr(ex, "code", None)
                r_errs.append("%s: %s" % (e, ("HTTP %s" % _cd) if _cd else str(ex)[:140]))
        return r_all, u_eng, r_errs

    results, used_engine, e1 = _run_once(q)
    errs.extend(e1)
    used_q = q
    relaxed_from = ""
    if not results:
        for cq in _relax_search_query(q)[:2]:
            r2, ue2, ee2 = _run_once(cq)
            errs.extend(ee2)
            if r2:
                results, used_engine, used_q = r2, ue2, cq
                relaxed_from = q
                break
    results = results[:n_max]
    if not results:
        return {"ok": False, "error": "search_empty", "query": q, "count": 0,
                "message": "原关键词和放宽后的关键词都没返回可解析结果（%s）" % ("; ".join(errs[:4]) or "空结果"),
                "hint": "这说明搜索页可能是验证页/JS 渲染页或网络拒绝直连。可：①换更简短的关键词（3~6 个核心词）再搜；②用 browser_open 打开 https://www.bing.com/search?q=关键词 后用 browser_snapshot 或 browser_read 看页面真实结果。"}
    out = {"ok": True, "engine": used_engine or "bing", "query": used_q, "count": len(results), "results": results,
           "hint": "这些是搜索结果摘要。挑最相关的链接用 web_fetch(url=...) 读全文；需要登录或 JS 动态加载的页面用 browser_open 打开后用 browser_read 读取。"}
    if relaxed_from:
        out["relaxed_from"] = relaxed_from
        out["message"] = "原关键词「%s」无结果，已自动放宽为「%s」并搜到 %d 条结果。" % (relaxed_from, used_q, len(results))
    return out


def t_web_fetch(url, max_chars=20000, offset=0, http_get_fn=None, **kw):
    _get = http_get_fn or _http_get_text
    """直接抓取公开网页并抽取正文（支持长文 offset 分页、JSON 接口正文格式化、HTTP 状态码精确提示）。"""
    import json as _json_wf
    u = str(url or "").strip()
    if not u.startswith(("http://", "https://")):
        return {"ok": False, "error": "bad_url", "url": u, "message": "url 必须是 http:// 或 https:// 开头"}
    try:
        mc = max(1000, min(int(max_chars or 20000), 40000))
    except Exception:
        mc = 20000
    try:
        off = max(0, int(offset or 0))
    except Exception:
        off = 0
    try:
        html_txt, final_url, ctype = _get(u, timeout=22)
    except _HttpStatusError as he:
        code = int(getattr(he, "code", 0) or 0)
        sc_u = str(getattr(he, "url", "") or u)
        if code in (404, 410):
            msg = "目标链接已失效或不存在（HTTP %d）。这不是网络故障，重复打开同一 URL 没有用。" % code
            hint = "请不要再用 browser_open 反复打开这个 404 链接；请用 web_search 搜索该文章/页面的标题或主题关键词找到新的有效链接，或改读该站点首页/栏目页。"
        elif code in (401, 403, 429):
            msg = "站点拒绝了直接抓取（HTTP %d：需要登录态、反爬拦截或触发限流）。" % code
            hint = "若该站需要登录态，先用 browser_login_state(url=...) 检查登录态，已登录则用 browser_open + browser_read 在真实浏览器里读取；若只是限流（429），可先用 web_search 换其它来源，稍后或换浏览器再读。"
        else:
            msg = "目标服务器返回 HTTP %d 错误（服务端异常或拒绝访问）。" % code
            hint = "可稍后重试一次；若持续报错，请换 web_search 找同一内容在其它站点或镜像的来源，或用 browser_open 在真实浏览器里查看。"
        return {"ok": False, "error": "http_%d" % code, "code": "http_%d" % code, "status_code": code,
                "url": sc_u, "retryable": code in (408, 429) or code >= 500,
                "message": msg, "hint": hint}
    except Exception as ex:
        em = str(ex) or type(ex).__name__
        em_low = em.lower()
        kind_net = "timeout" if ("timed out" in em_low or "timeout" in em_low) else "network"
        return {"ok": False, "error": "fetch_%s_error" % kind_net, "code": "fetch_%s_error" % kind_net,
                "url": u, "retryable": True, "message": "直接网络抓取在重试后仍失败（%s: %s）。" % (type(ex).__name__, em[:180]),
                "hint": "该站可能对直连 IP 做了连接层拦截/限流（SSL 提前断开），或暂时网络超时。建议：①用 web_search 搜同一主题换其它可达来源（已按超时与连接预算自动重试）；②必须用真实浏览器渲染或带登录态时，再用 browser_open(url) + browser_read 读取（单次失败不要死循环重开同一 URL）。"}
    ct_low = (ctype or "").lower()
    _bin_tokens = ("pdf", "zip", "octet-stream", "image/", "audio/", "video/", "font/",
                   "msword", "officedocument", "vnd.rar", "vnd.ms-", "application/gzip", "application/x-7z")
    if any(_bt in ct_low for _bt in _bin_tokens):
        return {"ok": False, "error": "binary_content", "code": "binary_content", "url": final_url,
                "content_type": ctype, "retryable": False,
                "message": "目标返回的是二进制文件（%s），不是可直接阅读的网页文本。" % (ctype or "binary"),
                "hint": "PDF/文档附件可改用 browser_open 在真实浏览器内打开后再用 browser_read / browser_vision 查看；若只是要资料文字，优先用 web_search 找 HTML 网页版或其他文本来源，不要反复 web_fetch 同一二进制地址。"}
    st = (html_txt or "").lstrip()
    is_json = ("json" in ct_low) or (st.startswith("{") and st.rstrip().endswith("}")) or (st.startswith("[") and st.rstrip().endswith("]"))
    title = u
    links = []
    txt_all = html_txt or ""
    if is_json:
        try:
            obj = _json_wf.loads(txt_all)
            if isinstance(obj, dict) and isinstance(obj.get("hits"), list) and obj["hits"]:
                # HN Algolia 等 hits 结构直接整理成可读条目（标题/链接/分数/作者/时间/正文）
                lines_h = []
                for _h in obj["hits"][:40]:
                    if not isinstance(_h, dict):
                        continue
                    _t = _h.get("title") or _h.get("story_title") or ""
                    _u = _h.get("url") or (("https://news.ycombinator.com/item?id=" + str(_h.get("objectID"))) if _h.get("objectID") else "")
                    _meta = " | ".join(str(x) for x in [_h.get("points") and ("points:%s" % _h.get("points")), _h.get("author") and ("by:%s" % _h.get("author")), _h.get("created_at")] if x)
                    lines_h.append("标题：%s\n链接：%s\n%s" % (_t, _u, _meta) + (("\n内容：" + str(_h.get("story_text") or "")[:1200]) if _h.get("story_text") else ""))
                    if _u.startswith("http"):
                        links.append({"text": _t[:80] or _u, "url": _u})
                txt_all = "\n\n".join(lines_h) or _json_wf.dumps(obj, ensure_ascii=False)
                title = "JSON 数据（%d 条记录）" % len(obj["hits"])
            else:
                txt_all = _json_wf.dumps(obj, ensure_ascii=False, indent=None)
                title = "JSON 数据"
        except Exception:
            pass
    elif "html" not in ct_low and not st.startswith("<"):
        pass
    else:
        title, txt_all, links = _clean_html_to_text(html_txt, final_url)
    total = len(txt_all)
    chunk = txt_all[off:off + mc]
    if off >= total and total > 0:
        return {"ok": True, "url": final_url, "title": title, "total_chars": total, "offset": off,
                "returned_chars": 0, "has_more": False, "text": "", "links": links[:40],
                "offset_out_of_range": True,
                "hint": "offset=%d 已超出正文总长度 %d，正文已全部读完（或不需再翻页）；若未看过开头请用 offset=0 重新读取。" % (off, total)}
    out = {"ok": True, "url": final_url, "title": title, "total_chars": total, "offset": off,
           "returned_chars": len(chunk), "has_more": (off + len(chunk)) < total,
           "text": chunk, "links": links[:40]}
    if total < 200:
        out["empty_content"] = True
        out["hint"] = "抓到的正文很少，页面很可能由 JS 动态渲染、需要登录或正文在 canvas/图片里；可用 browser_open 打开后用 browser_read 或 browser_vision 读取。"
    return out


