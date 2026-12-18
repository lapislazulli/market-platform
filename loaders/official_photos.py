"""Official product photos from Open Food Facts: only front images uploaded by the PRODUCER (uploader "org-<brand>"),
never photos taken by app users or contributors. Saved to web/img/off/<barcode>.jpg and listed in web/img/off/official.json;
loaders/spoonacular_images.py layers that over its generic photos.      python3 loaders/official_photos.py"""
import json
import os
import time
import urllib.request
from common import Api, UA
ROOT = os.path.join(os.path.dirname(__file__), "..", "web", "img")
OUT = os.path.join(ROOT, "off")
def get(url, retries=4):
    for t in range(retries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=25).read()
        except Exception as e:
            if t == retries - 1:
                raise
            time.sleep(2 * (t + 1))
def folder(code):
    code = code.zfill(13) if len(code) > 8 else code
    return code if len(code) <= 8 else "/".join([code[:3], code[3:6], code[6:9], code[9:]])
def official_front(product):
    """(image key, revision) of the selected front image if its uploader is a producer organisation, else None."""
    imgs = product.get("images") or {}
    for key in sorted((k for k in imgs if k.startswith("front")), key=lambda k: (k != "front_fr", k)):
        sel = imgs[key] or {}
        up = (imgs.get(str(sel.get("imgid"))) or {}).get("uploader") or ""
        if up.startswith("org-") and sel.get("rev"):
            return key, sel["rev"]
    return None
def main():
    os.makedirs(OUT, exist_ok=True)
    mpath = os.path.join(OUT, "meta.json")
    meta = json.load(open(mpath)) if os.path.exists(mpath) else {}      # barcode -> [key, rev] or [] (no official photo)
    _, res = Api().graphql("{ products(limit: 500) { attributes } }")
    codes = sorted({p["attributes"]["barcode"] for p in res["data"]["products"] if (p["attributes"] or {}).get("barcode")})
    for code in codes:
        if code in meta:
            continue
        try:
            prod = json.loads(get("https://world.openfoodfacts.org/api/v2/product/%s?fields=code,images" % code)).get("product", {})
        except Exception as e:
            print("  ! %s: %s (run again later)" % (code, e))
            continue
        off = official_front(prod)
        meta[code] = list(off) if off else []
        json.dump(meta, open(mpath, "w"))
    out = {}
    for code, v in meta.items():
        dest = os.path.join(OUT, code + ".jpg")
        if v and not (os.path.exists(dest) and os.path.getsize(dest) > 0):
            try:
                open(dest, "wb").write(get("https://images.openfoodfacts.org/images/products/%s/%s.%s.400.jpg" % (folder(code), v[0], v[1])))
            except Exception as e:
                print("  ! image %s: %s" % (code, e))
                continue
        if v and os.path.exists(dest):
            out[code] = "off/%s.jpg" % code
    json.dump(out, open(os.path.join(OUT, "official.json"), "w"))
    print("%d of %d products have an official producer photo (%d checked)" % (len(out), len(codes), len(meta)))
if __name__ == "__main__":
    main()
