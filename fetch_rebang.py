import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BOARDS = [
    ("1. 全网热榜 Top 5", "board:top"),
    ("2. 虎扑步行街 Top 5", "board:hupu"),
    ("3. 知乎热榜 Top 5", "board:zhihu"),
    ("4. B站热榜 Top 5", "board:bilibili"),
    ("5. 百度贴吧 · 一人之下吧 Top 5", "tieba:一人之下"),
    ("6. NGA 热榜 Top 10", "nga:custom"),
]

DEFAULT_PC_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.0 Mobile/15E148 Safari/604.1"
)

_ZHIHU_HOT_CACHE: list[dict] | None = None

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


def http_get_text(url: str, headers: dict | None = None, retries: int = 3) -> str:
    req_headers = {
        "User-Agent": DEFAULT_PC_UA,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Connection": "close",
    }
    if headers:
        req_headers.update(headers)
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
    raise last_err or RuntimeError(f"Failed to GET {url}")


def format_cn_count(num: int) -> str:
    val = int(num or 0)
    if val < 10000:
        return str(val)
    return f"{val / 10000:.1f}".rstrip("0").rstrip(".") + "万"


def fetch_bilibili_top5() -> list[dict]:
    urls = [
        "https://api.bilibili.com/x/web-interface/popular?ps=10&pn=1",
        "https://api.bilibili.com/x/web-interface/ranking/v2?rid=0&type=all",
    ]
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.bilibili.com/",
    }
    last_err = None
    raw_list: list[dict] = []
    for url in urls:
        try:
            payload = json.loads(http_get_text(url, headers=headers))
            if payload.get("code") == 0:
                candidate = (payload.get("data") or {}).get("list") or []
                if candidate:
                    raw_list = candidate
                    break
            last_err = RuntimeError(
                f"Bilibili API code={payload.get('code')} msg={payload.get('message')}"
            )
        except Exception as exc:
            last_err = exc

    if not raw_list:
        raise last_err or RuntimeError("Failed to fetch Bilibili hot list")

    items = []
    for v in raw_list[:5]:
        if not isinstance(v, dict):
            continue
        title = (v.get("title") or "").strip()
        bvid = (v.get("bvid") or "").strip()
        href = (
            f"https://www.bilibili.com/video/{bvid}/"
            if bvid
            else (v.get("short_link_v2") or "").strip()
        )
        desc = (v.get("desc") or "").strip()
        owner_name = ((v.get("owner") or {}).get("name") or "").strip()
        stat = v.get("stat") or {}
        view = int(stat.get("view") or 0)
        danmaku = int(stat.get("danmaku") or 0)

        display_items = []
        if view > 0:
            display_items.append({"text": f"{format_cn_count(view)}播放"})
        if danmaku > 0:
            display_items.append({"text": f"{format_cn_count(danmaku)}弹幕"})

        extra: dict = {"display_text_items": display_items}
        if owner_name:
            extra["author"] = {"name": owner_name}

        items.append(
            {
                "title": title,
                "href": href,
                "desc": desc,
                "extraInfo": extra,
            }
        )
    return items


def fetch_zhihu_top5(limit: int = 5) -> list[dict]:
    global _ZHIHU_HOT_CACHE
    if _ZHIHU_HOT_CACHE is None:
        raw = http_get_text(
            "https://api.zhihu.com/topstory/hot-lists/total?limit=15",
            headers={
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.zhihu.com/hot",
            },
        )
        payload = json.loads(raw)
        data = payload.get("data") or []
        parsed: list[dict] = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            target = entry.get("target") or {}
            title = (target.get("title") or "").strip()
            if not title:
                continue
            tid = str(target.get("id") or "").strip()
            ttype = (target.get("type") or "").strip()
            if ttype == "article" and tid:
                href = f"https://zhuanlan.zhihu.com/p/{tid}"
            elif tid:
                href = f"https://www.zhihu.com/question/{tid}"
            else:
                href = (target.get("url") or "").strip()
                href = href.replace(
                    "https://api.zhihu.com/questions/",
                    "https://www.zhihu.com/question/",
                )
            desc = (target.get("excerpt") or "").strip()
            detail_text = re.sub(r"\s+", "", (entry.get("detail_text") or "").strip())
            display_items = [{"text": detail_text}] if detail_text else []
            parsed.append(
                {
                    "title": title,
                    "href": href,
                    "desc": desc,
                    "extraInfo": {
                        "display_text_items": display_items,
                    },
                }
            )
        if not parsed:
            raise RuntimeError("Zhihu hot list returned empty data")
        _ZHIHU_HOT_CACHE = parsed

    return _ZHIHU_HOT_CACHE[:limit]


def fetch_hupu_top5() -> list[dict]:
    last_err = None
    items: list[dict] = []

    # 主源：虎扑步行街热榜页面内嵌 window.$$data
    try:
        raw_html = http_get_text(
            "https://bbs.hupu.com/all-gambia",
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Referer": "https://bbs.hupu.com/",
            },
        )
        m = re.search(
            r"window\.\$\$data\s*=\s*(\{.*?\})\s*;?\s*</script>", raw_html, re.S
        )
        if m:
            jd = json.loads(m.group(1))
            threads = (jd.get("pageData") or {}).get("threads") or []
            for t in threads[:5]:
                if not isinstance(t, dict):
                    continue
                tid = str(t.get("tid") or "").strip()
                title = (t.get("title") or "").strip()
                if not tid or not title:
                    continue
                lights = int(t.get("lights") or 0)
                replies = int(t.get("replies") or 0)
                topic_name = ((t.get("topic") or {}).get("name") or "").strip()
                display_items = []
                if lights > 0:
                    display_items.append({"text": f"{lights}亮"})
                if replies > 0:
                    display_items.append({"text": f"{replies}回复"})
                if topic_name:
                    display_items.append({"text": topic_name})
                desc_clean = re.sub(r"\[(?:图片|视频|表情)\]", "", t.get("desc") or "")
                desc_clean = re.sub(r"\s+", " ", desc_clean).strip()
                items.append(
                    {
                        "title": title,
                        "href": f"https://bbs.hupu.com/{tid}.html",
                        "desc": desc_clean,
                        "extraInfo": {
                            "display_text_items": display_items,
                        },
                    }
                )
    except Exception as exc:
        last_err = exc

    if items:
        return items

    # 兜底源：虎扑移动端 API
    try:
        raw_json = http_get_text(
            "https://m.hupu.com/api/v2/bbs/topicThreads?topicId=34&page=1",
            headers={
                "User-Agent": DEFAULT_MOBILE_UA,
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://m.hupu.com/",
            },
        )
        payload = json.loads(raw_json)
        threads = (payload.get("data") or {}).get("topicThreads") or []
        for t in threads[:5]:
            if not isinstance(t, dict):
                continue
            tid = str(t.get("tid") or "").strip()
            title = (t.get("title") or "").strip()
            if not tid or not title:
                continue
            lights = int(t.get("recommendNum") or 0)
            replies = int(t.get("replies") or 0)
            display_items = []
            if lights > 0:
                display_items.append({"text": f"{lights}亮"})
            if replies > 0:
                display_items.append({"text": f"{replies}回复"})
            items.append(
                {
                    "title": title,
                    "href": f"https://bbs.hupu.com/{tid}.html",
                    "desc": "",
                    "extraInfo": {
                        "display_text_items": display_items,
                    },
                }
            )
    except Exception as exc:
        last_err = exc

    if items:
        return items
    raise last_err or RuntimeError("Failed to fetch Hupu hot list")


def fetch_weibo_hot(limit: int = 5) -> list[dict]:
    raw = http_get_text(
        "https://weibo.com/ajax/side/hotSearch",
        headers={
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://weibo.com/",
        },
    )
    payload = json.loads(raw)
    realtime = (payload.get("data") or {}).get("realtime") or []
    items = []
    for entry in realtime:
        if not isinstance(entry, dict):
            continue
        if entry.get("is_ad") or entry.get("ad_channel") or entry.get("is_gov"):
            continue
        word = (entry.get("word") or "").strip()
        if not word:
            continue
        num = int(entry.get("num") or 0)
        display_items = [{"text": f"{format_cn_count(num)}热度"}] if num > 0 else []
        items.append(
            {
                "title": word,
                "href": f"https://s.weibo.com/weibo?q={urllib.parse.quote(f'#{word}#')}",
                "desc": "",
                "extraInfo": {
                    "tab_key": "weibo",
                    "display_text_items": display_items,
                },
            }
        )
        if len(items) >= limit:
            break
    return items


def fetch_thepaper_hot(limit: int = 5) -> list[dict]:
    raw = http_get_text(
        "https://cache.thepaper.cn/contentapi/wwwIndex/rightSidebar",
        headers={
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.thepaper.cn/",
        },
    )
    payload = json.loads(raw)
    hot_news = (payload.get("data") or {}).get("hotNews") or []
    items = []
    for entry in hot_news:
        if not isinstance(entry, dict):
            continue
        cont_id = str(entry.get("contId") or "").strip()
        title = (entry.get("name") or "").strip()
        if not cont_id or not title:
            continue
        items.append(
            {
                "title": title,
                "href": f"https://www.thepaper.cn/newsDetail_forward_{cont_id}",
                "desc": "",
                "extraInfo": {
                    "tab_key": "thepaper",
                    "display_text_items": [],
                },
            }
        )
        if len(items) >= limit:
            break
    return items


_CN_DIGIT_MAP = str.maketrans("〇零一二三四五六七八九", "00123456789")


def normalize_cn_digits(text: str) -> str:
    return re.sub(
        r"[〇零一二三四五六七八九]{2,}",
        lambda m: m.group(0).translate(_CN_DIGIT_MAP),
        text,
    )


def extract_topic_tokens(title: str) -> set[str]:
    norm = normalize_cn_digits(title.lower())
    tokens: set[str] = set(re.findall(r"[a-z0-9]{2,}", norm))
    for seg in re.findall(r"[\u4e00-\u9fff]+", norm):
        if len(seg) >= 2:
            for i in range(len(seg) - 1):
                tokens.add(seg[i : i + 2])
    return tokens


def is_similar_topic(title_a: str, title_b: str) -> bool:
    norm_a = re.sub(r"[\W_]+", "", normalize_cn_digits(title_a.lower()))
    norm_b = re.sub(r"[\W_]+", "", normalize_cn_digits(title_b.lower()))
    if not norm_a or not norm_b:
        return False
    shorter, longer = (
        (norm_a, norm_b) if len(norm_a) <= len(norm_b) else (norm_b, norm_a)
    )
    if len(shorter) >= 4 and shorter in longer:
        return True
    tokens_a = extract_topic_tokens(title_a)
    tokens_b = extract_topic_tokens(title_b)
    if not tokens_a or not tokens_b:
        return False
    common = tokens_a & tokens_b
    return len(common) >= 2 and len(common) / min(len(tokens_a), len(tokens_b)) >= 0.45


def fetch_top_board_top5() -> list[dict]:
    zhihu_items: list[dict] = []
    weibo_items: list[dict] = []
    paper_items: list[dict] = []
    errors: list[str] = []

    try:
        for it in fetch_zhihu_top5(10):
            extra = dict(it.get("extraInfo") or {})
            extra["tab_key"] = "zhihu"
            zhihu_items.append({**it, "extraInfo": extra})
    except Exception as exc:
        errors.append(f"知乎: {exc}")

    try:
        weibo_items = fetch_weibo_hot(10)
    except Exception as exc:
        errors.append(f"微博: {exc}")

    try:
        paper_items = fetch_thepaper_hot(10)
    except Exception as exc:
        errors.append(f"澎湃: {exc}")

    sources = {
        "zhihu": zhihu_items,
        "weibo": weibo_items,
        "thepaper": paper_items,
    }
    cursors = {"zhihu": 0, "weibo": 0, "thepaper": 0}
    target_slots = ["zhihu", "weibo", "zhihu", "weibo", "thepaper"]

    selected: list[dict] = []
    seen_hrefs: set[str] = set()

    def pick_next(src_name: str) -> bool:
        pool = sources[src_name]
        while cursors[src_name] < len(pool):
            it = pool[cursors[src_name]]
            cursors[src_name] += 1
            href = (it.get("href") or "").strip()
            title = (it.get("title") or "").strip()
            if not title or (href and href in seen_hrefs):
                continue
            if any(
                is_similar_topic(title, (existing.get("title") or "").strip())
                for existing in selected
            ):
                continue
            if href:
                seen_hrefs.add(href)
            selected.append(it)
            return True
        return False

    for src_name in target_slots:
        pick_next(src_name)

    if len(selected) < 5:
        for src_name in ("zhihu", "weibo", "thepaper"):
            while len(selected) < 5 and pick_next(src_name):
                pass

    if not selected:
        raise RuntimeError(
            "全网热榜所有子源均抓取失败：" + "；".join(errors or ["返回为空"])
        )
    return selected[:5]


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
        sign_str = (
            "".join(f"{k}={params[k]}" for k in sorted(params)) + "tiebaclient!!!"
        )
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
        t
        for t in data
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

        items.append(
            {
                "title": title,
                "href": f"https://{host}/p/{tid}",
                "desc": desc,
                "extraInfo": {
                    "display_text_items": display_items,
                },
            }
        )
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
        subject = html.unescape(
            re.sub(r"\s+", " ", str(t.get("subject") or "")).strip()
        )
        if not subject:
            continue
        if any(bad in subject for bad in ("总版规", "版规", "版务公告")):
            continue
        replies = int(t.get("replies") or 0)
        postdate = int(t.get("postdate") or 0)
        lastpost = int(t.get("lastpost") or 0)
        cleaned.append(
            {
                "tid": tid,
                "forum_name": forum_name,
                "title": subject,
                "href": f"https://{host}/read.php?tid={tid}",
                "replies": replies,
                "postdate": postdate,
                "lastpost": lastpost,
            }
        )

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
        items.append(
            {
                "title": t["title"],
                "href": t["href"],
                "desc": "",
                "extraInfo": {
                    "display_text_items": [
                        {"text": t["forum_name"]},
                        {"text": f"{t['replies']}回复"},
                    ],
                },
            }
        )
    return items


def fetch_top5(url: str) -> list[dict]:
    if url == "board:top":
        return fetch_top_board_top5()
    if url == "board:hupu":
        return fetch_hupu_top5()
    if url == "board:zhihu":
        return fetch_zhihu_top5(5)
    if url == "board:bilibili":
        return fetch_bilibili_top5()
    if url.startswith("tieba:"):
        return fetch_tieba_top5(url.split(":", 1)[1])
    if url.startswith("nga:"):
        return fetch_nga_top10()
    raise RuntimeError(f"不支持的数据源：{url}")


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
    failed_boards: list[str] = []
    for idx_board, (board_title, board_url) in enumerate(BOARDS):
        if idx_board > 0:
            time.sleep(1.5)
        lines.append(f"## {board_title}")
        sec_items = []
        try:
            items = fetch_top5(board_url)
            if not items:
                failed_boards.append(board_title)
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
                    f'<strong>{idx}. <a href="{html.escape(href)}" target="_blank" rel="noopener">{html.escape(title)}</a></strong>'
                    f"{f' <span>({html.escape(meta)})</span>' if meta else ''}<br>"
                    f"直链：<code>{html.escape(href)}</code>"
                    f"{f'<br><small>{html.escape(desc)}</small>' if desc and desc != '-' else ''}"
                    f"</li>"
                )
        except Exception as exc:
            failed_boards.append(board_title)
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
  {"".join(html_sections)}
</body>
</html>
"""
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(html_page)

    if failed_boards:
        print(
            f"部分板块抓取失败或为空：{', '.join(failed_boards)}",
            file=sys.stderr,
        )
        sys.exit(1)

    print("Successfully generated docs/index.html and docs/daily.txt")


if __name__ == "__main__":
    main()
