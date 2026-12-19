import hashlib
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BOARDS = [
    ("1. 全网热榜 Top 5", "https://rebang.today/?tab=top"),
    ("2. 虎扑步行街 Top 5", "https://rebang.today/?tab=hupu"),
    ("3. 知乎热榜 Top 5", "https://rebang.today/?tab=zhihu"),
    ("4. B站热榜 Top 5", "https://rebang.today/home?tab=bilibili"),
    ("5. 百度贴吧 · 一人之下吧 Top 5", "tieba:一人之下"),
    ("6. NGA 热榜 Top 10", "nga:custom"),
]

NGA_QUOTAS = [
    ("国际新闻", 843, 4),
    ("历史研究", 847, 2),
    ("晴风村", -7955747, 1),
]

PLATFORM_NAMES = {
    "zhihu": "知乎",
    "weibo": "微博",
    "ithome": "IT之家",
    "hupu": "虎扑",
    "bilibili": "B站",
    "thepaper": "澎湃新闻",
    "36kr": "36氪",
    "tencent-news": "腾讯新闻",
    "huxiu": "虎嗅",
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "douban": "豆瓣",
    "tieba": "贴吧",
    "netease-news": "网易新闻",
    "ifeng-news": "凤凰新闻",
    "smzdm": "什么值得买",
    "github": "GitHub",
    "wallstreetcn": "华尔街见闻",
    "xueqiu": "雪球",
    "wechat": "公众号",
    "sspai": "少数派",
    "qbitai": "量子位",
    "zaobao": "联合早报",
}

SKIP_DOMAINS = (
    "rebang.today",
    "beian.miit.gov.cn",
    "beian.mps.gov.cn",
    "space.bilibili.com",
)


def fetch_html(url: str, retries: int = 4) -> str:
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Connection": "close",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
    raise last_err


def parse_rsc_items(raw_html: str) -> list[dict]:
    chunks = []
    for match in re.finditer(
        r'self\.__next_f\.push\(\[\s*1\s*,\s*("(?:[^"\\]|\\.)*")\s*\]\)',
        raw_html,
        re.S,
    ):
        try:
            chunks.append(json.loads(match.group(1)))
        except Exception:
            continue

    joined = "".join(chunks)
    decoder = json.JSONDecoder()
    for match in re.finditer(r'"items"\s*:\s*\[', joined):
        start = match.end() - 1
        try:
            arr, _ = decoder.raw_decode(joined, start)
            if (
                isinstance(arr, list)
                and arr
                and isinstance(arr[0], dict)
                and "title" in arr[0]
                and "href" in arr[0]
            ):
                return arr
        except Exception:
            continue
    return []


def parse_html_fallback(raw_html: str) -> list[dict]:
    items = []
    seen = set()
    for match in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', raw_html, re.S):
        href = html.unescape(match.group(1)).strip()
        if not href.startswith("http"):
            continue
        if any(domain in href for domain in SKIP_DOMAINS):
            continue
        text = re.sub(r"<[^>]+>", "", match.group(2))
        text = html.unescape(re.sub(r"\s+", " ", text)).strip()
        if not text or text.isdigit() or href in seen:
            continue
        seen.add(href)
        items.append({"title": text, "href": href, "extraInfo": {}})
        if len(items) >= 5:
            break
    return items


def fetch_tieba_top5(forum_name: str, retries: int = 4) -> list[dict]:
    host = "tieba." + "baidu.com"
    kw = urllib.parse.quote(forum_name)
    url = (
        f"https://{host}/mg/f/getFrsData"
        f"?kw={kw}&rn=50&pn=1&is_good=0&cid=0&sort_type=0&only_thread_list=1"
    )
    last_err = None
    data = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
                    "Version/17.0 Mobile/15E148 Safari/604.1"
                ),
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Referer": f"https://{host}/f?kw={kw}",
                "Connection": "close",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            if payload.get("errno") == 0:
                data = (payload.get("data") or {}).get("thread_list") or []
                break
            last_err = RuntimeError(
                f"Tieba API errno={payload.get('errno')} errmsg={payload.get('errmsg')}"
            )
        except Exception as exc:
            last_err = exc
        if attempt < retries - 1:
            time.sleep(2 * (attempt + 1))

    if data is None:
        # 兜底：当移动端 H5 接口在海外机房受限时，自动切换到贴吧客户端 API
        params = {
            "_client_type": "2",
            "_client_version": "12.52.1.0",
            "kw": forum_name,
            "pn": "1",
            "rn": "50",
            "sort_type": "0",
        }
        sign_str = "".join(f"{k}={params[k]}" for k in sorted(params)) + "tiebaclient!!!"
        params["sign"] = hashlib.md5(sign_str.encode("utf-8")).hexdigest().upper()
        api_req = urllib.request.Request(
            f"https://c.{host}/c/f/frs/page",
            data=urllib.parse.urlencode(params).encode("utf-8"),
            headers={
                "User-Agent": "bdtb for Android 12.52.1.0",
                "Content-Type": "application/x-www-form-urlencoded",
                "Connection": "close",
            },
        )
        try:
            with urllib.request.urlopen(api_req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            if str(payload.get("error_code")) == "0":
                data = payload.get("thread_list") or []
        except Exception:
            pass

    if data is None:
        raise last_err or RuntimeError("Failed to fetch Tieba data")

    now = int(time.time())
    non_top = [
        t for t in data
        if str(t.get("is_top") or "0") != "1"
        and str(t.get("is_notice") or "0") != "1"
        and str(t.get("is_tiebaplus_ad") or "0") != "1"
        and (t.get("tid") or t.get("id"))
    ]

    def get_agree_num(t: dict) -> int:
        agree_obj = t.get("agree")
        if isinstance(agree_obj, dict) and agree_obj.get("agree_num") is not None:
            return int(agree_obj.get("agree_num") or 0)
        return int(t.get("agree_num") or 0)

    def sort_key(t: dict) -> tuple[int, int]:
        reply_num = int(t.get("reply_num") or 0)
        return (reply_num, get_agree_num(t))

    # 优先取近 3 天内发布的非置顶热帖，不足 5 条依次放宽到 7 天、全部非置顶帖
    candidates = []
    for max_days in (3, 7, None):
        if max_days is None:
            pool = non_top
        else:
            cutoff = now - max_days * 86400
            pool = [t for t in non_top if int(t.get("create_time") or 0) >= cutoff]
        if len(pool) >= 5 or max_days is None:
            candidates = sorted(pool, key=sort_key, reverse=True)[:5]
            break

    items = []
    for t in candidates:
        tid = str(t.get("tid") or t.get("id"))
        title = (t.get("title") or "").strip()
        reply_num = int(t.get("reply_num") or 0)
        agree_num = get_agree_num(t)

        display_items = [{"text": f"{reply_num}回复"}]
        if agree_num > 0:
            display_items.append({"text": f"{agree_num}赞"})

        abstract_parts = []
        for part in t.get("abstract") or []:
            if isinstance(part, dict):
                txt = (part.get("text") or "").strip()
                if txt:
                    abstract_parts.append(txt)
        desc = " ".join(abstract_parts).strip()

        items.append({
            "title": title,
            "href": f"https://{host}/p/{tid}",
            "desc": desc,
            "extraInfo": {
                "display_text_items": display_items,
            },
        })
    return items


def fetch_nga_forum_threads(
    forum_name: str, fid: int, uid: str, cid: str, retries: int = 3
) -> list[dict]:
    host = "bbs." + "nga.cn"
    url = f"https://{host}/thread.php?fid={fid}&page=1&__output=11"
    cookie = f"ngaPassportUid={uid}; ngaPassportCid={cid}"
    last_err = None
    payload = None

    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Referer": f"https://{host}/thread.php?fid={fid}",
                "Cookie": cookie,
                "Connection": "close",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw_bytes = resp.read()
            try:
                text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text = raw_bytes.decode("gbk", errors="replace")
            # Strip illegal ASCII control chars that occasionally appear in NGA JSON
            text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
            payload = json.loads(text, strict=False)
            break
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(2 * (attempt + 1))

    if payload is None:
        raise last_err or RuntimeError(f"Failed to fetch NGA fid={fid}")

    if isinstance(payload, dict) and payload.get("error"):
        err_val = payload.get("error")
        if isinstance(err_val, dict):
            err_msg = " ".join(str(v) for v in err_val.values())
        elif isinstance(err_val, list):
            err_msg = " ".join(str(v) for v in err_val)
        else:
            err_msg = str(err_val)
        raise RuntimeError(f"NGA({forum_name}) 返回错误: {err_msg[:120]}")

    data = payload.get("data") or {}
    forum_meta = data.get("__F") or {}
    topped_ids = set(re.findall(r"\d+", str(forum_meta.get("topped_topic") or "")))

    raw_threads = data.get("__T")
    if isinstance(raw_threads, dict):
        threads = list(raw_threads.values())
    elif isinstance(raw_threads, list):
        threads = raw_threads
    else:
        threads = []

    now = int(time.time())
    cleaned = []
    for t in threads:
        if not isinstance(t, dict):
            continue
        tid = int(t.get("tid") or 0)
        if tid <= 0 or str(tid) in topped_ids:
            continue
        if t.get("topped") or t.get("is_top") or int(t.get("quote_from") or 0) > 0:
            continue
        subject = html.unescape(re.sub(r"\s+", " ", str(t.get("subject") or "")).strip())
        if not subject:
            continue
        if any(bad in subject for bad in ("总版规", "版规", "版务公告")):
            continue
        replies = int(t.get("replies") or 0)
        postdate = int(t.get("postdate") or 0)
        lastpost = int(t.get("lastpost") or 0)
        cleaned.append({
            "tid": tid,
            "forum_name": forum_name,
            "title": subject,
            "href": f"https://{host}/read.php?tid={tid}",
            "replies": replies,
            "postdate": postdate,
            "lastpost": lastpost,
        })

    # 优先筛选近 3 天发帖，不足时依次放宽至 7 天、30 天、全部非置顶帖
    for max_days in (3, 7, 30, None):
        if max_days is None:
            pool = cleaned
        else:
            cutoff = now - max_days * 86400
            pool = [x for x in cleaned if x["postdate"] >= cutoff]
        if len(pool) >= 8 or max_days is None:
            pool.sort(key=lambda x: (x["replies"], x["lastpost"]), reverse=True)
            return pool

    cleaned.sort(key=lambda x: (x["replies"], x["lastpost"]), reverse=True)
    return cleaned


def fetch_nga_top10() -> list[dict]:
    uid = os.environ.get("NGA_UID", "").strip()
    cid = os.environ.get("NGA_CID", "").strip()
    missing = [k for k, v in (("NGA_UID", uid), ("NGA_CID", cid)) if not v]
    if missing:
        raise RuntimeError(f"未配置环境变量：{', '.join(missing)}")

    selected: list[dict] = []
    seen_tids: set[int] = set()
    overflow_pool: list[dict] = []

    for idx, (forum_name, fid, min_count) in enumerate(NGA_QUOTAS):
        if idx > 0:
            time.sleep(1.2)
        threads = fetch_nga_forum_threads(forum_name, fid, uid, cid)
        picked = 0
        for t in threads:
            if t["tid"] in seen_tids:
                continue
            if picked < min_count:
                selected.append(t)
                seen_tids.add(t["tid"])
                picked += 1
            else:
                overflow_pool.append(t)

    overflow_pool = [t for t in overflow_pool if t["tid"] not in seen_tids]
    overflow_pool.sort(key=lambda x: (x["replies"], x["lastpost"]), reverse=True)
    for t in overflow_pool:
        if len(selected) >= 10:
            break
        if t["tid"] not in seen_tids:
            selected.append(t)
            seen_tids.add(t["tid"])

    items = []
    for t in selected[:10]:
        items.append({
            "title": t["title"],
            "href": t["href"],
            "desc": "",
            "extraInfo": {
                "display_text_items": [
                    {"text": t["forum_name"]},
                    {"text": f"{t['replies']}回复"},
                ],
            },
        })
    return items


def fetch_top5(url: str) -> list[dict]:
    if url.startswith("tieba:"):
        return fetch_tieba_top5(url.split(":", 1)[1])
    if url.startswith("nga:"):
        return fetch_nga_top10()
    raw_html = fetch_html(url)
    items = parse_rsc_items(raw_html)
    if not items:
        items = parse_html_fallback(raw_html)
    return items[:5]


def format_meta(item: dict) -> str:
    extra = item.get("extraInfo") or {}
    parts = []
    tab_key = extra.get("tab_key")
    if tab_key:
        parts.append(PLATFORM_NAMES.get(tab_key, tab_key))
    author = (extra.get("author") or {}).get("name")
    if author:
        parts.append(f"UP主: {author}")
    for tag in extra.get("display_text_items") or []:
        t = (tag.get("text") or "").strip()
        if t:
            parts.append(t)
    return " · ".join(parts)


def main() -> None:
    cst = timezone(timedelta(hours=8))
    now_str = datetime.now(cst).strftime("%Y-%m-%d %H:%M:%S CST")

    lines = [
        "# 每日多平台热榜 Top 5",
        f"更新时间：{now_str}",
        "",
    ]

    html_sections = []
    for idx_board, (board_title, board_url) in enumerate(BOARDS):
        if idx_board > 0:
            time.sleep(1.5)
        lines.append(f"## {board_title}")
        sec_items = []
        try:
            items = fetch_top5(board_url)
            if not items:
                lines.append("（未抓取到数据）")
            for idx, item in enumerate(items, 1):
                title = re.sub(r"\s+", " ", (item.get("title") or "")).strip()
                href = (item.get("href") or "").strip()
                meta = format_meta(item)
                desc = re.sub(r"\s+", " ", (item.get("desc") or "")).strip()
                if len(desc) > 100:
                    desc = desc[:100] + "..."

                meta_suffix = f" （{meta}）" if meta else ""
                lines.append(f"{idx}. 标题：{title}{meta_suffix}")
                lines.append(f"   直链：{href}")
                if desc and desc != "-":
                    lines.append(f"   摘要：{desc}")

                sec_items.append(
                    f"<li>"
                    f"<strong>{idx}. <a href=\"{html.escape(href)}\" target=\"_blank\" rel=\"noopener\">{html.escape(title)}</a></strong>"
                    f"{f' <span>({html.escape(meta)})</span>' if meta else ''}<br>"
                    f"直链：<code>{html.escape(href)}</code>"
                    f"{f'<br><small>{html.escape(desc)}</small>' if desc and desc != '-' else ''}"
                    f"</li>"
                )
        except Exception as exc:
            err = f"抓取失败：{exc}"
            lines.append(err)
            sec_items.append(f"<li>{html.escape(err)}</li>")
        lines.append("")
        html_sections.append(
            f"<section><h2>{html.escape(board_title)}</h2><ol>{''.join(sec_items)}</ol></section>"
        )

    plain_text = "\n".join(lines)
    os.makedirs("docs", exist_ok=True)

    with open("docs/.nojekyll", "w", encoding="utf-8") as f:
        f.write("")

    with open("docs/robots.txt", "w", encoding="utf-8") as f:
        f.write("User-agent: *\nDisallow: /\n")

    with open("docs/daily.txt", "w", encoding="utf-8") as f:
        f.write(plain_text)

    html_page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  <title>每日多平台热榜 Top 5</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 900px; margin: 24px auto; padding: 0 16px; line-height: 1.6; color: #222; }}
    h1 {{ font-size: 1.5rem; margin-bottom: 4px; }}
    h2 {{ font-size: 1.15rem; margin-top: 24px; border-bottom: 1px solid #eee; padding-bottom: 6px; }}
    ol {{ padding-left: 20px; }}
    li {{ margin-bottom: 12px; }}
    code {{ font-size: 0.85em; word-break: break-all; color: #0366d6; }}
    small {{ color: #555; }}
  </style>
</head>
<body>
  <h1>每日多平台热榜 Top 5</h1>
  <p>更新时间：{html.escape(now_str)}</p>
  {''.join(html_sections)}
</body>
</html>
"""
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(html_page)

    print("Successfully generated docs/index.html and docs/daily.txt")


if __name__ == "__main__":
    main()
