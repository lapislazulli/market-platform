"""Downloads the product photos from Open Food Facts into web/img/<barcode>.jpg, so the shop works without that server.
Safe to run again: images already on disk are skipped.      python3 loaders/cache_images.py"""
import json
import os
import time
import urllib.request

from common import Api

OUT = os.path.join(os.path.dirname(__file__), "..", "web", "img")


def main():
    os.makedirs(OUT, exist_ok=True)
    _, res = Api().graphql("{ products(includeArchived: true, limit: 500) { attributes } }")
    todo = [(a["barcode"], a["image_url"]) for a in (p["attributes"] or {} for p in res["data"]["products"]) if a.get("barcode") and a.get("image_url")]
    done = skipped = failed = 0
    for code, url in todo:
        path = os.path.join(OUT, code + ".jpg")
        if os.path.exists(path) and os.path.getsize(path) > 0:
            skipped += 1
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MarketStudentProject/1.0 (anonymous@example.com)"})
            data = urllib.request.urlopen(req, timeout=6).read()
            open(path, "wb").write(data)
            done += 1
        except Exception as e:
            failed += 1
            if failed <= 3:
                print("  ! %s: %s" % (code, e))
            if failed >= 5 and done == 0:
                print("  the image server does not answer, stopping. Run this script again later.")
                break
        time.sleep(0.1)
    have = sorted(f[:-4] for f in os.listdir(OUT) if f.endswith(".jpg") and os.path.getsize(os.path.join(OUT, f)) > 0)
    json.dump(have, open(os.path.join(OUT, "index.json"), "w"))     # the web app only asks for these
    print("images: %d downloaded, %d already there, %d failed (re-run later for those)" % (done, skipped, failed))


if __name__ == "__main__":
    main()
