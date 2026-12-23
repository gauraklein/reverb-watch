import os, statistics as st, watch
KWS = """sigma 50-120mm|sigma 50-150mm|sigma 50-100mm|fujifilm xf 50-140mm f/2.8|sigma 10-18mm fujifilm|fujifilm xf 8-16mm|fujifilm xf 16mm f/1.4|fujifilm xf 14mm f/2.8|rokinon 12mm fujifilm|samyang 12mm fujifilm|sigma 16mm f/1.4 fujifilm|fujifilm xf 18mm f/1.4|viltrox 13mm fujifilm|sigma 12mm fujifilm|sigma 18-50mm fujifilm|tamron 17-70mm fujifilm|fujifilm xf 16-55mm f/2.8|tamron 11-20mm fujifilm|sigma 17-40mm fujifilm""".split("|")
tok = watch.ebay_token(os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"])
for kw in KWS:
    raw = [l for l in watch.ebay_search(tok, kw, "3323", 80, 2500)]
    ls = sorted((l for l in raw if watch.camera_match(l["title"], kw)), key=lambda l: l["price"])
    used = [l["price"] for l in ls if "Used" in l["note"]]; new = [l["price"] for l in ls if "Used" not in l["note"]]
    f = lambda p: f"n={len(p)} min={p[0]:.0f} q1={p[len(p)//4]:.0f} med={st.median(p):.0f}" if p else "none"
    print(f"@@ {kw}: raw={len(raw)} | used {f(used)} | other {f(new)}")
    for l in ls[:6]: print(f"@@      {l['price']:.0f} {l['note']} | {l['title']}")
