#!/usr/bin/env python3
"""Check your Reverb feed + eBay and push a phone alert (ntfy.sh) when a listing is at/below your max price.

Env:    REVERB_TOKEN, NTFY_TOPIC, optional EBAY_CLIENT_ID + EBAY_CLIENT_SECRET
Usage:  python3 watch.py            check feed, alert, update seen.json
        python3 watch.py --dry-run  check everything now, print alerts instead of sending, save nothing
        python3 watch.py --test     self-check
"""
import base64, json, os, re, sys, time, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
SEEN = HERE / "seen.json"           # listing id -> last price alerted at
PAGES = 3                           # 50 listings/page, newest first
# eBay results that are probably accessories or broken, not the instrument itself
EXCLUDE = ("for parts", "not working", "case", "cover", "decksaver", "power supply", "adapter",
           "stand", "bag", "manual", "knob", "faceplate", "overlay", "skin", "cable",
           "backpack", "strap", "enclosure", "pcb", "lcd", "screen", "replacement", "chassis",
           "keybed", "potentiometer", "simm", "drive reader", "gooseneck")
CAMERA_CATEGORIES = {"digital": "31388", "film": "15230", "lens": "3323"}  # cameras.txt sections -> eBay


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


def ebay_search(token, kw, category, low, high):
    q = urllib.parse.urlencode({
        "q": kw, "category_ids": category, "sort": "newlyListed", "limit": "200",
        "filter": f"price:[{low:.0f}..{high:.0f}],priceCurrency:USD,"
                  "buyingOptions:{FIXED_PRICE|BEST_OFFER},deliveryCountry:US"})
    req = urllib.request.Request(
        "https://api.ebay.com/buy/browse/v1/item_summary/search?" + q,
        headers={"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    return [{
        "id": "ebay:" + i["itemId"], "title": i["title"], "price": float(i["price"]["value"]),
        "url": i["itemWebUrl"], "note": " · ".join(filter(None, ["eBay", i.get("condition")])),
    } for i in json.load(urllib.request.urlopen(req, timeout=30)).get("itemSummaries", [])
        if "price" in i and "for parts" not in i.get("condition", "").lower()]  # some come back priceless


def fetch_ebay(token, thresholds):
    """One search per keyword: US buy-it-now listings between 60% and 100% of your max."""
    out = {}
    for kw, limit in thresholds.items():
        # ponytail: 60% price floor + EXCLUDE words to skip accessories; tune if junk or misses show up
        out.update((l["id"], l) for l in ebay_search(token, kw, "619", limit * 0.6, limit)
                   if not is_accessory(l["title"], kw))
    return list(out.values())


def words(text):
    """'X-T1' = 'XT1' = 'X T1'; '50mm f/1.4' = '50/1.4'."""
    text = re.sub(r"(?<=mm)(?=f)|(?<=\bx[fc])(?=\d)", " ", text.lower())  # 'XF35mmF1.4' -> 'xf 35mm f1.4'
    w = [re.sub(r"^f(?=\d)|(?<=\d)mm$", "", x.strip(".")) for x in
         re.findall(r"[a-z0-9.]+", text.lower().replace("fujifilm", "fuji").replace("-", ""))]
    w = [re.sub(r"^(\d+)\.0$", r"\1", x) for x in w]  # f/2.0 = f/2
    return set(w) | {a + b for a, b in zip(w, w[1:])}


def camera_match(title, kw):
    want = {x for part in kw.split() for x in [re.sub(r"^f/?(?=\d)|(?<=\d)mm$", "", part.replace("fujifilm", "fuji").replace("-", "").removesuffix(".0"))]}
    t = title.lower()
    broken = re.search(r"\b(untested|for parts|not working|broken|faulty|as[- ]is|box only|empty box|teleconverter|housing)\b", t)
    hazy = re.search(r"\b(fungus|haze)\b", t) and not re.search(r"\bno\b|\bfree\b", t)
    # 'Hand Grip for Fujifilm X-M5': 'for' before the brand = accessory
    accessory = bool(re.search(r" (for|fr) ", t[:max(t.find(kw.split()[0].replace("fujifilm", "fuji")), 0)]))
    model = kw.split()[-1]
    if not model.startswith("fuji"):  # 'Case for X100F'; but 'Sigma 16mm for Fujifilm' is a lens
        accessory |= bool(re.search(r"\bfor (the )?(fuji(film)? )?" + re.escape(model).replace(r"\-", "[- ]?") + r"\b", t))
    accessory |= "grip" in t and not re.search(r"\b(body|camera)\b|\dmp\b", t)  # a body sold with a grip is fine
    return want <= words(title) and not broken and not hazy and not accessory


def fetch_cameras(token, text):
    """eBay's own categories weed out most accessories, so the floor is only 20%. Each hit carries its limit."""
    out = {}
    for section in re.split(r"^\[", text, flags=re.M)[1:]:
        name, body = section.split("]", 1)
        for kw, limit in load_thresholds(body).items():
            for l in ebay_search(token, kw, CAMERA_CATEGORIES[name], limit * 0.2, limit):
                if camera_match(l["title"], kw):
                    out[l["id"]] = {**l, "limit": limit}
    return list(out.values())


def limit_of(l, thresholds):
    return l["limit"] if "limit" in l else threshold_for(l["title"], thresholds)


def deals(listings, thresholds, seen):
    for l in listings:
        limit = limit_of(l, thresholds)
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


def main(dry=False):
    token, topic = os.environ.get("REVERB_TOKEN"), os.environ.get("NTFY_TOPIC")
    if not (token and (topic or dry)):
        sys.exit("set REVERB_TOKEN and NTFY_TOPIC")
    thresholds = load_thresholds((HERE / "thresholds.txt").read_text())
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    feed = fetch_feed(token)
    print(f"{len(thresholds)} thresholds, {len(seen)} already alerted, {len(feed)} listings in Reverb feed")

    ebay_id, ebay_secret = os.environ.get("EBAY_CLIENT_ID"), os.environ.get("EBAY_CLIENT_SECRET")
    # ponytail: eBay once an hour = 24 calls/day per keyword; ~200 keywords fit eBay's 5k/day default limit
    if ebay_id and ebay_secret and (dry or int(time.time() // 900) % 4 == 0):
        try:  # don't let an eBay outage block Reverb alerts
            etoken = ebay_token(ebay_id, ebay_secret)
            found = fetch_ebay(etoken, thresholds)
            print(f"{len(found)} eBay listings in your price ranges")
            feed += found
            cams = fetch_cameras(etoken, (HERE / "cameras.txt").read_text())
            print(f"{len(cams)} eBay cameras/lenses at or under your max")
            feed += cams
        except Exception as e:
            print(f"::warning::eBay check failed: {e!r}")
    else:
        print("eBay: skipped this round (runs hourly)")

    rows = [(l["price"], limit_of(l, thresholds), l) for l in feed]
    matched = sorted((r for r in rows if r[1] is not None), key=lambda r: r[0] / r[1])
    print(f"\n{len(matched)} matched a threshold, {len(rows) - len(matched)} didn't. Closest to your max:")
    for price, limit, l in matched[:15]:
        print(f"  {price:>8,.0f} / {limit:>6,.0f}  ({price / limit:4.0%})  {l['title'][:60]}")
    unmatched = [l["title"][:60] for p, lim, l in rows if lim is None]
    if unmatched:
        print("\nNo threshold for:", *unmatched[:10], sep="\n  ")

    alerts = 0
    for l, price, limit in deals(feed, thresholds, seen):
        if dry:
            print(f"WOULD ALERT ${price:,.2f} (max ${limit:,.0f}) · {l['note']} · {l['title']} {l['url'].split('?')[0]}")
        else:
            notify(topic, l, price, limit)
            time.sleep(5)  # sent in the same second, phones may show only one
        alerts += 1
    print(f"\n{alerts} alert(s) {'found, none sent (dry run)' if dry else 'sent'}")
    if dry:
        return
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
    for t in ("Fujifilm X-T1 16MP Body", "Fuji XT1 Black", "FUJI X T1 body", "Fuji Body X-T1/Grip"):
        assert camera_match(t, "x-t1"), t
    for t in ("Fujifilm X-T10 Body", "Fujifilm X-T100", "Fujifilm X-T1 UNTESTED", "Fuji X-T1 for parts", "Fujifilm X-T1 BOX ONLY"):
        assert not camera_match(t, "x-t1"), t
    assert camera_match("Fuji XT1 body", "fujifilm x-t1") and camera_match("Fujifilm X-T1", "fuji x-t1")
    assert not camera_match("JJC Metal L-Bracket Hand Grip for Fujifilm X-M5 XM5 Camera", "fujifilm x-m5")
    assert not camera_match("Fully Functional FUJIFILM VPB XH1 Vertical Power Booster Grip for X H1 Tested", "fujifilm x-h1")
    assert not camera_match("Fujifilm X-T4 VG-XT4 Vertical Battery Grip", "fujifilm x-t4")
    assert camera_match("Fujifilm X-T4 26.1 MP Mirrorless Camera - Black Body w/VG-XT4 Battery Grip", "fujifilm x-t4")
    assert camera_match("Sigma 16mm f/1.4 DC DN Lens for Fujifilm X Mount", "sigma 16mm f/1.4 fujifilm")
    assert not camera_match("TTArtisan 27mm F2.8 AF APS-C Lens Fr Fujifilm XF Mount XA7 XT30 XE4", "fujifilm x-e4")
    assert not camera_match("Canon EOS Rebel XT1", "fujifilm x-t1")  # sellers mistype XTi
    for t in ("Nikon Nikkor 50mm f/1.4 AI", "Nikkor 50/1.4", "Nikkor 1:1.4 50mm No Fungus/Haze", "Nikkor 50mm F1.4"):
        assert camera_match(t, "nikkor 50mm f/1.4"), t
    for t in ("FUJINON XF35mmF1.4 R", "Fujifilm XF 35mm f/1.4 R Lens", "Fuji XF 35mm F1.4"):
        assert camera_match(t, "xf 35mm f/1.4"), t
    assert not camera_match("Fujifilm XF35mmF2 R WR", "xf 35mm f/1.4")
    for t in ("Rokinon 12mm f/2 NCS Fujifilm X", "Rokinon 12mm F2.0 Fuji X"):
        assert camera_match(t, "rokinon 12mm f/2.0 fujifilm") and camera_match(t, "rokinon 12mm f/2 fujifilm"), t
    assert not camera_match("Rokinon 12mm f/7.4 Fisheye Fujifilm X", "rokinon 12mm f/2 fujifilm")
    assert not camera_match("Fujifilm XF1.4X TC WR Teleconverter for Fujinon XF50-140mm F2.8", "fujifilm xf 50-140mm f/2.8")
    assert camera_match("Fujifilm XF18-55mmF2.8-4 R LM OIS", "xf 18-55mm")
    assert not camera_match("Nikkor 50mm f/1.8", "nikkor 50mm 1.4")
    assert not camera_match("Nikkor 50mm f/1.4 with haze", "nikkor 50mm 1.4")
    print("ok")


if __name__ == "__main__":
    test() if "--test" in sys.argv else main(dry="--dry-run" in sys.argv)
