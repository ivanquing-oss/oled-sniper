import json
import os
import requests

MAX_PRICE_CAD = 2000.0
NTFY_TOPIC = os.environ["NTFY_TOPIC"].strip()
SEEN_FILE = "seen_deals.json"

SEARCH_URL = "https://www.bestbuy.ca/api/v2/json/search"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://www.bestbuy.ca/en-ca/search?search=OLED+monitor",
}

EXCLUDE_KEYWORDS = [
    "tv", "television", "nintendo", "switch", "laptop", "zenbook",
    "vivobook", "protector", "cable", "mount", "stand", "arm", "bag", "case"
]

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(seen, f, indent=2)

def send_alert(name, price, reg_price, url, stock_note):
    clean_title = f"OLED DEAL: ${price:.2f} CAD".encode("ascii", "ignore").decode()
    body = f"{name}\nNow: ${price:.2f} CAD (Reg: ${reg_price:.2f})\nStatus: {stock_note}\n{url}"
    requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=body.encode("utf-8"),
        headers={
            "Title": clean_title,
            "Priority": "urgent",
            "Tags": "rotating_light,computer",
            "Click": url,
        },
        timeout=15,
    )

def main():
    seen = load_seen()
    params = {
        "query": "OLED monitor",
        "pageSize": 100,
        "sortBy": "price",
        "sortDir": "asc",
        "lang": "en-CA",
    }

    resp = requests.get(SEARCH_URL, params=params, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    products = resp.json().get("products", [])

    for item in products:
        # 1. Skip third-party Marketplace sellers (keep official Best Buy / Open Box only)
        if item.get("isMarketplace", False):
            continue

        name = item.get("name", "")
        name_lower = name.lower()

        # 2. Ensure it is actually an OLED monitor (not a TV, laptop, or accessory)
        if "oled" not in name_lower or "monitor" not in name_lower:
            continue
        if any(bad in name_lower for bad in EXCLUDE_KEYWORDS):
            continue

        # 3. Check CAD price threshold
        price = float(item.get("salePrice") or 999999)
        if price <= 0 or price > MAX_PRICE_CAD:
            continue

        # 4. Check if purchasable online or in-store anywhere in Canada
        is_purchasable = item.get("isPurchasable", False)
        has_store_stock = item.get("hasInStoreStock", False)
        if not (is_purchasable or has_store_stock):
            continue

        sku = str(item.get("sku", ""))
        deal_key = f"{sku}_{price:.2f}"
        if deal_key in seen:
            continue

        reg_price = float(item.get("regularPrice") or price)
        rel_url = item.get("productUrl", "")
        full_url = f"https://www.bestbuy.ca{rel_url}" if rel_url.startswith("/") else rel_url
        stock_note = "Available Online/Store" if is_purchasable else "In-Store Pickup Only"

        send_alert(name, price, reg_price, full_url, stock_note)
        seen[deal_key] = price

    save_seen(seen)

if __name__ == "__main__":
    main()
