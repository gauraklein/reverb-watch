#!/usr/bin/env python3
"""Check your Reverb feed + eBay and push a phone alert (ntfy.sh) when a listing is at/below your max price.

Env:    REVERB_TOKEN, NTFY_TOPIC, optional EBAY_CLIENT_ID + EBAY_CLIENT_SECRET
Usage:  python3 watch.py            check feed, alert, update seen.json
        python3 watch.py --test     self-check
"""
import base64, json, os, sys, time, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
SEEN = HERE / "seen.json"           # listing id -> last price alerted at
PAGES = 3                           # 50 listings/page, newest first
# eBay results that are probably accessories or broken, not the instrument itself
EXCLUDE = ("for parts", "not working", "case", "cover", "decksaver", "power supply", "adapter",
           "stand", "bag", "manual", "knob", "faceplate", "overlay", "skin", "cable",
           "backpack", "strap", "enclosure", "pcb", "lcd", "screen", "replacement", "chassis",
           "keybed", "potentiometer", "simm", "drive reader", "gooseneck")


def load_thresholds(text):
    """'keyword = price' lines; '#' comments. Longest matching keyword wins."""
    out = {}
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if line:
            k, p = line.rsplit("=", 1)
            out[k.strip().lower()] = float(p)
    return out


def threshold_for(title, thresholds):
    t = " ".join(title.lower().split())  # collapse double spaces in titles
    hits = [k for k in thresholds if k in t]
    return thresholds[max(hits, key=len)] if hits else None


def api(path, token):
    req = urllib.request.Request("https://api.reverb.com/api/" + path, headers={
        "Authorization": f"Bearer {token}", "Accept-Version": "3.0", "Accept": "application/hal+json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def fetch_feed(token):
    out = []
    for page in range(1, PAGES + 1):
        batch = api(f"my/feed?per_page=50&page={page}", token).get("listings", [])
        out += batch
        if not batch:
            break
    return [{
        "id": str(l["id"]), "title": l["title"], "price": float(l["price"]["amount"]),
        "url": l["_links"]["web"]["href"],
        "note": " · ".join(filter(None, ["Reverb", l["condition"]["display_name"],
                                         (l.get("price_drop") or {}).get("display")])),
    } for l in out]


def ebay_token(client_id, secret):
    req = urllib.request.Request(
        "https://api.ebay.com/identity/v1/oauth2/token",
        data=b"grant_type=client_credentials&scope=https%3A%2F%2Fapi.ebay.com%2Foauth%2Fapi_scope",
        headers={"Authorization": "Basic " + base64.b64encode(f"{client_id}:{secret}".encode()).decode(),
                 "Content-Type": "application/x-www-form-urlencoded"})
    return json.load(urllib.request.urlopen(req, timeout=30))["access_token"]


def is_accessory(title, kw):
    """'Mic for MS1 microSAMPLER', 'pedal for the SP-404': 'for' before the keyword = accessory."""
    t = " ".join(title.lower().split())
    return any(w in t for w in EXCLUDE) or " for " in t[:max(t.find(kw), 0)]


def fetch_ebay(token, thresholds):
    """One search per keyword: US buy-it-now listings between 60% and 100% of your max."""
    out = {}
    for kw, limit in thresholds.items():
        # ponytail: 60% price floor + EXCLUDE words to skip accessories; tune if junk or misses show up
        q = urllib.parse.urlencode({
            "q": kw, "category_ids": "619", "sort": "newlyListed", "limit": "50",
            "filter": f"price:[{limit * 0.6:.0f}..{limit:.0f}],priceCurrency:USD,"
                      "buyingOptions:{FIXED_PRICE|BEST_OFFER},deliveryCountry:US"})
        req = urllib.request.Request(
            "https://api.ebay.com/buy/browse/v1/item_summary/search?" + q,
            headers={"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
        for i in json.load(urllib.request.urlopen(req, timeout=30)).get("itemSummaries", []):
            if is_accessory(i["title"], kw) or "for parts" in i.get("condition", "").lower():
                continue
            out[i["itemId"]] = {
                "id": "ebay:" + i["itemId"], "title": i["title"], "price": float(i["price"]["value"]),
                "url": i["itemWebUrl"], "note": " · ".join(filter(None, ["eBay", i.get("condition")])),
            }
    return list(out.values())


def deals(listings, thresholds, seen):
    for l in listings:
        limit = threshold_for(l["title"], thresholds)
        price, lid = l["price"], l["id"]
        # alert once per listing, again only if it drops further
        if limit is not None and price <= limit and price < seen.get(lid, float("inf")):
            seen[lid] = price
            yield l, price, limit


def notify(topic, l, price, limit):
    body = f"${price:,.2f} (your max ${limit:,.0f}) · {l['note']}"
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode(), headers={
        "Title": l["title"][:100].encode("ascii", "ignore").decode(),
        "Click": l["url"],
        "Tags": "moneybag",
    })
    urllib.request.urlopen(req, timeout=30)
    print("ALERT", l["title"], body)


def main():
    token, topic = os.environ.get("REVERB_TOKEN"), os.environ.get("NTFY_TOPIC")
    if not (token and topic):
        sys.exit("set REVERB_TOKEN and NTFY_TOPIC")
    thresholds = load_thresholds((HERE / "thresholds.txt").read_text())
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    feed = fetch_feed(token)
    print(f"{len(thresholds)} thresholds, {len(seen)} already alerted, {len(feed)} listings in Reverb feed")

    ebay_id, ebay_secret = os.environ.get("EBAY_CLIENT_ID"), os.environ.get("EBAY_CLIENT_SECRET")
    # ponytail: eBay every other 15-min slot = ~3k calls/day, under eBay's 5k/day default limit
    if ebay_id and ebay_secret and int(time.time() // 900) % 2 == 0:
        try:
            found = fetch_ebay(ebay_token(ebay_id, ebay_secret), thresholds)
            print(f"{len(found)} eBay listings in your price ranges")
            feed += found
        except Exception as e:  # don't let an eBay outage block Reverb alerts
            print(f"::warning::eBay check failed: {e}")
    else:
        print("eBay: skipped this round")

    rows = [(l["price"], threshold_for(l["title"], thresholds), l) for l in feed]
    matched = sorted((r for r in rows if r[1] is not None), key=lambda r: r[0] / r[1])
    print(f"\n{len(matched)} matched a threshold, {len(rows) - len(matched)} didn't. Closest to your max:")
    for price, limit, l in matched[:15]:
        print(f"  {price:>8,.0f} / {limit:>6,.0f}  ({price / limit:4.0%})  {l['title'][:60]}")
    unmatched = [l["title"][:60] for p, lim, l in rows if lim is None]
    if unmatched:
        print("\nNo threshold for:", *unmatched[:10], sep="\n  ")

    alerts = 0
    for l, price, limit in deals(feed, thresholds, seen):
        notify(topic, l, price, limit)
        alerts += 1
    print(f"\n{alerts} alert(s) sent")
    SEEN.write_text(json.dumps(seen, indent=0, sort_keys=True))


def test():
    th = load_thresholds("# c\ndigitone = 400\ndigitone ii = 800  # specific\n")
    assert th == {"digitone": 400, "digitone ii": 800}
    assert threshold_for("Elektron Digitone II black", th) == 800
    assert threshold_for("Moog Grandmother", th) is None
    mk = lambda i, t, p: {"id": i, "title": t, "price": p}
    seen = {}
    feed = [mk(1, "Digitone", 390), mk(2, "Digitone", 450), mk(3, "Digitone II", 700), mk(4, "Moog", 1)]
    assert [l["id"] for l, *_ in deals(feed, th, seen)] == [1, 3]
    assert list(deals(feed, th, seen)) == []                                  # no repeats
    assert [l["id"] for l, *_ in deals([mk(1, "Digitone", 380)], th, seen)] == [1]  # dropped further
    assert is_accessory("Korg Vocoder Condenser Microphone for MS1 microSAMPLER, R3", "microsampler")
    assert is_accessory("Romagnetics FS-404 - Midi pedal for the Roland SP-404 MK2", "sp-404")
    assert is_accessory("Decksaver cover Moog Grandmother", "moog grandmother")
    assert not is_accessory("Ableton Push 3 Controller", "push 3")
    assert not is_accessory("dbx 286s Mic Preamp Processor", "dbx 286s")
    assert not is_accessory("Roland SP-404 sampler, great for beats", "sp-404")  # 'for' after keyword is fine
    print("ok")


if __name__ == "__main__":
    test() if "--test" in sys.argv else main()
