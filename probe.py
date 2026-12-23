import os, statistics as st, watch
tok = watch.ebay_token(os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"])
for kw in ("xf 18-55mm", "xf 16-80mm", "xf 16-55mm", "xf 10-24mm", "xf 55-200mm", "xf 70-300mm", "xf 23mm f/2", "xf 23mm f/1.4", "xf 27mm f/2.8",
           "xf 35mm f/2", "xf 35mm f/1.4", "xf 56mm f/1.2", "xf 90mm f/2", "sigma 18-50mm fujifilm", "sigma 56mm fujifilm", "viltrox 75mm fujifilm", "viltrox 27mm fujifilm"):
    raw = [l for l in watch.ebay_search(tok, kw, "3323", 80, 2500)]
    ls = sorted((l for l in raw if watch.camera_match(l["title"], kw)), key=lambda l: l["price"])
    used = [l["price"] for l in ls if "Used" in l["note"]]; new = [l["price"] for l in ls if "Used" not in l["note"]]
    f = lambda p: f"n={len(p)} min={p[0]:.0f} q1={p[len(p)//4]:.0f} med={st.median(p):.0f}" if p else "none"
    print(f"@@ {kw}: raw={len(raw)} | used {f(used)} | other {f(new)}")
    for l in ls[:3]: print(f"@@      {l['price']:.0f} {l['note']} | {l['title']}")
