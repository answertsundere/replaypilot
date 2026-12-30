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


_API_UA_HOSTS = ("sec.gov", "api.crossref.org", "wikipedia.org", "eutils.ncbi.nlm.nih.gov", "export.arxiv.org")


def _select_ua(url):
    u_low = str(url or "").lower()
    if any(h in u_low for h in _API_UA_HOSTS):
        return "ResearchCopilot/0.58 (open-research-client; contact: research@example.com)"
    return ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _http_get_text(url, timeout=20, max_bytes=5 * 1024 * 1024, max_total_sec=None):
    """带连接抖动重试的 HTTP 文本读取：
    - SSL EOF / Connection reset / RemoteDisconnected / 小体积 IncompleteRead / 408/429/5xx：最多 3 次尝试（换 Connection: close）；
    - 纯 read timeout（读取超时）：最多 2 次尝试（慢站点第 3 次大概率仍超时，避免串行卡 66 秒以上）；
    - 全程受 max_total_sec 墙钟预算约束，不会因重试无限拉长。
    """
    import urllib.error
    import urllib.request
    ua = _select_ua(url)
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


def _has_cjk(text):
    return bool(re.search(r"[\u4e00-\u9fff]", str(text or "")))


def _strip_tags(raw):
    import html as _h
    return re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", str(raw or "")))).strip()


def _search_rss_items(xml_txt, limit, source_name, unwrap_bing=False):
    import xml.etree.ElementTree as ET
    out = []
    seen = set()
    try:
        root = ET.fromstring((xml_txt or "").lstrip("\ufeff \t\r\n"))
    except Exception:
        return out
    for it in root.iter():
        tag = it.tag.split("}")[-1].lower()
        if tag != "item":
            continue
        title = link = desc = pub = ""
        for ch in list(it):
            ct = ch.tag.split("}")[-1].lower()
            txt = (ch.text or "").strip()
            if ct == "title" and not title:
                title = _strip_tags(txt)
            elif ct == "link" and not link:
                link = txt
            elif ct == "description" and not desc:
                desc = _strip_tags(txt)
            elif ct == "pubdate" and not pub:
                pub = txt[:25]
        if unwrap_bing and ("bing.com/news/apiclick" in link or "bing.com/ck/a" in link):
            try:
                import urllib.parse as _up
                u_q = (_up.parse_qs(_up.urlparse(link).query).get("url") or [""])[0]
                link = _up.unquote(u_q) if u_q.startswith("http") else (_unwrap_bing_url(link) or link)
            except Exception:
                pass
        if link.startswith("http") and title and link not in seen:
            seen.add(link)
            item = {"title": title[:200], "url": link, "snippet": desc[:400], "source": source_name}
            if pub:
                item["published_at"] = pub
            out.append(item)
            if len(out) >= limit:
                break
    return out


def _search_bing_news(q, limit, _get):
    import urllib.parse as _up
    u = "https://www.bing.com/news/search?" + _up.urlencode({"q": q, "format": "rss", "setlang": "zh-hans" if _has_cjk(q) else "en-us"})
    xml_txt, _, _ = _get(u, timeout=10)
    return _search_rss_items(xml_txt, limit, "bing_news", unwrap_bing=True)


def _search_google_news(q, limit, _get):
    import urllib.parse as _up
    params = {"q": q}
    if _has_cjk(q):
        params.update({"hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"})
    else:
        params.update({"hl": "en-US", "gl": "US", "ceid": "US:en"})
    u = "https://news.google.com/rss/search?" + _up.urlencode(params)
    xml_txt, _, _ = _get(u, timeout=10)
    return _search_rss_items(xml_txt, limit, "google_news")


def _search_baidu(q, limit, _get):
    import urllib.parse as _up
    u = "https://www.baidu.com/s?" + _up.urlencode({"wd": q, "rn": min(20, max(10, limit + 4))})
    h, _, _ = _get(u, timeout=10)
    if "wappass.baidu.com" in h or "安全验证" in h[:2000]:
        return []
    out = []
    seen = set()
    blocks = re.split(r'<div[^>]+class="[^"]*\b(?:result|c-container)\b[^"]*"', h)
    for blk in blocks[1:]:
        hm = re.search(r"<h3[^>]*>(.*?)</h3>", blk, re.S | re.I)
        if not hm:
            continue
        am = re.search(r"<a\b[^>]*>(.*?)</a>", hm.group(1), re.S | re.I)
        if not am:
            continue
        href = __import__("html").unescape(_search_attr(am.group(0).split(">", 1)[0] + ">", "href"))
        if not href.startswith("http"):
            continue
        title = _strip_tags(re.sub(r"^<a\b[^>]*>|</a>$", "", am.group(0), flags=re.I))
        if not title or href in seen:
            continue
        seen.add(href)
        sm = re.search(r'class="[^"]*(?:content-right|c-abstract|c-span-last|c-color-text)[^"]*"[^>]*>(.*?)</(?:div|span|p)>', blk, re.S | re.I)
        snip = _strip_tags(sm.group(1)) if sm else ""
        if not snip:
            snip = _strip_tags(re.sub(r"<h3.*?</h3>", "", blk, count=1, flags=re.S | re.I))[:260]
        out.append({"title": title[:200], "url": href, "snippet": snip[:380], "source": "baidu"})
        if len(out) >= limit:
            break
    return out


def _search_hn(q, limit, _get):
    import json as _j
    import urllib.parse as _up
    u = "https://hn.algolia.com/api/v1/search?" + _up.urlencode({"query": q, "hitsPerPage": min(20, limit)})
    txt, _, _ = _get(u, timeout=10)
    data = _j.loads(txt)
    out = []
    for hit in (data.get("hits") or [])[:limit]:
        if not isinstance(hit, dict):
            continue
        title = str(hit.get("title") or hit.get("story_title") or "").strip()
        oid = str(hit.get("objectID") or "").strip()
        url = str(hit.get("url") or (f"https://news.ycombinator.com/item?id={oid}" if oid else "")).strip()
        if not title or not url.startswith("http"):
            continue
        pts = hit.get("points")
        cmts = hit.get("num_comments")
        dt_s = str(hit.get("created_at") or "")[:10]
        meta = " | ".join(x for x in [
            f"points:{pts}" if pts is not None else "",
            f"comments:{cmts}" if cmts is not None else "",
            f"by:{hit.get('author')}" if hit.get("author") else "",
            dt_s,
        ] if x)
        body_s = _strip_tags(hit.get("story_text") or "")[:240]
        snip = f"[{meta}] {body_s}".strip() if body_s else meta
        item = {"title": title[:200], "url": url, "snippet": snip[:400], "source": "hn"}
        if dt_s:
            item["published_at"] = dt_s
        out.append(item)
    return out


def _search_github(q, limit, _get):
    import json as _j
    import urllib.parse as _up
    out = []
    seen = set()
    ql = q.lower()
    want_issues = any(k in ql for k in ("issue", "bug", "error", "fail", "regression", "crash", "fix", "limit", "报错", "失败", "缺陷"))
    endpoints = [("issues", "https://api.github.com/search/issues?"), ("repos", "https://api.github.com/search/repositories?")] if want_issues else [("repos", "https://api.github.com/search/repositories?"), ("issues", "https://api.github.com/search/issues?")]
    per = max(2, min(10, limit))
    for kind, base_u in endpoints:
        if len(out) >= limit:
            break
        params = {"q": q, "per_page": per}
        if kind == "repos":
            params["sort"] = "stars"
        try:
            txt, _, _ = _get(base_u + _up.urlencode(params), timeout=10)
            data = _j.loads(txt)
        except Exception:
            continue
        for it in (data.get("items") or []):
            if not isinstance(it, dict):
                continue
            url = str(it.get("html_url") or "").strip()
            if not url.startswith("http") or url in seen:
                continue
            seen.add(url)
            if kind == "repos":
                name = str(it.get("full_name") or it.get("name") or "").strip()
                stars = it.get("stargazers_count", 0)
                upd = str(it.get("updated_at") or "")[:10]
                desc = str(it.get("description") or "").strip()
                out.append({"title": f"{name} (★{stars})", "url": url, "snippet": f"[GitHub Repo · {it.get('language') or 'code'} · updated:{upd}] {desc}"[:400], "source": "github", "published_at": upd})
            else:
                title = str(it.get("title") or "").strip()
                upd = str(it.get("updated_at") or "")[:10]
                body = re.sub(r"\s+", " ", str(it.get("body") or "")).strip()[:240]
                out.append({"title": f"[Issue:{it.get('state','')}] {title}"[:200], "url": url, "snippet": f"[comments:{it.get('comments',0)} · {upd}] {body}"[:400], "source": "github", "published_at": upd})
            if len(out) >= limit:
                break
    return out


def _search_sec_edgar(q, limit, _get):
    import json as _j
    import urllib.parse as _up
    u = "https://efts.sec.gov/LATEST/search-index?" + _up.urlencode({
        "q": q, "forms": "10-K,20-F,10-Q,8-K", "from": 0, "size": min(15, limit),
    })
    txt, _, _ = _get(u, timeout=12)
    data = _j.loads(txt)
    out = []
    for hit in ((data.get("hits") or {}).get("hits") or [])[:limit]:
        src = hit.get("_source") or {}
        adsh = str(src.get("adsh") or "").strip()
        ciks = src.get("ciks") or []
        cik_num = str(ciks[0]).lstrip("0") if ciks else ""
        hid = str(hit.get("_id") or "")
        doc_name = hid.split(":", 1)[1] if ":" in hid else ""
        if cik_num and adsh:
            adsh_nodash = adsh.replace("-", "")
            url = f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{adsh_nodash}/{doc_name or (adsh + '-index.htm')}"
        else:
            url = "https://www.sec.gov/edgar/search/#/" + _up.urlencode({"q": q})
        names = src.get("display_names") or []
        ent = str(names[0] if names else (src.get("entity_name") or "SEC Filing")).strip()
        form = str(src.get("form") or src.get("file_type") or "").strip()
        fdate = str(src.get("file_date") or "").strip()
        desc = re.sub(r"\s+", " ", " ".join(str(x) for x in (src.get("file_description") or [src.get("biz_locations") or ""]))).strip()
        out.append({
            "title": f"{ent} — {form} ({fdate})"[:200],
            "url": url,
            "snippet": f"[SEC EDGAR {form} · {fdate}] {desc}"[:400],
            "source": "sec",
            "published_at": fdate,
        })
    return out


def _search_crossref(q, limit, _get):
    import json as _j
    import urllib.parse as _up
    u = "https://api.crossref.org/works?" + _up.urlencode({"query": q, "rows": min(15, limit)})
    txt, _, _ = _get(u, timeout=12)
    data = _j.loads(txt)
    out = []
    for it in ((data.get("message") or {}).get("items") or [])[:limit]:
        titles = it.get("title") or []
        title = _strip_tags(titles[0] if titles else "")
        doi = str(it.get("DOI") or "").strip()
        url = str(it.get("URL") or (f"https://doi.org/{doi}" if doi else "")).strip()
        if not title or not url.startswith("http"):
            continue
        venue = (it.get("container-title") or [""])[0]
        yr = ""
        for key_d in ("published-print", "published-online", "issued", "created"):
            parts = ((it.get(key_d) or {}).get("date-parts") or [[]])
            if parts and parts[0]:
                yr = str(parts[0][0])
                break
        cites = it.get("is-referenced-by-count", 0)
        abst = _strip_tags(it.get("abstract") or "")[:240]
        meta = " · ".join(x for x in [venue, yr, f"citations:{cites}" if cites else ""] if x)
        out.append({
            "title": title[:200],
            "url": url,
            "snippet": f"[{meta}] {abst}".strip()[:400],
            "source": "crossref",
            "published_at": yr,
        })
    return out


def _search_pubmed(q, limit, _get):
    import json as _j
    import urllib.parse as _up
    u1 = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + _up.urlencode({
        "db": "pubmed", "term": q, "retmax": min(15, limit), "retmode": "json", "sort": "relevance",
    })
    t1, _, _ = _get(u1, timeout=10)
    ids = ((_j.loads(t1).get("esearchresult") or {}).get("idlist") or [])[:limit]
    if not ids:
        return []
    u2 = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + _up.urlencode({
        "db": "pubmed", "id": ",".join(ids), "retmode": "json",
    })
    t2, _, _ = _get(u2, timeout=10)
    res_map = (_j.loads(t2).get("result") or {})
    out = []
    for pmid in ids:
        rec = res_map.get(str(pmid))
        if not isinstance(rec, dict):
            continue
        title = _strip_tags(rec.get("title") or "")
        if not title:
            continue
        journal = str(rec.get("fulljournalname") or rec.get("source") or "").strip()
        pubd = str(rec.get("pubdate") or "").strip()
        authors = ", ".join(str(a.get("name") or "") for a in (rec.get("authors") or [])[:3] if isinstance(a, dict))
        out.append({
            "title": title[:200],
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "snippet": f"[PubMed · {journal} · {pubd}] {authors}".strip()[:400],
            "source": "pubmed",
            "published_at": pubd[:20],
        })
    return out


def _search_arxiv(q, limit, _get):
    import urllib.parse as _up
    import xml.etree.ElementTree as ET
    u = "https://export.arxiv.org/api/query?" + _up.urlencode({
        "search_query": f"all:{q}", "start": 0, "max_results": min(15, limit),
    })
    xml_txt, _, _ = _get(u, timeout=12)
    out = []
    try:
        root = ET.fromstring((xml_txt or "").lstrip("\ufeff \t\r\n"))
    except Exception:
        return out
    for ent in root.iter():
        if ent.tag.split("}")[-1].lower() != "entry":
            continue
        title = eid = summ = pub = ""
        for ch in list(ent):
            ct = ch.tag.split("}")[-1].lower()
            txt = (ch.text or "").strip()
            if ct == "title" and not title:
                title = re.sub(r"\s+", " ", txt)
            elif ct == "id" and not eid:
                eid = txt.replace("http://arxiv.org/", "https://arxiv.org/")
            elif ct == "summary" and not summ:
                summ = re.sub(r"\s+", " ", txt)
            elif ct == "published" and not pub:
                pub = txt[:10]
        if eid.startswith("http") and title:
            out.append({
                "title": title[:200],
                "url": eid,
                "snippet": f"[arXiv · {pub}] {summ}"[:400],
                "source": "arxiv",
                "published_at": pub,
            })
            if len(out) >= limit:
                break
    return out


def _search_wiki(q, limit, _get, lang="auto"):
    import json as _j
    import urllib.parse as _up
    use_zh = (lang == "zh") or (lang == "auto" and _has_cjk(q))
    host = "zh.wikipedia.org" if use_zh else "en.wikipedia.org"
    src_name = "wiki_zh" if use_zh else "wiki_en"
    u = f"https://{host}/w/api.php?" + _up.urlencode({
        "action": "query", "list": "search", "srsearch": q, "srlimit": min(10, limit), "format": "json",
    })
    txt, _, _ = _get(u, timeout=10)
    data = _j.loads(txt)
    out = []
    for it in ((data.get("query") or {}).get("search") or [])[:limit]:
        title = str(it.get("title") or "").strip()
        if not title:
            continue
        url = f"https://{host}/wiki/" + _up.quote(title.replace(" ", "_"))
        snip = _strip_tags(it.get("snippet") or "")
        out.append({"title": title[:200], "url": url, "snippet": f"[Wikipedia] {snip}"[:400], "source": src_name})
    return out


_BILI_BUVID_CACHE = {"ts": 0.0, "b3": ""}


def _get_bili_buvid3(_get):
    import json as _j
    now = time.time()
    if _BILI_BUVID_CACHE["b3"] and (now - _BILI_BUVID_CACHE["ts"]) < 1800:
        return _BILI_BUVID_CACHE["b3"]
    try:
        txt, _, _ = _get("https://api.bilibili.com/x/frontend/finger/spi", timeout=8)
        d = (_j.loads(txt) or {}).get("data") or {}
        b3 = str(d.get("b_3") or "").strip()
        if b3:
            _BILI_BUVID_CACHE["ts"] = now
            _BILI_BUVID_CACHE["b3"] = b3
            return b3
    except Exception:
        pass
    return ""


def _http_get_with_headers(url, headers=None, timeout=12):
    """Lightweight stdlib GET with custom headers (used for Bilibili buvid3 / V2EX / YouTube)."""
    import gzip as _gz
    import urllib.request as _ur
    import zlib as _zl
    hdrs = {"User-Agent": _select_ua(url), "Accept": "*/*", "Accept-Encoding": "gzip, deflate"}
    if isinstance(headers, dict):
        hdrs.update(headers)
    req = _ur.Request(url, headers=hdrs, method="GET")
    with _ur.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024)
        enc = str(resp.headers.get("Content-Encoding") or "").lower()
        ct = str(resp.headers.get("Content-Type") or "")
        final_u = resp.geturl() or url
    if "gzip" in enc:
        try:
            raw = _gz.decompress(raw)
        except Exception:
            pass
    elif "deflate" in enc:
        try:
            raw = _zl.decompress(raw)
        except Exception:
            try:
                raw = _zl.decompress(raw, -_zl.MAX_WBITS)
            except Exception:
                pass
    return raw.decode("utf-8", "replace"), final_u, ct


def _search_bilibili(q, limit, _get):
    import json as _j
    import urllib.parse as _up
    u = "https://api.bilibili.com/x/web-interface/search/type?" + _up.urlencode({
        "search_type": "video", "keyword": q, "page": 1, "page_size": min(20, max(5, limit)),
    })
    if _get is _http_get_text:
        b3 = _get_bili_buvid3(_get)
        hdrs = {"Referer": "https://search.bilibili.com/"}
        if b3:
            hdrs["Cookie"] = f"buvid3={b3}"
        txt, _, _ = _http_get_with_headers(u, headers=hdrs, timeout=12)
    else:
        txt, _, _ = _get(u, timeout=12)
    data = _j.loads(txt)
    if data.get("code") not in (0, None):
        raise RuntimeError(f"bili_code_{data.get('code')}")
    items = ((data.get("data") or {}).get("result") or [])[:limit]
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        bvid = str(it.get("bvid") or "").strip()
        title = _strip_tags(str(it.get("title") or "")).strip()
        if not bvid or not title:
            continue
        author = str(it.get("author") or "").strip()
        play = it.get("play") or 0
        danmaku = it.get("video_review") or it.get("danmaku") or 0
        dur = str(it.get("duration") or "").strip()
        desc = re.sub(r"\s+", " ", str(it.get("description") or "")).strip()[:200]
        snip = f"[B站 · UP:{author} · 播放:{play} · 弹幕:{danmaku} · 时长:{dur}] {desc}".strip()
        out.append({
            "title": title[:200],
            "url": f"https://www.bilibili.com/video/{bvid}",
            "snippet": snip[:400],
            "source": "bilibili",
        })
    return out


def _search_v2ex(q, limit, _get):
    import json as _j
    toks = [t.lower() for t in re.split(r"[\s,，；;、/]+", str(q or "").strip()) if len(t) >= 2]
    pool = []
    seen = set()
    for ep in ("https://www.v2ex.com/api/topics/hot.json", "https://www.v2ex.com/api/topics/latest.json"):
        try:
            txt, _, _ = _get(ep, timeout=10)
            arr = _j.loads(txt)
            if isinstance(arr, list):
                for it in arr:
                    tid = it.get("id") if isinstance(it, dict) else None
                    if tid and tid not in seen:
                        seen.add(tid)
                        pool.append(it)
        except Exception:
            continue
    if not pool:
        raise RuntimeError("v2ex_unavailable")
    scored = []
    for it in pool:
        title = str(it.get("title") or "")
        content = str(it.get("content") or "")
        node = str((it.get("node") or {}).get("title") or (it.get("node") or {}).get("name") or "")
        hay = (title + " " + content + " " + node).lower()
        hits = sum(1 for tk in toks if tk in hay)
        replies = int(it.get("replies") or 0)
        scored.append((hits, replies, it))
    matched = [x for x in scored if x[0] > 0]
    chosen = sorted(matched, key=lambda x: (-x[0], -x[1]))[:limit] if matched else sorted(scored, key=lambda x: -x[1])[:limit]
    note = "" if matched else "（热门讨论）"
    out = []
    for hits, replies, it in chosen:
        tid = it.get("id")
        node = str((it.get("node") or {}).get("title") or "")
        author = str((it.get("member") or {}).get("username") or "")
        body = re.sub(r"\s+", " ", str(it.get("content") or "")).strip()[:200]
        snip = f"[V2EX{note} · {node} · @{author} · {replies}回复] {body}".strip()
        out.append({
            "title": str(it.get("title") or f"V2EX #{tid}")[:200],
            "url": f"https://www.v2ex.com/t/{tid}",
            "snippet": snip[:400],
            "source": "v2ex",
        })
    return out


def _search_eastmoney(q, limit, _get):
    import json as _j
    import urllib.parse as _up
    sug_url = "https://searchapi.eastmoney.com/api/suggest/get?" + _up.urlencode({
        "input": q[:40], "type": 14, "token": "D43BF722C8E33BDC906FB84D85E326E8", "count": min(5, max(1, limit)),
    })
    txt, _, _ = _get(sug_url, timeout=10)
    data = _j.loads(txt)
    rows = ((data.get("QuotationCodeTable") or {}).get("Data") or [])[:limit]
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        qid = str(row.get("QuoteID") or "").strip()
        code = str(row.get("Code") or "").strip()
        name = str(row.get("Name") or code).strip()
        if not qid or not code:
            continue
        mkt_prefix = "sh" if qid.startswith("1.") else ("sz" if qid.startswith("0.") else "hk" if qid.startswith("116.") else "")
        page_url = f"https://quote.eastmoney.com/{mkt_prefix}{code}.html" if mkt_prefix in ("sh", "sz") else f"https://quote.eastmoney.com/unify/r/{qid}"
        snip = f"[东方财富 · 代码:{code} · 市场:{row.get('SecurityTypeName') or ''}]"
        try:
            qu = "https://push2.eastmoney.com/api/qt/stock/get?" + _up.urlencode({
                "secid": qid, "fields": "f57,f58,f43,f169,f170,f116,f162,f167",
            })
            qt, _, _ = _get(qu, timeout=8)
            qd = (_j.loads(qt) or {}).get("data") or {}
            if qd:
                price = round(float(qd.get("f43") or 0) / 100.0, 2) if qd.get("f43") not in (None, "-") else None
                chg_pct = round(float(qd.get("f170") or 0) / 100.0, 2) if qd.get("f170") not in (None, "-") else None
                mv = round(float(qd.get("f116") or 0) / 1e8, 2) if qd.get("f116") not in (None, "-") else None
                pe = round(float(qd.get("f162") or 0) / 100.0, 2) if qd.get("f162") not in (None, "-") else None
                parts = [f"东方财富 · {code}"]
                if price is not None:
                    parts.append(f"现价:{price}")
                if chg_pct is not None:
                    parts.append(f"涨跌:{chg_pct:+.2f}%")
                if mv is not None:
                    parts.append(f"总市值:{mv}亿")
                if pe is not None:
                    parts.append(f"PE:{pe}")
                snip = "[" + " · ".join(parts) + "]"
        except Exception:
            pass
        out.append({"title": f"{name}（{code}）实时行情", "url": page_url, "snippet": snip[:400], "source": "eastmoney"})
    return out


def _try_agent_reach_cli(action, target, timeout=20):
    """Optional zero-coupling bridge when user has `agent-reach` CLI installed locally."""
    import shutil as _sh
    import subprocess as _sp
    exe = _sh.which("agent-reach")
    if not exe:
        return None
    try:
        cmd = [exe, action, str(target)]
        proc = _sp.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        if proc.returncode == 0 and (proc.stdout or "").strip():
            return proc.stdout.strip()
    except Exception:
        pass
    return None


def _try_ytdlp_subtitles(url, timeout=14):
    """Optional subtitle extraction when `yt-dlp` is available locally."""
    import glob as _gb
    import os as _os
    import shutil as _sh
    import subprocess as _sp
    import tempfile as _tf
    exe = _sh.which("yt-dlp")
    if not exe:
        return ""
    try:
        with _tf.TemporaryDirectory() as td:
            out_tpl = _os.path.join(td, "sub.%(ext)s")
            cmd = [exe, "--skip-download", "--write-sub", "--write-auto-sub",
                   "--sub-lang", "zh-Hans,zh-CN,zh,en", "--sub-format", "vtt", "-o", out_tpl, url]
            _sp.run(cmd, capture_output=True, timeout=timeout)
            files = sorted(_gb.glob(_os.path.join(td, "*.vtt")))
            if files:
                raw = open(files[0], encoding="utf-8", errors="replace").read()
                lines = []
                for ln in raw.splitlines():
                    s = ln.strip()
                    if not s or s.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) or "-->" in s or re.match(r"^\d+$", s):
                        continue
                    s = re.sub(r"<[^>]+>", "", s).strip()
                    if s and (not lines or lines[-1] != s):
                        lines.append(s)
                return "\n".join(lines)[:20000]
    except Exception:
        pass
    return ""


def _parse_vtt_or_xml_captions(raw_txt):
    import html as _h
    s = str(raw_txt or "")
    segs = re.findall(r"<text[^>]*>(.*?)</text>", s, re.S)
    if segs:
        out = []
        for sg in segs:
            t = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", "", sg))).strip()
            if t and (not out or out[-1] != t):
                out.append(t)
        return "\n".join(out)[:24000]
    return ""


def _fetch_special_source(u, _get):
    """Smart extractors for V2EX threads, Bilibili videos/comments, and YouTube metadata/captions."""
    import json as _j
    import urllib.parse as _up
    import urllib.request as _ur

    # 1. V2EX topic + replies
    m_v2 = re.search(r"https?://(?:www\.)?v2ex\.com/t/(\d+)", u, re.I)
    if m_v2:
        tid = m_v2.group(1)
        t_raw, _, _ = _get(f"https://www.v2ex.com/api/topics/show.json?id={tid}", timeout=12)
        t_arr = _j.loads(t_raw)
        topic = t_arr[0] if isinstance(t_arr, list) and t_arr else (t_arr if isinstance(t_arr, dict) else {})
        if topic:
            parts = [
                f"标题：{topic.get('title') or ''}",
                f"节点：{(topic.get('node') or {}).get('title') or ''} | 作者：{(topic.get('member') or {}).get('username') or ''} | 回复数：{topic.get('replies') or 0}",
                "\n【主帖正文】\n" + str(topic.get("content") or "").strip(),
            ]
            try:
                r_raw, _, _ = _get(f"https://www.v2ex.com/api/replies/show.json?topic_id={tid}", timeout=12)
                r_arr = _j.loads(r_raw)
                if isinstance(r_arr, list) and r_arr:
                    parts.append("\n【社区高价值回复（前 30 条）】")
                    for idx, rp in enumerate(r_arr[:30], 1):
                        if not isinstance(rp, dict):
                            continue
                        au = (rp.get("member") or {}).get("username") or "anon"
                        parts.append(f"{idx}. @{au}: {re.sub(r'\s+', ' ', str(rp.get('content') or '')).strip()[:500]}")
            except Exception:
                pass
            return {"title": str(topic.get("title") or f"V2EX #{tid}"), "text": "\n".join(parts), "url": u, "links": [], "source": "v2ex_api"}

    # 2. Bilibili video detail + hot comments (+ optional yt-dlp subtitles)
    m_bili = re.search(r"https?://(?:www\.|m\.)?bilibili\.com/video/(BV[0-9A-Za-z]+)", u, re.I)
    if m_bili:
        bvid = m_bili.group(1)
        v_raw, _, _ = _get(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}", timeout=12)
        v_data = (_j.loads(v_raw) or {}).get("data") or {}
        if v_data:
            aid = v_data.get("aid")
            st = v_data.get("stat") or {}
            owner = v_data.get("owner") or {}
            parts = [
                f"标题：{v_data.get('title') or ''}",
                f"UP主：{owner.get('name') or ''} | 播放：{st.get('view', 0)} | 点赞：{st.get('like', 0)} | 投币：{st.get('coin', 0)} | 收藏：{st.get('favorite', 0)} | 评论：{st.get('reply', 0)}",
                "\n【视频简介】\n" + str(v_data.get("desc") or "").strip(),
            ]
            if aid:
                try:
                    c_raw, _, _ = _get(f"https://api.bilibili.com/x/v2/reply/main?type=1&oid={aid}&mode=3&ps=20", timeout=10)
                    replies = ((_j.loads(c_raw) or {}).get("data") or {}).get("replies") or []
                    if replies:
                        parts.append("\n【高赞热评（前 20 条）】")
                        for idx, rp in enumerate(replies[:20], 1):
                            if not isinstance(rp, dict):
                                continue
                            au = (rp.get("member") or {}).get("uname") or "用户"
                            msg = re.sub(r"\s+", " ", str((rp.get("content") or {}).get("message") or "")).strip()[:400]
                            parts.append(f"{idx}. @{au} ({rp.get('like', 0)}赞): {msg}")
                except Exception:
                    pass
            if _get is _http_get_text:
                subs = _try_ytdlp_subtitles(u, timeout=12)
                if subs:
                    parts.append("\n【字幕文本】\n" + subs)
            return {"title": str(v_data.get("title") or bvid), "text": "\n".join(parts), "url": u, "links": [], "source": "bilibili_api"}

    # 3. YouTube video metadata + captions via Innertube (+ optional yt-dlp fallback)
    m_yt = re.search(r"(?:youtube\.com/watch\?.*?v=|youtu\.be/)([A-Za-z0-9_-]{11})", u, re.I)
    if m_yt:
        vid = m_yt.group(1)
        if _get is _http_get_text:
            try:
                payload = _j.dumps({
                    "context": {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38"}},
                    "videoId": vid,
                }).encode("utf-8")
                req = _ur.Request(
                    "https://www.youtube.com/youtubei/v1/player",
                    data=payload,
                    headers={"Content-Type": "application/json", "User-Agent": "com.google.android.youtube/20.10.38"},
                    method="POST",
                )
                with _ur.urlopen(req, timeout=12) as resp:
                    pd = _j.loads(resp.read().decode("utf-8", "replace"))
                vd = pd.get("videoDetails") or {}
                parts = [
                    f"标题：{vd.get('title') or ''}",
                    f"频道：{vd.get('author') or ''} | 观看：{vd.get('viewCount') or ''} | 时长：{vd.get('lengthSeconds') or ''}s",
                ]
                if vd.get("shortDescription"):
                    parts.append("\n【视频简介】\n" + str(vd.get("shortDescription") or "")[:2000])
                tracks = (((pd.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}).get("captionTracks") or [])
                cap_txt = ""
                if tracks:
                    pref = None
                    for want in ("zh-Hans", "zh-CN", "zh", "en"):
                        pref = next((t for t in tracks if str(t.get("languageCode") or "").startswith(want)), None)
                        if pref:
                            break
                    pref = pref or tracks[0]
                    cap_url = str(pref.get("baseUrl") or "")
                    if cap_url:
                        c_raw, _, _ = _http_get_with_headers(cap_url, timeout=10)
                        cap_txt = _parse_vtt_or_xml_captions(c_raw)
                if not cap_txt:
                    cap_txt = _try_ytdlp_subtitles(u, timeout=14)
                if cap_txt:
                    parts.append("\n【字幕逐字稿】\n" + cap_txt)
                if vd.get("title") or cap_txt:
                    return {"title": str(vd.get("title") or vid), "text": "\n".join(parts), "url": u, "links": [], "source": "youtube_innertube"}
            except Exception:
                pass
        else:
            # Allow offline unit tests to pass mocked Innertube/watch HTML through _get
            try:
                raw_html, _, _ = _get(u, timeout=10)
                mc = re.search(r'"captionTracks":(\[.*?\])', raw_html or "")
                if mc:
                    tracks = _j.loads(mc.group(1))
                    if tracks and tracks[0].get("baseUrl"):
                        c_raw, _, _ = _get(tracks[0]["baseUrl"], timeout=10)
                        cap_txt = _parse_vtt_or_xml_captions(c_raw)
                        if cap_txt:
                            mt = re.search(r"<title>(.*?)</title>", raw_html or "", re.S | re.I)
                            ttl = _strip_tags(mt.group(1)) if mt else vid
                            return {"title": ttl, "text": f"标题：{ttl}\n\n【字幕逐字稿】\n{cap_txt}", "url": u, "links": [], "source": "youtube_captions"}
            except Exception:
                pass
    return None


_MULTI_PACKS = {
    "news": ("bing_news", "google_news"),
    "academic": ("crossref", "pubmed", "arxiv"),
    "finance": ("sec", "eastmoney", "bing_news", "google_news", "wiki"),
    "tech": ("github", "hn", "v2ex", "crossref"),
    "cn": ("baidu", "bilibili", "bing_news", "wiki_zh"),
    "social": ("bilibili", "v2ex", "hn"),
}


def t_web_search(query, max_results=8, engine="auto", http_get_fn=None, **kw):
    _get = http_get_fn or _http_get_text
    """多源联网搜索（16 源 + 7 套并发聚合包）：支持 B站/V2EX/东方财富/SEC/学术/新闻与可选 agent-reach CLI 桥接。"""
    import concurrent.futures as _cf
    import urllib.parse
    q = str(query or "").strip()[:300]
    if not q:
        return {"ok": False, "error": "empty_query", "message": "搜索关键词不能为空"}
    n_max = max(1, min(int(max_results or 8), 20))
    errs = []

    def _parse_bing(html_txt):
        out = []
        seen_u = set()
        blocks = re.findall(r'<li[^>]*class="[^"]*b_algo[^"]*"[^>]*>(.*?)</li>', html_txt, re.S | re.I)
        if not blocks:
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
            if not url.startswith("http") or "bing.com/search" in url or "javascript:" in url or url in seen_u:
                continue
            seen_u.add(url)
            title = _strip_tags(am.group(1))
            pm = re.search(r"<p\b[^>]*>(.*?)</p>", blk, re.S | re.I) or re.search(r'class="[^"]*b_caption[^"]*"[^>]*>(.*?)</(?:div|p)>', blk, re.S | re.I)
            snip = _strip_tags(pm.group(1)) if pm else ""
            if title:
                out.append({"title": title, "url": url, "snippet": snip[:400], "source": "bing"})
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
            inner = re.sub(r"^<a\b[^>]*>|</a>$", "", am.group(0), flags=re.I)
            title = _strip_tags(inner)
            sm = re.search(r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>', blk, re.S)
            snip = _strip_tags(sm.group(1)) if sm else ""
            if url.startswith("http") and title and url not in seen_u:
                seen_u.add(url)
                out.append({"title": title, "url": url, "snippet": snip[:400], "source": "duckduckgo"})
        return out

    def _run_source(src_name, query_str, lim):
        if src_name == "bing":
            u = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query_str, "setlang": "zh-hans", "count": 20})
            h, _, _ = _get(u, timeout=18)
            if "b_captcha" in h or "Verify you are human" in h or ("b_content" not in h and "b_results" not in h and not _parse_bing(h)):
                raise RuntimeError("captcha_or_invalid_page")
            return _parse_bing(h)[:lim]
        if src_name in ("duckduckgo", "ddg"):
            u = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query_str})
            h, _, _ = _get(u, timeout=18)
            return _parse_ddg(h)[:lim]
        if src_name == "baidu":
            return _search_baidu(query_str, lim, _get)
        if src_name == "bing_news":
            return _search_bing_news(query_str, lim, _get)
        if src_name == "google_news":
            return _search_google_news(query_str, lim, _get)
        if src_name == "hn":
            return _search_hn(query_str, lim, _get)
        if src_name == "github":
            return _search_github(query_str, lim, _get)
        if src_name == "sec":
            return _search_sec_edgar(query_str, lim, _get)
        if src_name == "crossref":
            return _search_crossref(query_str, lim, _get)
        if src_name == "pubmed":
            return _search_pubmed(query_str, lim, _get)
        if src_name == "arxiv":
            return _search_arxiv(query_str, lim, _get)
        if src_name == "bilibili":
            return _search_bilibili(query_str, lim, _get)
        if src_name == "v2ex":
            return _search_v2ex(query_str, lim, _get)
        if src_name == "eastmoney":
            return _search_eastmoney(query_str, lim, _get)
        if src_name in ("wiki", "wiki_en", "wiki_zh"):
            lang = "en" if src_name == "wiki_en" else ("zh" if src_name == "wiki_zh" else "auto")
            return _search_wiki(query_str, lim, _get, lang=lang)
        raise ValueError(f"unknown_engine:{src_name}")

    def _run_pack(sources_list, query_str, total_max):
        per_src = max(3, min(8, (total_max + 1) // 2 + 2))
        buckets = {}
        p_errs = []
        used = []
        with _cf.ThreadPoolExecutor(max_workers=min(6, len(sources_list))) as ex:
            futs = {ex.submit(_run_source, sn, query_str, per_src): sn for sn in sources_list}
            for fut in _cf.as_completed(futs, timeout=18):
                sn = futs[fut]
                try:
                    rows = fut.result(timeout=1) or []
                    if rows:
                        buckets[sn] = rows
                        used.append(sn)
                except Exception as ex_s:
                    _cd = getattr(ex_s, "code", None)
                    p_errs.append("%s: %s" % (sn, ("HTTP %s" % _cd) if _cd else str(ex_s)[:100]))
        # Round-robin interleave so every responding source appears fairly near the top
        merged = []
        seen_u = set()
        idx_i = 0
        ordered_keys = [sn for sn in sources_list if sn in buckets]
        while len(merged) < total_max and ordered_keys:
            moved = False
            for sn in ordered_keys:
                bkt = buckets[sn]
                if idx_i < len(bkt):
                    it = bkt[idx_i]
                    u_norm = re.sub(r"[#?].*$", "", str(it.get("url") or "")).rstrip("/").lower()
                    if u_norm and u_norm not in seen_u:
                        seen_u.add(u_norm)
                        merged.append(it)
                        moved = True
                        if len(merged) >= total_max:
                            break
            if not moved:
                break
            idx_i += 1
        return merged, used, p_errs

    eng = str(engine or "auto").strip().lower()
    if eng == "ddg":
        eng = "duckduckgo"

    if eng == "multi" or eng in _MULTI_PACKS:
        if eng == "multi":
            pack = ["bing", "bing_news", "google_news", "hn", "crossref", "baidu" if _has_cjk(q) else "wiki_en"]
        elif eng == "news":
            pack = list(_MULTI_PACKS["news"]) + (["baidu"] if _has_cjk(q) else [])
        else:
            pack = list(_MULTI_PACKS[eng])
        results, sources_used, p_errs = _run_pack(pack, q, n_max)
        errs.extend(p_errs)
        if not results:
            return {"ok": False, "error": "search_empty", "engine": eng, "query": q, "count": 0, "sources_used": [],
                    "message": "多源聚合检索暂无可解析结果（%s）" % ("; ".join(errs[:5]) or "空结果"),
                    "hint": "可换更简短的英文/中文核心词重试，或改用 engine=\"auto\" / browser_open 实读。"}
        return {"ok": True, "engine": eng, "query": q, "count": len(results), "sources_used": sources_used, "results": results,
                "hint": f"已并发聚合 {len(sources_used)} 个独立来源（{', '.join(sources_used)}）。挑高价值一手链接用 web_fetch 或 web_fetch_batch 精读全文。"}

    if eng == "agent_reach":
        cli_out = _try_agent_reach_cli("search", q, timeout=25)
        if cli_out:
            return {"ok": True, "engine": "agent_reach", "query": q, "count": 1, "sources_used": ["agent_reach"],
                    "results": [{"title": f"Agent-Reach: {q}", "url": "", "snippet": cli_out[:1200], "source": "agent_reach"}],
                    "raw_text": cli_out[:8000]}
        return {"ok": False, "error": "agent_reach_not_installed", "engine": eng, "query": q, "count": 0, "sources_used": [],
                "message": "本机未检测到 agent-reach CLI，可改用 engine=\"social\" / \"cn\" / \"multi\" 或按需安装 agent-reach。"}

    single_engines = {"baidu", "bing_news", "google_news", "hn", "github", "sec", "crossref", "pubmed", "arxiv", "wiki", "wiki_en", "wiki_zh", "bilibili", "v2ex", "eastmoney"}
    if eng in single_engines:
        try:
            results = _run_source(eng, q, n_max)
        except Exception as ex:
            _cd = getattr(ex, "code", None)
            errs.append("%s: %s" % (eng, ("HTTP %s" % _cd) if _cd else str(ex)[:140]))
            results = []
        if not results:
            return {"ok": False, "error": "search_empty", "engine": eng, "query": q, "count": 0, "sources_used": [],
                    "message": "指定源 %s 暂无结果（%s）" % (eng, "; ".join(errs[:3]) or "空结果"),
                    "hint": "可改用 engine=\"multi\" 并发多源检索或缩短关键词。"}
        return {"ok": True, "engine": eng, "query": q, "count": len(results), "sources_used": [eng], "results": results,
                "hint": f"来自 {eng} 的直连结果。请挑最权威条目用 web_fetch 读取全文核实。"}

    # Backward-compatible auto / bing / duckduckgo waterfall + extra open-source fallback
    order = ["duckduckgo", "bing"] if eng == "duckduckgo" else ["bing", "duckduckgo"]
    fallback_extra = ["bing_news", "google_news", "baidu", "wiki"] if eng == "auto" else []

    def _run_once(query_str):
        r_all, u_eng, r_errs = [], "", []
        for e in order + fallback_extra:
            try:
                rr = _run_source(e, query_str, 20)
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
        return {"ok": False, "error": "search_empty", "query": q, "count": 0, "sources_used": [],
                "message": "原关键词和放宽后的关键词都没返回可解析结果（%s）" % ("; ".join(errs[:4]) or "空结果"),
                "hint": "这说明搜索页可能是验证页/JS 渲染页或网络拒绝直连。可：①换 engine=\"multi\" 或 \"academic\"/\"finance\"/\"tech\"；②换更简短关键词（3~6 个词）；③用 browser_open 打开网页实读。"}
    used_eng_final = used_engine or "bing"
    out = {"ok": True, "engine": used_eng_final, "query": used_q, "count": len(results), "sources_used": [used_eng_final], "results": results,
           "hint": "这些是搜索结果摘要。挑最相关的链接用 web_fetch(url=...) 读全文；深度调研建议多用 engine=\"multi\" / \"academic\" / \"finance\" / \"tech\" 交叉取证。"}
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
        sp = _fetch_special_source(u, _get)
        if sp and sp.get("text"):
            txt_s = str(sp["text"])
            tot_s = len(txt_s)
            chk_s = txt_s[off:off + mc]
            return {"ok": True, "url": sp.get("url") or u, "title": sp.get("title") or u,
                    "total_chars": tot_s, "offset": off, "returned_chars": len(chk_s),
                    "has_more": (off + len(chk_s)) < tot_s, "text": chk_s,
                    "links": sp.get("links") or [], "source": sp.get("source") or "special"}
    except Exception:
        pass
    try:
        html_txt, final_url, ctype = _get(u, timeout=22)
    except _HttpStatusError as he:
        code = int(getattr(he, "code", 0) or 0)
        sc_u = str(getattr(he, "url", "") or u)
        if code in (401, 403):
            cli_read = _try_agent_reach_cli("read", u, timeout=25)
            if cli_read:
                tot_c = len(cli_read)
                chk_c = cli_read[off:off + mc]
                return {"ok": True, "url": u, "title": u, "total_chars": tot_c, "offset": off,
                        "returned_chars": len(chk_c), "has_more": (off + len(chk_c)) < tot_c,
                        "text": chk_c, "links": [], "source": "agent_reach"}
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
    elif "rss" in ct_low or "xml" in ct_low or st.startswith("<?xml"):
        rss_rows = _search_rss_items(txt_all, 30, "rss")
        if rss_rows:
            txt_all = "\n\n".join(f"标题：{r['title']}\n链接：{r['url']}\n时间：{r.get('published_at','')}\n摘要：{r['snippet']}" for r in rss_rows)
            links = [{"text": r["title"][:80], "url": r["url"]} for r in rss_rows[:40]]
            title = f"RSS/XML 订阅（{len(rss_rows)} 条）"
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


