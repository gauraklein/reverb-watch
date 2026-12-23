import os, re, statistics as st, watch
tok = watch.ebay_token(os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"])
KWS = ["x-pro1"]
for m in KWS:
    kw = "fujifilm " + m
    raw = watch.ebay_search(tok, kw, "31388", 50, 2500)
    ls = sorted((l for l in raw if watch.camera_match(l["title"], kw)), key=lambda l: l["price"])
    if m == "x-t30":  # the II is a different, pricier camera
        ls = [l for l in ls if not re.search(r"\b(ii|mark ?2|mk ?2)\b", l["title"].lower())]
    ls = [l for l in ls if l["note"] not in ("eBay · New", "eBay · Brand New")]
    kit = lambda t: re.search(r"\d ?mm|\bkit\b|\blens", t.lower()) and "body only" not in t.lower()
    body = [l for l in ls if not kit(l["title"])]
    p, k = [l["price"] for l in body], [l["price"] for l in ls if kit(l["title"])]
    f = lambda p: f"n={len(p)} min={p[0]:.0f} q1={p[len(p)//4]:.0f} med={st.median(p):.0f}" if p else "none"
    print(f"@@ {m}: raw={len(raw)} | body {f(p)} | kit {f(k)}")
    for l in body[:12]: print(f"@@      {l['price']:.0f} {l['note']} | {l['title']}")
