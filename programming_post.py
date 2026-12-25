#!/usr/bin/env python3
"""Daily programming post for Aya and her friend.

Separation of audiences (important):
- AI deals stay in noma_bot.py and go ONLY to the owner (TELEGRAM_CHAT_ID).
- This module sends the daily programming post to the owner AND the friend
  (FRIEND_TELEGRAM_CHAT_ID). It never reads or forwards AI deals.

Continuity: if Gemini is unavailable, a built-in topic bank is used, so a
post is still produced every day. State prevents sending twice on the
same day, and remembers which recipients already received today's post.
"""

import argparse
import json
import os
import re
import textwrap
from datetime import date
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

STATE_FILE = Path("post_state.json")
OUTPUT_FILE = Path("daily_post.png")
# Username of the shared programming account, printed on every slide
# so credit survives reposts. Set ACCOUNT_HANDLE or fill this in.
ACCOUNT_HANDLE = os.environ.get("ACCOUNT_HANDLE", "@softly_cod_ed")

GEMINI_MODELS = ["gemini-flash-latest", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

# Category rotation by weekday (Monday=0 ... Sunday=6)
CATEGORIES = [
    "معلومة برمجية",
    "خطأ شائع",
    "اختصار مفيد",
    "سؤال للمتابعين",
    "مصطلح برمجي",
    "الكود قبل وبعد",
    "نصيحة للتعلم",
]

# Fallback bank: used when Gemini fails, so publishing never stops.
FALLBACK_POSTS = [
    {
        "title": "ما الفرق بين == و === في JavaScript؟",
        "body": "العلامة == تقارن القيمة بعد تحويل النوع، أما === فتقارن القيمة والنوع معًا. لذلك النتيجة قد تختلف!",
        "code": "5 == \"5\"   // true\n5 === \"5\"  // false",
        "caption": "فرق صغير في الكتابة، فرق كبير في النتيجة 👀\nاستعمل === دائمًا حتى تتفادى مفاجآت تحويل الأنواع في JavaScript.",
        "hashtags": "#برمجة #جافاسكريبت #تعلم_البرمجة #JavaScript",
    },
    {
        "title": "لماذا نستعمل Git؟",
        "body": "Git يحفظ تاريخ مشروعك خطوة بخطوة. إذا أفسدت شيئًا، يمكنك الرجوع إلى نسخة سابقة بدل البدء من الصفر.",
        "code": "git add .\ngit commit -m \"first version\"",
        "caption": "Git ليس للفرق الكبيرة فقط، حتى مشروعك الشخصي يستحق تاريخًا يحميه 💾",
        "hashtags": "#برمجة #Git #تعلم_البرمجة #مطورين",
    },
    {
        "title": "خطأ شائع: نسيان تحديث متغير الحلقة",
        "body": "إذا لم يتغير شرط الحلقة أبدًا، ستدور إلى ما لا نهاية ويتجمد البرنامج. تأكد دائمًا أن الحلقة تقترب من نهايتها.",
        "code": "i = 0\nwhile i < 5:\n    print(i)\n    i += 1  # لا تنسَ هذا السطر",
        "caption": "حلقة لا نهائية؟ أول شيء تفقده: هل يتغير متغير الشرط داخل الحلقة؟ 🔁",
        "hashtags": "#برمجة #بايثون #أخطاء_شائعة #تعلم_البرمجة",
    },
    {
        "title": "ما معنى API؟",
        "body": "الـ API هو وسيط يسمح لبرنامجين بالتكلم مع بعضهما: تطلب معلومة بصيغة متفق عليها، فيرجع لك الجواب.",
        "code": "GET /weather?city=Algiers\n→ { \"temp\": 24 }",
        "caption": "كل مرة يظهر الطقس في تطبيقك، هناك API يعمل في الخلفية 🌦️",
        "hashtags": "#برمجة #API #تعلم_البرمجة #تقنية",
    },
    {
        "title": "اختصار يوفر وقتك في VS Code",
        "body": "اضغط Ctrl + / لتحويل السطر الحالي إلى تعليق أو إلغاء التعليق عنه، دون كتابة أي رمز بنفسك.",
        "code": "Ctrl + /  →  تعليق / إلغاء تعليق",
        "caption": "اختصار صغير، استعمال يومي ⌨️ جرّبه في مشروعك القادم.",
        "hashtags": "#برمجة #VSCode #اختصارات #تعلم_البرمجة",
    },
    {
        "title": "سؤال اليوم للمبرمجين",
        "body": "ما أول لغة برمجة تعلمتها، وهل ما زلت تستعملها اليوم؟ اكتب جوابك في التعليقات.",
        "code": "",
        "caption": "أول لغة تعلمتها تركت أثرًا في طريقة تفكيرك، أليس كذلك؟ 💬 شاركنا قصتك.",
        "hashtags": "#برمجة #سؤال_اليوم #مجتمع_المبرمجين #تعلم_البرمجة",
    },
    {
        "title": "نصيحة: اقرأ رسالة الخطأ كاملة",
        "body": "رسالة الخطأ ليست عدوك؛ غالبًا تخبرك بنوع المشكلة ورقم السطر. اقرأها بهدوء قبل البحث عن الحل.",
        "code": "NameError: name 'x' is not defined",
        "caption": "نصف الحل موجود في رسالة الخطأ نفسها 🔍 اقرأها أولًا، ثم ابحث.",
        "hashtags": "#برمجة #نصائح #تعلم_البرمجة #مطورين",
    },
]


def load_state():
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    return {"last_date": "", "sent_to": [], "topics": []}


def save_state(state):
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def recipients():
    """Owner first, then friend. AI deals never use this list."""
    ids = []
    owner = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    friend = os.environ.get("FRIEND_TELEGRAM_CHAT_ID", "").strip()
    for chat_id in (owner, friend):
        if chat_id and chat_id not in ids:
            ids.append(chat_id)
    return ids


def generate_with_gemini(category, seen_topics):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    prompt = f"""أنت كاتب محتوى حساب برمجة عربي موجه للمبتدئين والطلبة.
اكتب منشور اليوم من نوع: {category}
لا تكرر هذه المواضيع السابقة: {json.dumps(seen_topics[-30:], ensure_ascii=False)}
الشروط:
- معلومة صحيحة وبسيطة، بلا موسيقى وبلا محتوى مخالف.
- العنوان قصير وواضح.
- عدد الصور (slides) حسب الموضوع لا عدد ثابت: معلومة بسيطة صورة واحدة،
  ومفهوم يحتاج شرحًا ومثالًا من صورتين إلى خمس صور. لا حشو ولا تكرار.
- كل صورة فيها heading قصير وbody سطران أو ثلاثة، ومثال code قصير إذا ناسب.
- الكابشن جاهز للنشر مع سؤال خفيف للمتابعين.
أجب بـ JSON فقط بهذه المفاتيح: title, slides (قائمة عناصرها heading, body, code), caption, hashtags"""
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    for model in GEMINI_MODELS:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": api_key},
                json=payload,
                timeout=60,
            )
            if not r.ok:
                continue
            parts = (
                (r.json().get("candidates") or [{}])[0]
                .get("content", {})
                .get("parts", [])
            )
            text = "".join(p.get("text", "") for p in parts).strip()
            start, end = text.find("{"), text.rfind("}")
            if start == -1 or end == -1:
                continue
            post = json.loads(text[start : end + 1])
            slides = post.get("slides") or []
            if post.get("title") and slides and post.get("caption"):
                clean_slides = []
                for slide in slides[:6]:
                    if not isinstance(slide, dict):
                        continue
                    clean_slides.append({
                        "heading": str(slide.get("heading", ""))[:90],
                        "body": str(slide.get("body", ""))[:320],
                        "code": str(slide.get("code", ""))[:300],
                    })
                clean_slides = [x for x in clean_slides if x["heading"] or x["body"] or x["code"]]
                if clean_slides:
                    return {
                        "title": str(post["title"])[:90],
                        "slides": clean_slides,
                        "caption": str(post["caption"])[:900],
                        "hashtags": str(post.get("hashtags", "#برمجة #تعلم_البرمجة"))[:200],
                    }
        except (requests.RequestException, ValueError, KeyError, IndexError):
            continue
    return None


def normalize_slides(post):
    """Return the slide list; slide count follows the topic, never fixed."""
    if post.get("slides"):
        return post["slides"]
    slides = [{"heading": post["title"], "body": post.get("body", ""), "code": ""}]
    if (post.get("code") or "").strip():
        slides.append({"heading": "مثال عملي", "body": "", "code": post["code"]})
    return slides


def pick_post(category, seen_topics):
    post = generate_with_gemini(category, seen_topics)
    if post and post["title"] not in seen_topics:
        return post
    for candidate in FALLBACK_POSTS:
        if candidate["title"] not in seen_topics:
            return dict(candidate)
    # Bank exhausted: reuse the oldest topic rather than sending nothing.
    return dict(FALLBACK_POSTS[0])


# ---------- design ----------

FONT_CANDIDATES = [
    os.environ.get("FONT_PATH", ""),
    "/usr/share/fonts/truetype/noto/NotoKufiArabic-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONT_REGULAR_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
FONT_MONO_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def font(candidates, size):
    for path in candidates:
        if path and Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
TOKEN_RE = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+"
    r"|[^\s\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+"
    r"|\s+"
)


def _token_width(draw, token, ar_font, lat_font):
    if token.isspace():
        return ar_font.size * 0.30
    if ARABIC_RE.match(token):
        return draw.textlength(token, font=ar_font, direction="rtl", language="ar")
    return draw.textlength(token, font=lat_font, direction="ltr")


def mixed_width(draw, text, ar_font, lat_font):
    return sum(_token_width(draw, t, ar_font, lat_font) for t in TOKEN_RE.findall(text))


def wrap_rtl(draw, text, ar_font, lat_font, max_width):
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if mixed_width(draw, trial, ar_font, lat_font) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def draw_mixed_line(draw, line, ar_font, lat_font, right_x, y, fill):
    """Draw one RTL line, switching fonts for Latin/code fragments.

    Noto Arabic fonts contain no Latin glyphs, so a single-font draw would
    render words like JavaScript or == as empty boxes.
    """
    cursor = right_x
    for token in TOKEN_RE.findall(line):
        width = _token_width(draw, token, ar_font, lat_font)
        if token.isspace():
            cursor -= width
        elif ARABIC_RE.match(token):
            draw.text((cursor, y), token, font=ar_font, fill=fill,
                      anchor="rs", direction="rtl", language="ar")
            cursor -= width
        else:
            draw.text((cursor, y), token, font=lat_font, fill=fill,
                      anchor="rs", direction="ltr")
            cursor -= width


def draw_rtl(draw, lines, ar_font, lat_font, right_x, y, fill, line_gap):
    for line in lines:
        draw_mixed_line(draw, line, ar_font, lat_font, right_x, y + ar_font.size, fill)
        y += line_gap
    return y


def render_post(post, category, out_path=OUTPUT_FILE, slide=None, index=0, total=1):
    W, H = 1080, 1350
    img = Image.new("RGB", (W, H), (10, 18, 38))
    draw = ImageDraw.Draw(img, "RGBA")
    # vertical gradient
    for y in range(H):
        t = y / H
        draw.line(
            [(0, y), (W, y)],
            fill=(int(10 + 14 * t), int(18 + 10 * t), int(38 + 34 * t)),
        )
    # decorative dots + glow circles
    for gx in range(70, W - 40, 56):
        for gy in range(60, 300, 56):
            draw.ellipse([gx, gy, gx + 5, gy + 5], fill=(94, 234, 212, 70))
    draw.ellipse([W - 330, -190, W + 130, 270], fill=(45, 212, 191, 36))
    draw.ellipse([-220, H - 330, 240, H + 130], fill=(56, 189, 248, 30))

    margin = 84
    right = W - margin
    accent = (45, 212, 191)
    white = (248, 250, 252)
    soft = (203, 213, 225)

    # category pill (right aligned)
    pill_font = font(FONT_CANDIDATES, 36)
    pill_w = draw.textlength(category, font=pill_font, direction="rtl", language="ar") + 64
    draw.rounded_rectangle(
        [right - pill_w, 84, right, 156], radius=36,
        fill=(45, 212, 191, 38), outline=accent, width=2,
    )
    draw.text(
        (right - 32, 120), category, font=pill_font, fill=accent,
        anchor="rm", direction="rtl", language="ar",
    )
    draw.text((margin, 120), "</>", font=font(FONT_MONO_CANDIDATES, 44),
              fill=(56, 189, 248), anchor="lm")

    slide = slide or normalize_slides(post)[0]
    # title
    title_font = font(FONT_CANDIDATES, 72)
    title_lat = font(["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"], 60)
    y = draw_rtl(
        draw, wrap_rtl(draw, slide["heading"], title_font, title_lat, W - 2 * margin),
        title_font, title_lat, right, 246, white, 104,
    )
    # accent bar
    draw.rounded_rectangle([right - 150, y + 16, right, y + 28], radius=6, fill=accent)
    y += 78

    # body
    body_font = font(FONT_REGULAR_CANDIDATES, 44)
    body_lat = font(["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"], 40)
    y = draw_rtl(
        draw, wrap_rtl(draw, slide["body"], body_font, body_lat, W - 2 * margin),
        body_font, body_lat, right, y, soft, 74,
    )

    # code card
    code = (slide.get("code") or "").strip()
    if code:
        y += 34
        code_lines = []
        for raw in code.splitlines()[:5]:
            code_lines.extend(textwrap.wrap(raw, width=42) or [""])
        card_h = 64 + len(code_lines) * 52
        draw.rounded_rectangle(
            [margin, y, right, y + card_h], radius=28,
            fill=(2, 6, 23, 215), outline=(51, 65, 85), width=2,
        )
        for i, dot_color in enumerate([(248, 113, 113), (250, 204, 21), (74, 222, 128)]):
            cx = margin + 42 + i * 40
            draw.ellipse([cx, y + 26, cx + 18, y + 44], fill=dot_color)
        code_font = font(FONT_MONO_CANDIDATES, 34)
        cy = y + 70
        for line in code_lines:
            draw.text((margin + 42, cy), line, font=code_font, fill=(165, 243, 252))
            cy += 52
        y += card_h

    draw.text((W - 70, H - 330), "{ ; }",
              font=font(FONT_MONO_CANDIDATES, 120), fill=(24, 54, 88),
              anchor="ra")

    # footer
    footer_font = font(
        ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
        if ACCOUNT_HANDLE else FONT_REGULAR_CANDIDATES, 34)
    if total > 1:
        draw.text((margin, H - 92), f"{index + 1} / {total}",
                  font=font(FONT_MONO_CANDIDATES, 34), fill=(148, 163, 184),
                  anchor="lm")
    footer_text = ACCOUNT_HANDLE or "احفظ المنشور وشاركه مع صديق يتعلم البرمجة"
    draw.text(
        (W // 2, H - 92), footer_text,
        font=footer_font, fill=(148, 163, 184), anchor="mm",
        direction="ltr" if ACCOUNT_HANDLE else "rtl",
        language=None if ACCOUNT_HANDLE else "ar",
    )
    img.save(out_path, "PNG")
    return out_path


# ---------- sending ----------

def render_slides(post, category):
    slides = normalize_slides(post)
    paths = []
    for i, slide in enumerate(slides):
        path = Path(f"daily_post_{i + 1}.png")
        render_post(post, category, path, slide=slide, index=i, total=len(slides))
        paths.append(path)
    return paths


def send_post(bot_token, chat_id, image_paths, post, today):
    note = (
        f"📌 منشور البرمجة تاع اليوم ({today}) جاهز للنشر "
        f"({len(image_paths)} صورة).\n"
        "اللي تنشرو فيكم تعلّم الأخرى باش ما يتكررش."
    )
    if len(image_paths) == 1:
        with open(image_paths[0], "rb") as fh:
            r = requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendPhoto",
                data={"chat_id": chat_id, "caption": note},
                files={"photo": fh},
                timeout=30,
            )
        r.raise_for_status()
    else:
        media = []
        files = {}
        handles = []
        try:
            for i, path in enumerate(image_paths[:10]):
                fh = open(path, "rb")
                handles.append(fh)
                files[f"file{i}"] = fh
                item = {"type": "photo", "media": f"attach://file{i}"}
                if i == 0:
                    item["caption"] = note
                media.append(item)
            r = requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendMediaGroup",
                data={"chat_id": chat_id, "media": json.dumps(media)},
                files=files,
                timeout=60,
            )
            r.raise_for_status()
        finally:
            for fh in handles:
                fh.close()
    caption = f"{post['caption']}\n\n{post['hashtags']}".strip()
    r = requests.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={"chat_id": chat_id, "text": caption},
        timeout=30,
    )
    r.raise_for_status()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="render a sample post without sending anything")
    args = parser.parse_args()

    today = date.today().isoformat()
    category = CATEGORIES[date.today().weekday()]
    state = load_state()

    if args.dry_run:
        post = dict(FALLBACK_POSTS[0])
        paths = render_slides(post, "معلومة برمجية")
        print(f"dry-run sample: {len(paths)} slide(s) {paths} - {post['title']}")
        return

    bot_token = os.environ["TELEGRAM_BOT_TOKEN"]
    targets = recipients()
    if not targets:
        raise SystemExit("No recipients: set TELEGRAM_CHAT_ID (and FRIEND_TELEGRAM_CHAT_ID).")

    force = os.environ.get("FORCE_POST", "") == "1"
    if state.get("last_date") == today and not force:
        remaining = [c for c in targets if c not in state.get("sent_to", [])]
        if not remaining:
            print("Today's post was already sent to everyone; skipping.")
            return
    else:
        remaining = targets
        state["sent_to"] = []

    post = pick_post(category, state.get("topics", []))
    image_paths = render_slides(post, category)

    for chat_id in remaining:
        send_post(bot_token, chat_id, image_paths, post, today)
        state["sent_to"].append(chat_id)
        state["last_date"] = today
        save_state(state)  # save after each recipient: no duplicates on retry

    if post["title"] not in state.get("topics", []):
        state.setdefault("topics", []).append(post["title"])
    save_state(state)
    print(f"Sent '{post['title']}' to {len(remaining)} recipient(s).")


if __name__ == "__main__":
    main()
