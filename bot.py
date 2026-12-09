"""
bakruu tweet bot
Her sabah W40K (%80) + oyun (%20) gündemini çeker,
Gemini ile Türkçe tweet taslakları yazar, Telegram'a gönderir.
Gerekli secret'lar: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, GEMINI_API_KEY
"""
import os
import html
import time
import json
import re
import urllib.parse

import functools
import feedparser
import requests

print = functools.partial(print, flush=True)  # loglar anında görünsün

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODELS = [m for m in [os.environ.get("GEMINI_MODEL"), "gemini-4-hydrogen", "gemini-flash-latest", "gemini-flash-lite-latest"] if m]

UA = {"User-Agent": "bakruu-tweet-bot/1.0 (personal daily digest)"}


def google_news(query, n):
    q = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={q}+when:2d&hl=en-US&gl=US&ceid=US:en"
    return feed_items(url, n, "Haber")


def reddit_top(sub, n):
    return feed_items(f"https://www.reddit.com/r/{sub}/top/.rss?t=day", n, f"r/{sub}")


def feed_items(url, n, source):
    try:
        r = requests.get(url, headers=UA, timeout=20)
        r.raise_for_status()
        feed = feedparser.parse(r.content)
    except Exception as e:
        print(f"[uyarı] {source} çekilemedi: {e}")
        return []
    items = []
    for entry in feed.entries[:n]:
        title = html.unescape(re.sub(r"<[^>]+>", "", entry.get("title", ""))).strip()
        if not title:
            continue
        src = source
        if source == "Haber" and " - " in title:
            title, src = title.rsplit(" - ", 1)
        items.append({"source": src.strip(), "title": title.strip(), "link": entry.get("link", "")})
    return items


def collect():
    w40k = (
        reddit_top("Warhammer40k", 6)
        + reddit_top("40kLore", 5)
        + google_news("Warhammer 40k", 5)
    )
    gaming = google_news("Call of Duty", 3) + google_news("video game news", 2)
    tech = (
        feed_items("https://www.bleepingcomputer.com/feed/", 3, "BleepingComputer")
        + feed_items("https://feeds.feedburner.com/TheHackersNews", 3, "The Hacker News")
        + feed_items("https://hnrss.org/frontpage?points=300", 3, "Hacker News")
    )
    if not tech:
        tech = google_news("cybersecurity", 4) + google_news("software developer", 2)
    return w40k, gaming, tech


PROMPT = """Sen Mert'in (bakruu) X/Twitter asistanısın. Mert Türkçe Warhammer 40K içerik üreticisi
(YouTube, Instagram Reels), ayrıca oyun incelemeleri yapıyor (Call of Duty vb.).
Mesleği siber güvenlik / IT / yazılım; bu alanda da konuşabilecek biri.
YouTube ve Instagram'da büyüdü ama X'te büyüyemedi; tweet atmayı öğreniyor.

Tarzı: samimi, esprili, lore'u iyi bilen bir W40K meraklısı. Türk internet dili, abartısız argo,
yer yer Türkiye'ye dair benzetmeler. Asla kurumsal değil.

Bugünün gündemi:
--- W40K ---
{w40k}
--- OYUN ---
{gaming}
--- SİBER GÜVENLİK / IT / YAZILIM ---
{tech}

Görev: Bu gündemden ilham alarak TAM 5 tweet taslağı yaz:
- 3 tanesi W40K, 1 tanesi oyun, 1 tanesi siber güvenlik/IT/yazılım.
- Siber güvenlik tweetinde teknik doğruluğa dikkat et; sade anlat, gerekirse W40K benzetmesi yap
  (örn. bir zafiyeti Tech-Priest'lerin unuttuğu bir ritüele benzetmek gibi).
- Formatlar farklı olsun: hot take, takipçiye soru, thread açılışı (🧵), haber tepkisi, mizah/meme metni.
- Her tweet 280 karakteri geçmesin. Hashtag spam'i yapma (en fazla 1).
- Gündem yetmezse genel W40K lore'undan konu seçebilirsin.
- Uydurma haber/duyuru yazma; haberden bahsediyorsan gündemdeki başlığa sadık kal.

Sonra 1 tane "Reply fikri" ver: büyük bir İngilizce W40K hesabına ne tarz yorum atılabilir (İngilizce, kısa).

Çıktı formatı (düz metin, markdown kullanma):

1) [FORMAT ADI]
<tweet metni>
💡 Neden işe yarar: <tek cümle>

... (5'e kadar)

💬 Reply fikri: <metin>
"""


def fmt(items):
    return "\n".join(f"- [{i['source']}] {i['title']}" for i in items) or "- (bugün veri yok)"


DEADLINE = time.time() + 6 * 60  # Gemini için toplam en fazla 6 dakika


def ask_gemini(prompt):
    errors = []
    for model in GEMINI_MODELS:
        if time.time() > DEADLINE:
            print("[uyarı] Gemini süre sınırı doldu, vazgeçiliyor")
            break
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(2):
            if time.time() > DEADLINE:
                break
            print(f"[bilgi] {model} deneniyor (deneme {attempt + 1})")
            try:
                r = requests.post(
                    url,
                    headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                    json={"contents": [{"parts": [{"text": prompt}]}],
                          "generationConfig": {"temperature": 1.0}},
                    timeout=75,
                )
                if r.status_code == 404:
                    errors.append(f"{model}: model bulunamadı")
                    break  # sonraki modele geç
                if r.status_code == 429 and "PerDay" in r.text:
                    print(f"[uyarı] {model} günlük kota doldu, sonraki modele geçiliyor")
                    errors.append(f"{model}: günlük kota")
                    break
                if r.status_code in (429, 500, 503):
                    wait = 30
                    print(f"[uyarı] {model} {r.status_code}, {wait}s bekleniyor: {r.text[:200]}")
                    errors.append(f"{model}: {r.status_code}")
                    time.sleep(wait)
                    continue
                r.raise_for_status()
                data = r.json()
                parts = data["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                if text:
                    print(f"[bilgi] Gemini modeli: {model}")
                    return text
                errors.append(f"{model}: boş cevap")
                break
            except Exception as e:
                errors.append(f"{model}: {e}")
                print(f"[uyarı] Gemini hatası {model}: {e}")
                break
    return None


def send(text, html_mode=False):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    # Telegram sınırı 4096 karakter: paragraf sınırlarından böl
    chunks, cur = [], ""
    for block in text.split("\n\n"):
        if len(cur) + len(block) + 2 > 3900 and cur:
            chunks.append(cur)
            cur = ""
        cur += block + "\n\n"
    if cur.strip():
        chunks.append(cur)
    for chunk in chunks:
        payload = {"chat_id": TELEGRAM_CHAT_ID, "text": chunk[:4000],
                   "disable_web_page_preview": True}
        if html_mode:
            payload["parse_mode"] = "HTML"
        r = requests.post(url, json=payload, timeout=30)
        if r.status_code != 200 and html_mode:  # HTML bozulursa düz metin gönder
            payload.pop("parse_mode")
            r = requests.post(url, json=payload, timeout=30)
        r.raise_for_status()


HEADLINE_PROMPT = """Aşağıdaki İngilizce haber başlıklarını Türkçe, kısa ve merak uyandıran
başlıklara çevir. Tıklama tuzağı yapma, anlamı koru ama sıkıcı olmasın; Türk internet dili, en fazla 1 emoji.
Her başlık en fazla 90 karakter. Sadece JSON dizi döndür, aynı sırada ve aynı sayıda:
["başlık 1", "başlık 2", ...]

Başlıklar:
{titles}
"""


def turkish_headlines(items):
    if not items:
        return []
    titles = "\n".join(f"{n+1}. {i['title']}" for n, i in enumerate(items))
    raw = ask_gemini(HEADLINE_PROMPT.format(titles=titles))
    if not raw:
        return [i["title"] for i in items]
    try:
        raw = raw[raw.index("["): raw.rindex("]") + 1]
        out = json.loads(raw)
        if isinstance(out, list) and len(out) == len(items):
            return [str(x) for x in out]
    except Exception as e:
        print(f"[uyarı] Türkçe başlık çevirisi başarısız: {e}")
    return [i["title"] for i in items]


def section(emoji, name, items, heads):
    if not items:
        return ""
    lines = [f"<b>{emoji} {name}</b>"]
    for it, h in zip(items, heads):
        lines.append(
            f'▸ <a href="{html.escape(it["link"], quote=True)}">{html.escape(h)}</a>\n'
            f'   <i>{html.escape(it["source"])}</i>'
        )
    return "\n".join(lines)


def main():
    w40k, gaming, tech = collect()

    # Önce taslaklar (en önemli kısım), sonra başlıklar
    drafts = ask_gemini(PROMPT.format(w40k=fmt(w40k), gaming=fmt(gaming), tech=fmt(tech)))
    time.sleep(15)  # ücretsiz katmanın dakikalık sınırına takılmamak için

    all_items = w40k + gaming + tech
    heads = turkish_headlines(all_items)
    a, b = len(w40k), len(w40k) + len(gaming)
    parts = [
        "<b>☀️ GÜNAYDIN MERT — GÜNÜN GÜNDEMİ</b>",
        section("⚔️", "WARHAMMER 40K", w40k, heads[:a]),
        section("🎮", "OYUN", gaming, heads[a:b]),
        section("🛡️", "SİBER GÜVENLİK / IT", tech, heads[b:]),
    ]
    send("\n\n".join(p for p in parts if p), html_mode=True)

    if not drafts:
        drafts = "⚠️ Taslaklar bugün yazılamadı (Gemini cevap vermedi). Ayrıntı GitHub Actions loglarında."
    send("✍️ BUGÜNÜN TWEET TASLAKLARI\n\n" + drafts)


if __name__ == "__main__":
    main()
