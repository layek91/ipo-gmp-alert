import os
import re
import json
import requests
from datetime import datetime, timedelta
from bs4 import BeautifulSoup

# Telegram কনফিগারেশন (GitHub Secrets থেকে নেবে)
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

DATA_FILE = "ipo_data.json"
CACHE_FILE = "sent_gmp_cache.json"

def get_ist_time():
    utc_now = datetime.utcnow()
    ist_now = utc_now + timedelta(hours=5, minutes=30)
    return ist_now.strftime("%d %b %Y, %I:%M %p")

def extract_gmp_percent(gmp_text):
    """GMP টেক্সট থেকে শতাংশ (যেমন 25.5%) বের করে"""
    if not gmp_text:
        return 0.0
    match = re.search(r'\(([-+]?\d*\.?\d+)%\)', gmp_text)
    if match:
        return float(match.group(1))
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
        # আগে পাঠানো না হয়ে থাকলে বা GMP 5%-এর বেশি বাড়লে অ্যালার্ট যাবে
        if name not in cache or abs(gmp_pct - cache[name]) >= 5:
            new_alerts.append(ipo)
            cache[name] = gmp_pct

    if not new_alerts:
        print("নতুন কোনো GMP অ্যালার্ট নেই।")
        return

    msg = "🚀 *লাইভ IPO GMP অ্যালার্ট (20%+ MB | 40%+ SME)*\n\n"
    for ipo in new_alerts:
        cat = "SME" if ipo["is_sme"] else "Mainboard"
        msg += (
            f"📌 *{ipo['name']}* ({cat})\n"
            f"📊 স্ট্যাটাস: `{ipo['status']}`\n"
            f"💰 GMP: *{ipo['gmp']}*\n"
            f"📅 আবেদন: `{ipo['open_date']} - {ipo['close_date']}`\n"
            f"🎯 লিস্টিং: `{ipo['listing_date']}`\n"
            f"📈 সাবস্ক্রিপশন: `{ipo['sub']}`\n"
            f"   └ QIB: `{ipo['qib']}` | NII: `{ipo['nii']}` | RTL: `{ipo['retail']}`\n"
            f"──────────────────\n"
        )

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": msg,
        "parse_mode": "Markdown"
    }
    try:
        r = requests.post(url, json=payload, timeout=15)
        if r.status_code == 200:
            print("Telegram অ্যালার্ট সফলভাবে পাঠানো হয়েছে।")
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(cache, f, indent=2, ensure_ascii=False)
        else:
            print("Telegram এরর:", r.text)
    except Exception as e:
        print("Telegram পাঠাতে সমস্যা:", e)

def fetch_ipo_data():
    url = "https://www.investorgain.com/report/live-ipo-gmp/331/all/"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    response = requests.get(url, headers=headers, timeout=20)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    table = soup.find("table")
    if not table:
        print("টেবিল পাওয়া যায়নি!")
        return []

    # হেডার থেকে কলামের ইনডেক্স অটো-ডিটেক্ট করা
    headers_row = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
    
    def find_col(keywords, default=None):
        for i, h in enumerate(headers_row):
            if any(k in h for k in keywords):
                return i
        return default

    idx_name = find_col(["name", "ipo"], 0)
    idx_gmp = find_col(["gmp"], 1)
    idx_sub = find_col(["sub"], 2)
    idx_open = find_col(["open"], None)
    idx_close = find_col(["close"], None)
    idx_listing = find_col(["listing"], None)

    filtered_ipos = []

    for row in table.find("tbody").find_all("tr"):
        cols = row.find_all("td")
        if len(cols) < 4:
            continue

        raw_name = cols[idx_name].get_text(" ", strip=True)
        
        # ১. শুধুমাত্র Ongoing (O) বা Upcoming (U) রাখবে, Listed (L) বাদ দেবে
        status = "Upcoming"
        if re.search(r'\bO\b', raw_name) or "Open" in raw_name:
            status = "Ongoing"
        elif re.search(r'\bU\b', raw_name) or "Upcoming" in raw_name:
            status = "Upcoming"
        else:
            # লিস্টেড বা ক্লোজড আইপিও স্কিপ করা হবে
            continue

        clean_name = re.sub(r'\s+(O|U|L|CT|Open|Upcoming|Listed)$', '', raw_name).strip()
        is_sme = "SME" in clean_name.upper()

        gmp_text = cols[idx_gmp].get_text(" ", strip=True) if idx_gmp is not None and idx_gmp < len(cols) else "-"
        gmp_pct = extract_gmp_percent(gmp_text)

        # ২. ফিল্টার: Mainboard >= 20% এবং SME >= 40%
        if is_sme and gmp_pct < 40.0:
            continue
        if not is_sme and gmp_pct < 20.0:
            continue

        sub_text = cols[idx_sub].get_text(" ", strip=True) if idx_sub is not None and idx_sub < len(cols) else "-"
        open_date = cols[idx_open].get_text(" ", strip=True) if idx_open is not None and idx_open < len(cols) else "-"
        close_date = cols[idx_close].get_text(" ", strip=True) if idx_close is not None and idx_close < len(cols) else "-"
        listing_date = cols[idx_listing].get_text(" ", strip=True) if idx_listing is not None and idx_listing < len(cols) else "-"

        # সাবস্ক্রিপশন ব্রেকডাউন (যদি পেজে আলাদা কলামে থাকে বা ডিটেইল লিংকে)
        qib, nii, retail = "-", "-", "-"
        idx_qib = find_col(["qib"], None)
        idx_nii = find_col(["nii", "hni"], None)
        idx_rtl = find_col(["rii", "retail"], None)
        if idx_qib is not None and idx_qib < len(cols): qib = cols[idx_qib].get_text(" ", strip=True)
        if idx_nii is not None and idx_nii < len(cols): nii = cols[idx_nii].get_text(" ", strip=True)
        if idx_rtl is not None and idx_rtl < len(cols): retail = cols[idx_rtl].get_text(" ", strip=True)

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
            "listing_date": listing_date
        })

    return filtered_ipos

def main():
    ipos = fetch_ipo_data()
    data = {
        "last_updated": get_ist_time(),
        "ipos": ipos
    }

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print(f"মোট {len(ipos)}টি ফিল্টার্ড IPO সেভ করা হয়েছে।")
    send_telegram_alert(ipos)

if __name__ == "__main__":
    main()
