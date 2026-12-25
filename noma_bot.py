import os
import json
import re
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import feedparser

# قراءة ملف .env محلياً إذا كان موجوداً (بدون كسر متغيرات GitHub Secrets)
env_path = Path(".env")
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

SEEN_FILE = "seen_offers.json"
LAST_DIGEST_FILE = "last_digest.txt"
OFFSET_FILE = "tg_offset.json"

# أفضل النماذج النصية الظاهرة في ListModels لحسابك (بالترتيب)
GEMINI_MODELS = [
    "gemini-flash-latest",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

# قائمة واسعة من مصادر RSS (شركات AI، منصات، مجتمعات، أخبار، صفقات)
RSS_FEEDS = [
    # شركات ومختبرات AI رسمية
    "https://openai.com/news/rss.xml",
    "https://blog.google/technology/ai/rss/",
    "https://developers.googleblog.com/feeds/posts/default",
    "https://huggingface.co/blog/feed.xml",
    "https://blogs.microsoft.com/ai/feed/",
    "https://aws.amazon.com/blogs/machine-learning/feed/",
    "https://cloud.google.com/blog/products/ai-machine-learning/rss",
    "https://stability.ai/news?format=rss",
    "https://blog.nvidia.com/feed/",
    "https://github.blog/ai-and-ml/feed/",

    # أخبار وتقنية وتغطية عروض AI
    "https://techcrunch.com/category/artificial-intelligence/feed/",
    "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
    "https://venturebeat.com/category/ai/feed/",
    "https://arstechnica.com/ai/feed/",
    "https://www.wired.com/feed/tag/ai/latest/rss",
    "https://www.zdnet.com/topic/artificial-intelligence/rss.xml",
    "https://www.marktechpost.com/feed/",
    "https://analyticsindiamag.com/feed/",
    "https://aitoolanalysis.com/feed/",
    "https://theresanaiforthat.com/feed/",
    "https://www.bensbites.com/feed",
    "https://tldr.tech/api/rss/ai",

    # مجتمعات ونقاشات (Reddit / Hacker News)
    "https://www.reddit.com/r/LocalLLaMA/.rss",
    "https://www.reddit.com/r/artificial/.rss",
    "https://www.reddit.com/r/ChatGPT/.rss",
    "https://www.reddit.com/r/midjourney/.rss",
    "https://www.reddit.com/r/StableDiffusion/.rss",
    "https://www.reddit.com/r/freebies/.rss",
    "https://www.reddit.com/r/deals/.rss",
    "https://hnrss.org/newest?q=AI+free+credits+OR+subscription",

    # بحث تلقائي عبر Google News RSS (مجاني بدون API key)
    "https://news.google.com/rss/search?q=free+AI+subscription+OR+trial+OR+credits&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=free+ChatGPT+OR+Gemini+OR+Claude+student+OR+pro&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=free+AI+image+OR+video+generator+credits&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=AI+startup+free+tier+OR+promo+code&hl=en-US&gl=US&ceid=US:en",
]

# كلمات مفتاحية لتصفية العناصر قبل إرسالها لـ Gemini (تقلل استهلاك الكوتا)
KEYWORDS = [
    "free", "trial", "promo", "coupon", "credit", "credits", "student",
    "edu", "grant", "giveaway", "discount", "lifetime", "open source",
    "subscription", "plan", "tier", "beta", "access", "redeem", "offer",
    "مجاني", "مجانا", "اشتراك", "عرض", "رصيد", "طلاب", "تجربة",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; NomaAIDealsBot/1.0; +https://github.com)"
}


def load_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def clean_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def fetch_single_feed(url, limit_per_feed=10):
    items = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
        source_title = parsed.feed.get("title", url) if getattr(parsed, "feed", None) else url
        for entry in getattr(parsed, "entries", [])[:limit_per_feed]:
            link = (entry.get("link") or "").strip()
            if not link:
                continue
            title = clean_html(entry.get("title", ""))
            summary = clean_html(entry.get("summary", ""))[:350]
            blob = f"{title} {summary}".lower()
            if any(k in blob for k in KEYWORDS):
                items.append({
                    "source": source_title[:80],
                    "title": title,
                    "url": link,
                    "summary": summary,
                })
    except Exception:
        return []
    return items


def fetch_all_feeds(max_workers=12):
    all_items = []
    seen_urls_in_run = set()
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(fetch_single_feed, u) for u in RSS_FEEDS]
        for fut in as_completed(futures):
            for item in fut.result():
                if item["url"] not in seen_urls_in_run:
                    seen_urls_in_run.add(item["url"])
                    all_items.append(item)
    return all_items


def filter_with_gemini(items):
    # دفعة أصغر لتقليل زمن التوليد وتفادي ReadTimeout في GitHub Actions
    batch = items[:25]
    prompt = f"""
أنت محلل عروض ذكاء اصطناعي. من العناصر التالية (المجمعة من مصادر متعددة و Google News RSS)،
استخرج فقط العروض أو الخطط أو الرصيد المجاني الرسمي الخاص بالذكاء الاصطناعي
(شات، توليد صور، فيديو، صوت، برمجة، أدوات AI).
استبعد أي كراك، حسابات مسروقة، أو أخبار لا تحتوي على عرض/اشتراك/رصيد مجاني.

لكل عرض اذكر بدقة:
- الاسم ونوع الأداة
- هل هو مجاني فعلاً أم تجربة؟
- الشروط: هل يحتاج بطاقة دفع؟ إيميل جامعي (.edu)؟ بلد/منطقة محددة؟
- الرابط الرسمي

إذا لم يوجد عرض جديد، اكتب فقط: NO_NEW_OFFERS

البيانات:
{json.dumps(batch, ensure_ascii=False)}
"""
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    last_error = None

    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
        for attempt in range(2):
            try:
                r = requests.post(url, json=payload, timeout=90)
                if r.status_code in (404, 429, 500, 503):
                    last_error = requests.HTTPError(f"{r.status_code} on {model}: {r.text[:200]}", response=r)
                    time.sleep(3 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = r.json()
                candidates = data.get("candidates") or []
                parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
                text = "".join(p.get("text", "") for p in parts).strip()
                if text:
                    return text
            except requests.exceptions.RequestException as e:
                last_error = e
                time.sleep(3 * (attempt + 1))

    if last_error:
        raise last_error
    raise RuntimeError("لم يرجع أي نموذج من GEMINI_MODELS نصاً صالحاً.")


def send_telegram(chat_id, text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    for i in range(0, len(text), 4000):
        r = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text[i:i + 4000],
                "disable_web_page_preview": False,
            },
            timeout=20,
        )
        r.raise_for_status()


def handle_deals_command():
    offset_data = load_json(OFFSET_FILE, {"offset": 0})
    offset = offset_data.get("offset", 0)
    r = requests.get(
        f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
        params={"offset": offset, "timeout": 5},
        timeout=15,
    )
    if not r.ok:
        return
    updates = r.json().get("result", [])
    last_digest = ""
    if os.path.exists(LAST_DIGEST_FILE):
        with open(LAST_DIGEST_FILE, "r", encoding="utf-8") as f:
            last_digest = f.read().strip()

    for upd in updates:
        upd_id = upd["update_id"]
        offset = max(offset, upd_id + 1)
        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        # AI deals are private to the owner: /deals answers her chat only,
        # never the friend who receives the daily programming posts.
        if text.startswith("/deals") and chat_id == str(CHAT_ID):
            reply = last_digest or "ما كانش ملخص عروض محفوظ حالياً."
            send_telegram(chat_id, reply)
        elif text.startswith("/start") and chat_id:
            send_telegram(
                chat_id,
                "أهلاً 👋 منشور البرمجة اليومي يوصلك هنا كل صباح.\n"
                f"معرف حسابك (chat ID) هو: {chat_id}",
            )
        elif text.startswith("/myid") and chat_id:
            send_telegram(chat_id, f"معرف حسابك (chat ID) هو: {chat_id}")

    save_json(OFFSET_FILE, {"offset": offset})


def main():
    seen = set(load_json(SEEN_FILE, []))
    raw = fetch_all_feeds()
    new_items = [x for x in raw if x["url"] not in seen]

    if new_items:
        digest = filter_with_gemini(new_items)
        if digest != "NO_NEW_OFFERS":
            full_msg = f"🎁 عروض AI مجانية (مصادر متعددة):\n\n{digest}"
            send_telegram(CHAT_ID, full_msg)
            with open(LAST_DIGEST_FILE, "w", encoding="utf-8") as f:
                f.write(full_msg)
        for x in new_items[:25]:
            seen.add(x["url"])
        save_json(SEEN_FILE, list(seen))

    handle_deals_command()


if __name__ == "__main__":
    main()