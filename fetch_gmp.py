import os
import re
import json
import requests
from datetime import datetime, timedelta
from bs4 import BeautifulSoup

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

DATA_FILE = "ipo_data.json"
CACHE_FILE = "sent_gmp_cache.json"


def get_ist_time():
    utc_now = datetime.utcnow()
    ist_now = utc_now + timedelta(hours=5, minutes=30)
    return ist_now.strftime("%d %b %Y, %I:%M %p")


def extract_gmp_percent(gmp_text, est_text=""):
    """GMP বা Est Listing যেকোনো জায়গা থেকে শতাংশ বের করবে"""
    combined = f"{gmp_text} {est_text}"
    # ব্র্যাকেটসহ বা ব্র্যাকেট ছাড়া যেকোনো % সংখ্যা ধরবে
    match = re.search(r'([-+]?\d+(?:\.\d+)?)\s*%', combined)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            return 0.0
    return 0.0


def send_telegram_alert(ipos):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID or not ipos:
        return

    cache = {}
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    new_alerts = []
    for ipo in ipos:
        name = ipo["name"]
        gmp_pct = ipo["gmp_pct"]
        if name not in cache or abs(gmp_pct - cache[name]) >= 5:
            new_alerts.append(ipo)
            cache[name] = gmp_pct

    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False)

    if not new_alerts:
        print("নতুন কোনো GMP অ্যালার্ট নেই।")
        return

    msg = "🚀 *লাইভ IPO GMP অ্যালার্ট (20%+ MB | 40%+ SME)*\n\n"
    for ipo in new_alerts:
        cat = "SME" if ipo["is_sme"] else "Mainboard"
        msg += (
            f"📌 *{ipo['name']}* ({cat})\n"
            f"📊 স্ট্যাটাস: `{ipo['status']}`\n"
            f"💰 GMP: *{ipo['gmp']}* ({ipo['gmp_pct']}%)\n"
            f"📅 আবেদন: `{ipo['open_date']} - {ipo['close_date']}`\n"
            f"🎯 লিস্টিং: `{ipo['listing_date']}`\n"
            f"📈 সাবস্ক্রিপশন: `{ipo['sub']}`\n"
            f"   └ QIB: `{ipo['qib']}` | NII: `{ipo['nii']}` | RTL: `{ipo['retail']}`\n"
            f"──────────────────\n"
        )

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown"}
    try:
        r = requests.post(url, json=payload, timeout=15)
        if r.status_code == 200:
            print("Telegram অ্যালার্ট সফলভাবে পাঠানো হয়েছে।")
        else:
            print("Telegram এরর:", r.text)
    except Exception as e:
        print("Telegram পাঠাতে সমস্যা:", e)


def fetch_ipo_data():
    url = "https://www.investorgain.com/report/live-ipo-gmp/331/all/"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    try:
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
    except Exception as e:
        print("ওয়েবসাইট লোড করতে সমস্যা:", e)
        return []

    soup = BeautifulSoup(response.text, "html.parser")
    table = soup.find("table")
    if not table:
        print("টেবিল পাওয়া যায়নি! (হয়তো সাইটটি JavaScript দিয়ে ডেটা লোড করছে)")
        return []

    headers_row = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
    print("পাওয়া কলামগুলো:", headers_row)

    def find_col(keywords, default=None):
        for i, h in enumerate(headers_row):
            if any(k in h for k in keywords):
                return i
        return default

    idx_name = find_col(["name", "ipo"], 0)
    idx_gmp = find_col(["gmp"], 1)
    idx_est = find_col(["est", "listing"], None)
    idx_sub = find_col(["sub"], 2)
    idx_open = find_col(["open"], None)
    idx_close = find_col(["close"], None)
    idx_listing = find_col(["listing date", "listing"], None)
    idx_qib = find_col(["qib"], None)
    idx_nii = find_col(["nii", "hni"], None)
    idx_rtl = find_col(["rii", "retail"], None)

    tbody = table.find("tbody") or table
    rows = tbody.find_all("tr")
    print(f"টেবিলে মোট রো পাওয়া গেছে: {len(rows)}")

    filtered_ipos = []

    for row in rows:
        cols = row.find_all("td")
        if len(cols) < 3:
            continue

        raw_name = cols[idx_name].get_text(" ", strip=True)
        row_text = row.get_text(" ", strip=True).lower()

        # স্ট্যাটাস শনাক্তকরণ (আরও ফ্লেক্সিবল)
        if re.search(r'\b(o|open|ongoing)\b', raw_name.lower()) or "open" in raw_name.lower():
            status = "Ongoing"
        elif re.search(r'\b(u|upcoming)\b', raw_name.lower()) or "upcoming" in raw_name.lower():
            status = "Upcoming"
        elif "listed" in raw_name.lower() or "close" in raw_name.lower():
            continue
        else:
            continue

        clean_name = re.sub(
            r'\s+(O|U|L|CT|Open|Upcoming|Listed|Close|Closed)$',
            '',
            raw_name,
            flags=re.IGNORECASE,
        ).strip()

        is_sme = ("sme" in clean_name.lower()) or ("sme" in row_text)

        gmp_text = cols[idx_gmp].get_text(" ", strip=True) if idx_gmp is not None and idx_gmp < len(cols) else "-"
        est_text = cols[idx_est].get_text(" ", strip=True) if idx_est is not None and idx_est < len(cols) else ""
        gmp_pct = extract_gmp_percent(gmp_text, est_text)

        print(f"চেক করা হচ্ছে: {clean_name} | SME: {is_sme} | Status: {status} | GMP: {gmp_text} ({gmp_pct}%)")

        if is_sme and gmp_pct < 40.0:
            continue
        if not is_sme and gmp_pct < 20.0:
            continue

        sub_text = cols[idx_sub].get_text(" ", strip=True) if idx_sub is not None and idx_sub < len(cols) else "-"
        open_date = cols[idx_open].get_text(" ", strip=True) if idx_open is not None and idx_open < len(cols) else "-"
        close_date = cols[idx_close].get_text(" ", strip=True) if idx_close is not None and idx_close < len(cols) else "-"
        listing_date = cols[idx_listing].get_text(" ", strip=True) if idx_listing is not None and idx_listing < len(cols) else "-"

        qib = cols[idx_qib].get_text(" ", strip=True) if idx_qib is not None and idx_qib < len(cols) else "-"
        nii = cols[idx_nii].get_text(" ", strip=True) if idx_nii is not None and idx_nii < len(cols) else "-"
        retail = cols[idx_rtl].get_text(" ", strip=True) if idx_rtl is not None and idx_rtl < len(cols) else "-"

        filtered_ipos.append({
            "name": clean_name,
            "is_sme": is_sme,
            "status": status,
            "gmp": gmp_text,
            "gmp_pct": gmp_pct,
            "sub": sub_text,
            "qib": qib,
            "nii": nii,
            "retail": retail,
            "open_date": open_date,
            "close_date": close_date,
            "listing_date": listing_date,
        })

    return filtered_ipos


def main():
    ipos = fetch_ipo_data()
    data = {
        "last_updated": get_ist_time(),
        "ipos": ipos,
    }

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    if not os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({}, f)

    print(f"মোট {len(ipos)}টি ফিল্টার্ড IPO সেভ করা হয়েছে।")
    send_telegram_alert(ipos)


if __name__ == "__main__":
    main()
