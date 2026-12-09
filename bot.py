"""
bakruu tweet bot
Her sabah W40K (%80) + oyun (%20) gündemini çeker,
Gemini ile Türkçe tweet taslakları yazar, Telegram'a gönderir.
Gerekli secret'lar: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, GEMINI_API_KEY
"""
import os
import html
import re
import urllib.parse

import feedparser
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODELS = [m for m in [os.environ.get("GEMINI_MODEL"), "gemini-4-hydrogen", "gemini-flash-latest", "gemini-2.5-flash"] if m]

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
        if title:
            items.append({"source": source, "title": title, "link": entry.get("link", "")})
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


def ask_gemini(prompt):
    last_err = None
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": 1.0}},
                timeout=90,
            )
            r.raise_for_status()
            data = r.json()
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception as e:
            last_err = f"{model}: {e}"
            print(f"[uyarı] Gemini hatası {last_err}")
    return f"⚠️ Taslaklar yazılamadı ({last_err}). Gündem yukarıda."


def send(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    for i in range(0, len(text), 4000):  # Telegram sınırı 4096 karakter
        r = requests.post(url, json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text[i:i + 4000],
            "disable_web_page_preview": True,
        }, timeout=30)
        r.raise_for_status()


def main():
    w40k, gaming, tech = collect()

    digest = ["📰 GÜNÜN GÜNDEMİ", ""]
    for i in w40k + gaming + tech:
        digest.append(f"• [{i['source']}] {i['title']}\n  {i['link']}")
    send("\n".join(digest))

    drafts = ask_gemini(PROMPT.format(w40k=fmt(w40k), gaming=fmt(gaming), tech=fmt(tech)))
    send("✍️ BUGÜNÜN TWEET TASLAKLARI\n\n" + drafts)


if __name__ == "__main__":
    main()
