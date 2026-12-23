import json, os, urllib.parse, urllib.request, watch
tok = watch.ebay_token(os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"])
for cat in ("625", "31388"):
    for q in ("fujifilm x-t1", "x-t1"):
        qs = urllib.parse.urlencode({"q": q, "category_ids": cat, "limit": "200", "sort": "price",
            "filter": "price:[60..300],priceCurrency:USD,buyingOptions:{FIXED_PRICE|BEST_OFFER},deliveryCountry:US"})
        r = urllib.request.Request("https://api.ebay.com/buy/browse/v1/item_summary/search?" + qs,
            headers={"Authorization": f"Bearer {tok}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
        d = json.load(urllib.request.urlopen(r, timeout=30))
        items = d.get("itemSummaries", [])
        print(f"@@ cat={cat} q={q!r} total={d.get('total')} got={len(items)}")
        for i in items:
            c = i.get("categories", [{}])[0]
            print(f"@@  {float(i['price']['value']):>7.2f} [{c.get('categoryName')} {c.get('categoryId')}] {i.get('condition')} | {i['title']}")
