import hashlib
import html
import json
import os
import re
import time
import urllib.parse
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BOARDS = [
    ("1. 全网热榜 Top 5", "https://rebang.today/?tab=top"),
    ("2. 虎扑步行街 Top 5", "https://rebang.today/?tab=hupu"),
    ("3. 知乎热榜 Top 5", "https://rebang.today/?tab=zhihu"),
    ("4. B站热榜 Top 5", "https://rebang.today/home?tab=bilibili"),
    ("5. 百度贴吧 · 一人之下吧 Top 5", "tieba:一人之下"),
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
        raise last_err or RuntimeError("Failed to fetch Tieba data")

    now = int(time.time())
    non_top = [
        t for t in data
        if not t.get("is_top") and not t.get("is_notice") and t.get("tid")
    ]

    def sort_key(t: dict) -> tuple[int, int]:
        reply_num = int(t.get("reply_num") or 0)
        agree_obj = t.get("agree") if isinstance(t.get("agree"), dict) else {}
        agree_num = int(agree_obj.get("agree_num") or 0)
        return (reply_num, agree_num)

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
        tid = str(t.get("tid"))
        title = (t.get("title") or "").strip()
        reply_num = int(t.get("reply_num") or 0)
        agree_obj = t.get("agree") if isinstance(t.get("agree"), dict) else {}
        agree_num = int(agree_obj.get("agree_num") or 0)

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


def fetch_top5(url: str) -> list[dict]:
    if url.startswith("tieba:"):
        return fetch_tieba_top5(url.split(":", 1)[1])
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

    with open("docs/daily.txt", "w", encoding="utf-8") as f:
        f.write(plain_text)

    html_page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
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
