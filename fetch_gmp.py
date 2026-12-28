import os
import re
import json
from datetime import datetime
import requests
from bs4 import BeautifulSoup

# GitHub Secrets থেকে টোকেন ও চ্যাট আইডি
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

# আপনার সেট করা শর্ত (Threshold)
MAINBOARD_THRESHOLD = 20.0  # মেইনবোর্ড: 20% বা তার বেশি
SME_THRESHOLD = 40.0        # SME: 40% বা তার বেশি

URL = "https://www.investorgain.com/report/live-ipo-gmp/331/"
CACHE_FILE = "sent_gmp_cache.json"
DATA_FILE = "ipo_data.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

def load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_cache(data):
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def save_ipo_data(ipo_list):
    output = {
        "last_updated": datetime.now().strftime("%d %b %Y, %I:%M %p"),
        "ipos": ipo_list
    }
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"{DATA_FILE} সফলভাবে আপডেট হয়েছে ({len(ipo_list)}টি IPO)।")

def send_telegram_message(message):
    if not BOT_TOKEN or not CHAT_ID:
        print("Error: TELEGRAM_BOT_TOKEN বা TELEGRAM_CHAT_ID পাওয়া যায়নি।")
        return False
    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        res = requests.post(api_url, json=payload, timeout=15)
        if res.status_code == 200:
            print("Telegram অ্যালার্ট সফলভাবে পাঠানো হয়েছে!")
            return True
        else:
            print(f"Telegram এরর: {res.text}")
            return False
    except Exception as e:
        print(f"মেসেজ পাঠাতে সমস্যা হয়েছে: {e}")
        return False

def get_subscription_details(ipo_url):
    """আইপিও পেজ থেকে QIB, NII, Retail সাবস্ক্রিপশন স্ট্যাটাস আনার চেষ্টা করে"""
    sub_data = {"QIB": "-", "NII": "-", "Retail": "-", "Total": "-"}
    if not ipo_url:
        return sub_data

    try:
        full_url = ipo_url if ipo_url.startswith("http") else f"https://www.investorgain.com{ipo_url}"
        res = requests.get(full_url, headers=HEADERS, timeout=12)
        if res.status_code != 200:
            return sub_data

        soup = BeautifulSoup(res.text, "html.parser")
        for tr in soup.find_all("tr"):
            text = tr.get_text(" ", strip=True)
            low = text.lower()
            nums = re.findall(r"\d+(?:\.\d+)?x", text, flags=re.IGNORECASE)
            if not nums:
                continue
            val = nums[-1]
            if "qib" in low:
                sub_data["QIB"] = val
            elif "nii" in low or "hni" in low:
                sub_data["NII"] = val
            elif "retail" in low or "rii" in low:
                sub_data["Retail"] = val
            elif "total" in low:
                sub_data["Total"] = val
    except Exception:
        pass
    return sub_data

def format_table(items):
    """Telegram-এ পরিষ্কার monospace টেবিল তৈরি করে"""
    lines = []
    lines.append("<pre>")
    lines.append(f"{'IPO':<16} {'GMP%':>6} {'QIB':>6} {'NII':>6} {'RTL':>6}")
    lines.append("-" * 44)
    for item in items:
        short_name = item["name"][:15]
        lines.append(
            f"{short_name:<16} "
            f"{item['gmp_pct']:>5.1f}% "
            f"{item['sub']['QIB']:>6} "
            f"{item['sub']['NII']:>6} "
            f"{item['sub']['Retail']:>6}"
        )
    lines.append("</pre>")
    return "\n".join(lines)

def fetch_ipo_gmp():
    try:
        response = requests.get(URL, headers=HEADERS, timeout=20)
        response.raise_for_status()
    except Exception as e:
        print(f"ওয়েবসাইট থেকে ডেটা আনতে ব্যর্থ: {e}")
        return

    soup = BeautifulSoup(response.text, "html.parser")
    table = soup.find("table", id="mainTable") or soup.find("table")
    if not table:
        print("টেবিল পাওয়া যায়নি। HTML স্ট্রাকচার বদলে থাকতে পারে বা পেজটি JS দিয়ে লোড হচ্ছে।")
        return

    rows = table.find("tbody").find_all("tr") if table.find("tbody") else table.find_all("tr")[1:]
    print(f"মোট {len(rows)}টি রো পাওয়া গেছে।")

    cache = load_cache()
    new_cache = {}

    all_ipos_for_app = []
    mainboard_updates = []
    sme_updates = []

    for row in rows:
        td_list = row.find_all("td")
        if len(td_list) < 3:
            continue

        cols = [td.get_text(" ", strip=True) for td in td_list]
        raw_name = cols[0]
        raw_price = cols[1] if len(cols) > 1 else "-"
        
        # যেকোনো কলাম থেকে GMP% খোঁজা (সাধারণত cols[2] বা cols[3]-এ থাকে)
        raw_gmp = cols[2] if len(cols) > 2 else ""
        pct_match = re.search(r"(-?\d+(?:\.\d+)?)\s*%", raw_gmp)
        if not pct_match:
            for c in cols[1:5]:
                m = re.search(r"(-?\d+(?:\.\d+)?)\s*%", c)
                if m:
                    raw_gmp = c
                    pct_match = m
                    break

        row_text = " ".join(cols).lower()
        if "listed" in row_text or "closed" in row_text:
            continue

        gmp_pct = float(pct_match.group(1)) if pct_match else 0.0

        is_sme = "sme" in raw_name.lower() or "bse sme" in row_text or "nse sme" in row_text
        clean_name = re.sub(r"\s+(Open|Upcoming|Close|Listed).*", "", raw_name, flags=re.IGNORECASE).strip()

        # স্ট্যাটাস বের করা
        if "open" in row_text:
            status = "Open"
        elif "upcoming" in row_text:
            status = "Upcoming"
        else:
            status = "Active"

        # লিংক থেকে সাবস্ক্রিপশন ডেটা আনা
        link_tag = td_list[0].find("a", href=True)
        ipo_url = link_tag["href"] if link_tag else None
        sub = get_subscription_details(ipo_url)

        # ওয়েব অ্যাপের (ipo_data.json) জন্য সব সক্রিয় IPO সেভ করা
        all_ipos_for_app.append({
            "name": clean_name,
            "type": "SME" if is_sme else "Mainboard",
            "price": raw_price,
            "gmp": raw_gmp if raw_gmp else "0%",
            "gmp_pct": gmp_pct,
            "subscription": sub["Total"],
            "rating": f"QIB: {sub['QIB']} | NII: {sub['NII']} | RTL: {sub['Retail']}",
            "status": status
        })

        # টেলিগ্রাম অ্যালার্টের শর্ত যাচাই
        meets_threshold = (is_sme and gmp_pct >= SME_THRESHOLD) or (not is_sme and gmp_pct >= MAINBOARD_THRESHOLD)
        if not meets_threshold:
            continue

        # ডুপ্লিকেট চেক করার জন্য ইউনিক সিগনেচার
        signature = f"{raw_gmp}|{sub['QIB']}|{sub['NII']}|{sub['Retail']}"
        new_cache[clean_name] = signature

        # আগের ক্যাশের সাথে না মিললেই কেবল অ্যালার্ট লিস্টে যোগ হবে
        if cache.get(clean_name) != signature:
            record = {
                "name": clean_name,
                "price": raw_price,
                "gmp_raw": raw_gmp,
                "gmp_pct": gmp_pct,
                "sub": sub,
            }
            if is_sme:
                sme_updates.append(record)
            else:
                mainboard_updates.append(record)

    # ওয়েব অ্যাপের জন্য লাইভ JSON ফাইল সেভ করা
    save_ipo_data(all_ipos_for_app)

    # টেলিগ্রামে মেসেজ পাঠানো
    if mainboard_updates or sme_updates:
        msg_parts = ["🚨 <b>হাই-GMP আইপিও ও সাবস্ক্রিপশন আপডেট</b>\n"]

        if mainboard_updates:
            msg_parts.append("🏢 <b>মেইনবোর্ড আইপিও (২০%+):</b>")
            msg_parts.append(format_table(mainboard_updates))

        if sme_updates:
            msg_parts.append("\n🏭 <b>SME আইপিও (৪০%+):</b>")
            msg_parts.append(format_table(sme_updates))

        msg_parts.append("\n<i>নোট: QIB, NII ও RTL (Retail) সাবস্ক্রিপশন ডেটা অনানুষ্ঠানিক ও পরিবর্তনশীল।</i>")

        sent = send_telegram_message("\n".join(msg_parts))
        if sent:
            save_cache(new_cache)
    else:
        print("কোনো নতুন আইপিও বা GMP/সাবস্ক্রিপশন পরিবর্তন পাওয়া যায়নি (ডুপ্লিকেট এড়ানো হয়েছে)।")
        save_cache(new_cache)

if __name__ == "__main__":
    fetch_ipo_gmp()
