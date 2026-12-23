import os, re, statistics as st, watch
tok = watch.ebay_token(os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"])
for kw in ("fujifilm x-e5", "fujifilm x-m5", "fujifilm x-t5"):
    items = [l for l in watch.ebay_search(tok, kw, "31388", 200, 4000) if watch.camera_match(l["title"], kw)]
    groups = {}
    for l in items:
        kit = re.search(r"\d\d ?-? ?\d*mm|\blens\b|\bkit\b|\bw/|\bwith\b|bundle|xf ?\d|xc ?\d", l["title"].lower())
        used = "used" in l["note"].lower()
        groups.setdefault(("used" if used else "new/open/refurb", "kit/lens" if kit else "body"), []).append(l)
    print(f"@@ {kw}: {len(items)} matched")
    for g, ls in sorted(groups.items()):
        ls.sort(key=lambda l: l["price"]); p = [l["price"] for l in ls]
        print(f"@@  {g[0]} {g[1]}: n={len(p)} min={p[0]:.0f} median={st.median(p):.0f} max={p[-1]:.0f}")
        for l in ls[:7]: print(f"@@      {l['price']:.0f} {l['note']} | {l['title']} {l['url'].split('?')[0]}")
