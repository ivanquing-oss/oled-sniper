import json
import os
import requests

MAX_PRICE_CAD = 2000.0  # Change back to 200.0 after your test notification works!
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
    r = requests.post(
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
    print(f"Sent ntfy alert -> HTTP {r.status_code} | {name} (${price:.2f})")

def main():
    seen = load_seen()
    params = {
        "query": "OLED monitor",
        "pageSize": 100,
        "lang": "en-CA",
    }

    resp = requests.get(SEARCH_URL, params=params, headers=HEADERS, timeout=20)
    print(f"Best Buy API HTTP status: {resp.status_code}")
    resp.raise_for_status()
    products = resp.json().get("products", [])
    print(f"Total products returned by API: {len(products)}")

    if products:
        print("Sample product keys:", list(products[0].keys()))

    matches = 0
    for item in products:
        if item.get("isMarketplace", False):
            continue

        name = item.get("name", "")
        name_lower = name.lower()

        if "oled" not in name_lower or "monitor" not in name_lower:
            continue
        if any(bad in name_lower for bad in EXCLUDE_KEYWORDS):
            continue

        price = float(item.get("salePrice") or item.get("regularPrice") or 999999)
        if price <= 0 or price > MAX_PRICE_CAD:
            continue

        avail_flags = [
            item.get("isPurchasable"),
            item.get("hasInStoreStock"),
            item.get("isAvailableOnline"),
            item.get("isAvailableInStore"),
        ]
        if any(v is not None for v in avail_flags) and not any(bool(v) for v in avail_flags):
            print(f"Skipped (out of stock): {name} - ${price:.2f}")
            continue

        sku = str(item.get("sku", ""))
        deal_key = f"{sku}_{price:.2f}"
        if deal_key in seen:
            continue

        reg_price = float(item.get("regularPrice") or price)
        rel_url = item.get("productUrl", "")
        full_url = f"https://www.bestbuy.ca{rel_url}" if rel_url.startswith("/") else rel_url
        stock_note = "In Stock (Online/Store)"

        send_alert(name, price, reg_price, full_url, stock_note)
        seen[deal_key] = price
        matches += 1

    print(f"Total new alerts sent this run: {matches}")
    save_seen(seen)

if __name__ == "__main__":
    main()
