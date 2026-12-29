import os
import re
import json
import html
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup

IST = ZoneInfo("Asia/Kolkata")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

# যেসব ওয়েবসাইট থেকে একে একে ডেটা আনার চেষ্টা করবে (Fallback order)
SOURCES = [
    {
        "name": "InvestorGain",
        "url": "https://www.investorgain.com/report/live-ipo-gmp/331/all/",
        "type": "investorgain",
    },
    {
        "name": "IPOWatch",
        "url": "https://ipowatch.in/ipo-grey-market-premium-latest-ipo-gmp/",
        "type": "ipowatch",
    },
    {
        "name": "Chittorgarh",
        "url": "https://www.chittorgarh.com/report/ipo-in-india-list-main-board-sme/82/",
        "type": "generic",
    },
]


def parse_float(text: str) -> float:
    if not text:
        return 0.0
    match = re.search(r"-?\d+(?:\.\d+)?", text.replace(",", ""))
    return float(match.group()) if match else 0.0


def parse_date(date_str: str):
    if not date_str or date_str.strip() in ("-", "TBA", "", "NA"):
        return None
    cleaned = re.sub(r"(st|nd|rd|th)", "", date_str.strip(), flags=re.I)
    now_year = datetime.now(IST).year
    for fmt in ("%d-%b-%Y", "%d-%b", "%d %b %Y", "%d %b", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            if dt.year == 1900:
                dt = dt.replace(year=now_year)
            return dt.date()
        except ValueError:
            continue
    return None


def clean_ipo_name(raw_name: str):
    is_sme = any(k in raw_name.upper() for k in ("SME", "NSE SME", "BSE SME"))
    category = "SME" if is_sme else "Mainboard"
    name = re.sub(r"\s*(NSE SME|BSE SME|SME|Mainboard|IPO)\s*", " ", raw_name, flags=re.I).strip()
    return name[:18], category


def find_col_index(headers, keywords):
    """টেবিলের হেডার দেখে কলামের ইনডেক্স খুঁজে বের করে (লেআউট বদলালেও কাজ করবে)।"""
    for idx, h in enumerate(headers):
        h_low = h.lower()
        if any(kw in h_low for kw in keywords):
            return idx
    return -1


def parse_table_generic(soup, source_name):
    """যেকোনো HTML টেবিল থেকে হেডার শনাক্ত করে IPO GMP ও সাবস্ক্রিপশন ডেটা বের করে।"""
    tables = soup.find_all("table")
    today = datetime.now(IST).date()
    results = []

    for table in tables:
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue

        headers = [th.get_text(" ", strip=True) for th in rows[0].find_all(["th", "td"])]
        name_idx = find_col_index(headers, ["name", "ipo", "company"])
        gmp_idx = find_col_index(headers, ["gmp"])
        if name_idx == -1 or gmp_idx == -1:
            continue

        open_idx = find_col_index(headers, ["open"])
        close_idx = find_col_index(headers, ["close"])
        qib_idx = find_col_index(headers, ["qib"])
        snii_idx = find_col_index(headers, ["snii", "s-nii", "small nii", "shni"])
        bnii_idx = find_col_index(headers, ["bnii", "b-nii", "big nii", "bhni"])
        nii_idx = find_col_index(headers, ["nii", "hni"])
        ret_idx = find_col_index(headers, ["retail", "rii", "ret"])

        for row in rows[1:]:
            cols = [td.get_text(" ", strip=True) for td in row.find_all("td")]
            if len(cols) <= max(name_idx, gmp_idx):
                continue

            raw_name = cols[name_idx]
            if not raw_name or len(raw_name) < 2:
                continue

            name, category = clean_ipo_name(raw_name)
            gmp_text = cols[gmp_idx]

            # GMP % এবং টাকা বের করা
            pct_match = re.search(r"(-?\d+(?:\.\d+)?)\s*%", gmp_text)
            gmp_pct = float(pct_match.group(1)) if pct_match else 0.0
            gmp_val = parse_float(gmp_text.split("(")[0])

            open_str = cols[open_idx] if open_idx != -1 and open_idx < len(cols) else "-"
            close_str = cols[close_idx] if close_idx != -1 and close_idx < len(cols) else "-"
            close_dt = parse_date(close_str)

            # শর্ত ১: Close date পার হয়ে গেলে দেখাবে না
            if close_dt and close_dt < today:
                continue

            # শর্ত ২: Mainboard 20%+ এবং SME 40%+
            if category == "Mainboard" and gmp_pct < 20:
                continue
            if category == "SME" and gmp_pct < 40:
                continue

            qib = cols[qib_idx] if qib_idx != -1 and qib_idx < len(cols) else "-"
            snii = cols[snii_idx] if snii_idx != -1 and snii_idx < len(cols) else "-"
            bnii = cols[bnii_idx] if bnii_idx != -1 and bnii_idx < len(cols) else "-"
            # যদি আলাদা Small/Big NII না থাকে, সাধারণ NII দেখাবে
            if snii == "-" and bnii == "-" and nii_idx != -1 and nii_idx < len(cols):
                snii = cols[nii_idx]
                bnii = "-"
            retail = cols[ret_idx] if ret_idx != -1 and ret_idx < len(cols) else "-"

            results.append({
                "name": name,
                "category": category,
                "gmp": f"₹{gmp_val:.0f}" if gmp_val else "-",
                "gmp_pct": f"{gmp_pct:.1f}%",
                "gmp_pct_num": gmp_pct,
                "open": open_str or "-",
                "close": close_str or "-",
                "qib": qib or "-",
                "snii": snii or "-",
                "bnii": bnii or "-",
                "retail": retail or "-",
                "source": source_name,
            })

        if results:
            break

    results.sort(key=lambda x: x["gmp_pct_num"], reverse=True)
    return results


def fetch_ipo_data_multi_source():
    """প্রথম যে ওয়েবসাইটটি থেকে ডেটা পাওয়া যাবে, সেটিই অটোমেটিক ব্যবহার করবে।"""
    for src in SOURCES:
        try:
            print(f"Trying source: {src['name']} ({src['url']})")
            resp = requests.get(src["url"], headers=HEADERS, timeout=20)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            ipos = parse_table_generic(soup, src["name"])
            if ipos:
                print(f"Success! Found {len(ipos)} filtered IPOs from {src['name']}.")
                return ipos, src["name"]
            else:
                print(f"No matching IPOs or table changed on {src['name']}, trying next...")
        except Exception as e:
            print(f"Failed to fetch from {src['name']}: {e}")
    return [], "None"


def build_telegram_message(ipos, source_name):
    now_str = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")
    if not ipos:
        return (
            f"<b>📊 IPO GMP Alert</b>\n"
            f"Updated: {now_str}\n\n"
            f"বর্তমানে কোনো Mainboard (≥20%) বা SME (≥40%) Upcoming/Running IPO পাওয়া যায়নি।"
        )

    header = (
        f"{'IPO':<15} {'CAT':<3} {'GMP%':<6} {'QIB':<5} {'sNII':<5} {'bNII':<5} {'RET':<5}\n"
        + "-" * 50
    )
    lines = [header]
    for item in ipos:
        cat_short = "SME" if item["category"] == "SME" else "MB"
        lines.append(
            f"{item['name'][:14]:<15} "
            f"{cat_short:<3} "
            f"{item['gmp_pct']:<6} "
            f"{str(item['qib'])[:5]:<5} "
            f"{str(item['snii'])[:5]:<5} "
            f"{str(item['bnii'])[:5]:<5} "
            f"{str(item['retail'])[:5]:<5}"
        )

    table_text = "\n".join(lines)
    return (
        f"<b>📊 Upcoming / Running IPO Alert</b>\n"
        f"Source: {source_name} | Mainboard ≥20% | SME ≥40%\n"
        f"Updated: {now_str}\n\n"
        f"<pre>{html.escape(table_text)}</pre>"
    )


def send_telegram(message: str):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram credentials missing. Skipping Telegram send.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=20)
    resp.raise_for_status()
    print("Telegram alert sent successfully.")


def generate_html_dashboard(ipos, source_name):
    now_str = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")
    rows_html = ""
    if not ipos:
        rows_html = '<tr><td colspan="8" style="text-align:center;padding:20px;">বর্তমানে শর্তানুযায়ী কোনো Upcoming/Running IPO নেই।</td></tr>'
    else:
        for item in ipos:
            badge_color = "#16a34a" if item["category"] == "Mainboard" else "#2563eb"
            rows_html += f"""
            <tr>
                <td><strong>{html.escape(item['name'])}</strong></td>
                <td><span class="badge" style="background:{badge_color}">{item['category']}</span></td>
                <td>{item['gmp']} ({item['gmp_pct']})</td>
                <td>{item['close']}</td>
                <td>{item['qib']}</td>
                <td>{item['snii']}</td>
                <td>{item['bnii']}</td>
                <td>{item['retail']}</td>
            </tr>"""

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Live IPO GMP & Subscription Tracker</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 16px; background: #0f172a; color: #f8fafc; }}
    .container {{ max-width: 1000px; margin: auto; background: #1e293b; padding: 20px; border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.3); }}
    h1 {{ margin: 0 0 6px; font-size: 20px; }}
    .meta {{ color: #94a3b8; font-size: 13px; margin-bottom: 16px; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 650px; font-size: 14px; }}
    th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid #334155; }}
    th {{ background: #0f172a; color: #cbd5e1; position: sticky; top: 0; }}
    .badge {{ padding: 2px 8px; border-radius: 999px; color: #fff; font-size: 11px; font-weight: 600; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>📊 Upcoming / Running IPO Tracker</h1>
    <div class="meta">Source: {source_name} • Filter: Mainboard ≥ 20% GMP | SME ≥ 40% GMP • Updated: {now_str}</div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>IPO Name</th>
            <th>Category</th>
            <th>GMP (%)</th>
            <th>Close Date</th>
            <th>QIB</th>
            <th>Small NII</th>
            <th>Big NII</th>
            <th>Retail</th>
          </tr>
        </thead>
        <tbody>{rows_html}</tbody>
      </table>
    </div>
  </div>
</body>
</html>"""

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(page)
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump({"updated_at": now_str, "source": source_name, "ipos": ipos}, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    ipos, source_name = fetch_ipo_data_multi_source()
    generate_html_dashboard(ipos, source_name)
    msg = build_telegram_message(ipos, source_name)
    send_telegram(msg)
