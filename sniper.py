import json
import os
import re
import time
import requests

MAX_PRICE_CAD = 2000.0
COOLDOWN_SECONDS = 24 * 3600       # Re-alert same SKU/price after 24 hours
ERROR_COOLDOWN_SECONDS = 6 * 3600  # At most 1 error alert every 6 hours
MAX_PAGES = 10

NTFY_TOPIC = os.environ["NTFY_TOPIC"].strip()
SEEN_FILE = "seen_deals.json"

SEARCH_URL = "https://www.bestbuy.ca/api/v2/json/search"
AVAIL_URL = "https://www.bestbuy.ca/ecomm-api/availability/products"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://www.bestbuy.ca/en-ca/search?search=OLED+monitor",
}

EXCLUDE_PATTERN = re.compile(
    r"\b(tv|television|nintendo|switch|laptop|zenbook|vivobook|macbook|"
    r"tablet|phone|protector|cable|mount|stand|arm|bag|case|hood|cover)\b",
    re.IGNORECASE,
)


def load_seen():
    if not os.path.exists(SEEN_FILE):
        return {}
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}

    now = time.time()
    # Prune expired timestamps (and clear legacy price-only test entries)
    return {
        k: v
        for k, v in raw.items()
        if isinstance(v, (int, float))
        and v > 1_000_000_000
        and (now - v) < (ERROR_COOLDOWN_SECONDS if k == "__last_error__" else COOLDOWN_SECONDS)
    }


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(seen, f, indent=2)


def send_ntfy(title, body, priority="urgent", tags="rotating_light,computer", click_url=None):
    headers = {
        "Title": title.encode("ascii", "ignore").decode(),
        "Priority": priority,
        "Tags": tags,
    }
    if click_url:
        headers["Click"] = click_url

    r = requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=body.encode("utf-8"),
        headers=headers,
        timeout=15,
    )
    print(f"ntfy HTTP {r.status_code} | {title}")


def check_live_stock(sku):
    params = {
        "accept": "application/vnd.bestbuy.simpleproduct.v1+json",
        "accept-language": "en-CA",
        "skus": sku,
    }
    try:
        r = requests.get(AVAIL_URL, params=params, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return True, f"Verify stock (API HTTP {r.status_code})"

        data = json.loads(r.content.decode("utf-8-sig"))
        avails = data.get("availabilities", [])
        if not avails:
            return True, "Verify stock on page"

        info = avails[0]
        ship = info.get("shipping", {}) or {}
        pickup = info.get("pickup", {}) or {}

        ship_ok = bool(ship.get("purchasable")) or ship.get("status") in ("InStock", "LowStock")
        pickup_ok = bool(pickup.get("purchasable")) or pickup.get("status") in ("InStock", "LowStock")

        if ship_ok and pickup_ok:
            return True, "In Stock (Online & Store)"
        if ship_ok:
            return True, "In Stock Online"
        if pickup_ok:
            return True, "In-Store Pickup Only"
        return False, "Out of Stock"
    except Exception as exc:
        print(f"Live stock check error for SKU {sku}: {exc}")
        return True, "Verify stock on page"


def fetch_all_products():
    all_products = []
    page = 1

    while page <= MAX_PAGES:
        params = {
            "query": "OLED monitor",
            "pageSize": 100,
            "page": page,
            "lang": "en-CA",
        }
        resp = requests.get(SEARCH_URL, params=params, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        batch = data.get("products", [])
        if not batch:
            break

        all_products.extend(batch)
        total_pages = int(data.get("totalPages") or 1)
        print(f"Fetched page {page}/{total_pages} ({len(batch)} items)")

        if page >= total_pages:
            break
        page += 1
        time.sleep(0.5)

    return all_products


def main():
    seen = load_seen()
    now = time.time()

    try:
        products = fetch_all_products()
    except Exception as exc:
        print(f"Fatal Best Buy API error: {exc}")
        if "__last_error__" not in seen:
            send_ntfy(
                title="OLED Sniper Error",
                body=f"Best Buy Canada request failed:\n{exc}",
                priority="low",
                tags="warning",
            )
            seen["__last_error__"] = now
            save_seen(seen)
        raise

    print(f"Scanning {len(products)} total products...")
    alerts_sent = 0

    for item in products:
        if item.get("isMarketplace", False):
            continue

        name = item.get("name", "")
        name_lower = name.lower()
        cat_lower = str(item.get("categoryName", "")).lower()

        if "oled" not in name_lower:
            continue
        if not any(w in name_lower for w in ("monitor", "display")) and "monitor" not in cat_lower:
            continue
        if EXCLUDE_PATTERN.search(name_lower):
            continue

        price = float(item.get("salePrice") or item.get("regularPrice") or 999999)
        if price <= 0 or price > MAX_PRICE_CAD:
            continue

        sku = str(item.get("sku", ""))
        deal_key = f"{sku}_{price:.2f}"
        if deal_key in seen:
            continue

        in_stock, stock_note = check_live_stock(sku)
        if not in_stock:
            print(f"Skipped (out of stock): {name} - ${price:.2f}")
            continue

        reg_price = float(item.get("regularPrice") or price)
        rel_url = item.get("productUrl", "")
        full_url = f"https://www.bestbuy.ca{rel_url}" if rel_url.startswith("/") else rel_url

        send_ntfy(
            title=f"OLED DEAL: ${price:.2f} CAD",
            body=f"{name}\nNow: ${price:.2f} CAD (Reg: ${reg_price:.2f})\nStatus: {stock_note}\n{full_url}",
            priority="urgent",
            tags="rotating_light,computer",
            click_url=full_url,
        )
        seen[deal_key] = now
        alerts_sent += 1

    print(f"Done. New alerts sent: {alerts_sent}")
    save_seen(seen)


if __name__ == "__main__":
    main()
