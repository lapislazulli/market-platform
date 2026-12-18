"""Clean product photos from Spoonacular (studio shots, no hands), saved to web/img/sp/<keyword>.jpg and listed in web/img/map.json
(barcode -> file). One search per product TYPE (yaourt, pain, jambon...), not per product: the free plan allows ~50 searches a day.
Progress is kept in web/img/sp/cache.json, so run it again tomorrow to finish.
Key: SPOONACULAR_API_KEY in .env (never in the web code).      python3 loaders/spoonacular_images.py"""
import json
import os
import re
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter
from common import Api, read_env, UA
ROOT = os.path.join(os.path.dirname(__file__), "..", "web", "img")
OUT = os.path.join(ROOT, "sp")
# French words found in product names -> English search term. Longest match wins.
WORDS = {
    "yaourt": "yogurt", "yogourt": "yogurt", "yogurt": "yogurt", "skyr": "yogurt", "kefir": "yogurt", "danone": "yogurt", "activia": "yogurt",
    "lait": "milk", "fromage": "cheese", "camembert": "camembert", "brie": "brie", "emmental": "swiss cheese", "mozzarella": "mozzarella", "chevre": "goat cheese",
    "beurre": "butter", "creme": "cream", "oeuf": "eggs", "dessert": "pudding", "mousse": "chocolate mousse", "flan": "pudding", "fromage blanc": "cottage cheese",
    "baguette": "baguette", "pain": "bread", "croissant": "croissant", "brioche": "brioche", "biscuit": "cookies", "gateau": "cake", "cake": "cake", "tarte": "pie", "cookie": "cookies",
    "jambon": "ham", "saucisson": "salami", "saucisse": "sausage", "lardons": "bacon", "bacon": "bacon", "pate": "pate", "rillettes": "pate", "poulet": "chicken breast", "dinde": "turkey", "chorizo": "chorizo",
    "pizza": "pizza", "lasagne": "lasagna", "quiche": "quiche", "soupe": "soup", "salade": "lettuce", "spaghetti": "spaghetti", "pates": "pasta", "riz": "rice", "burger": "hamburger", "sandwich": "sandwich", "taboule": "couscous",
    "glace": "ice cream", "frites": "french fries", "saumon": "salmon", "poisson": "fish fillet", "legumes": "mixed vegetables", "epinards": "spinach", "petits pois": "peas",
    "eau": "water", "jus": "juice", "cola": "cola", "the": "tea", "cafe": "coffee", "biere": "beer", "vin": "wine", "limonade": "lemonade", "sirop": "syrup", "soda": "soda",
    "pomme de terre": "potato", "pomme": "apple", "banane": "banana", "orange": "orange", "tomate": "tomato", "carotte": "carrot", "citron": "lemon", "fraise": "strawberry",
    "poire": "pear", "courgette": "zucchini", "oignon": "onion", "avocat": "avocado", "raisin": "grapes", "champignon": "mushrooms", "concombre": "cucumber", "poivron": "bell pepper",
}
DEFAULT = {"Produits laitiers": "milk", "Boulangerie": "bread", "Charcuterie": "ham", "Plats préparés": "lasagna", "Surgelés": "mixed vegetables",
           "Boissons": "juice", "Fruits et légumes": "mixed vegetables"}
# one photo per category, used for the category tiles and for products that have no photo of their own
CATEGORY_KW = {"Produits laitiers": "milk", "Boulangerie": "bread", "Charcuterie": "ham", "Plats préparés": "lasagna", "Surgelés": "french fries",
               "Boissons": "juice", "Fruits et légumes": "tomato", "Audio": "", "Chaussures": "", "Accessoires": "", "Bagagerie": "", "Wearable": ""}
def norm(s):
    return re.sub(r"[^a-z0-9 ]+", " ", unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode())
def keyword(name, category):
    n = " " + norm(name) + " "
    for w in sorted(WORDS, key=len, reverse=True):
        if " " + w + " " in n or " " + w + "s " in n:
            return WORDS[w]
    return DEFAULT.get(category)
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20)
def main():
    key = read_env("SPOONACULAR_API_KEY")
    if not key:
        raise SystemExit("Add SPOONACULAR_API_KEY=... to .env")
    os.makedirs(OUT, exist_ok=True)
    cpath = os.path.join(OUT, "cache.json")
    cache = json.load(open(cpath)) if os.path.exists(cpath) else {}      # keyword -> image file name, or "" when nothing found
    _, res = Api().graphql("{ products(includeArchived: true, limit: 500) { name category attributes } }")
    items = [(p["attributes"]["barcode"], keyword(p["name"], p["category"])) for p in res["data"]["products"]
             if (p["attributes"] or {}).get("barcode")]
    counts = Counter(k for _, k in items if k)
    for kw in CATEGORY_KW.values():
        if kw:
            counts[kw] += 0
    counts = Counter({k: v for k, v in counts.items()}); order = [k for k, _ in counts.most_common()]
    for kw in order:
        n = counts[kw]
        if kw in cache:
            continue
        try:
            r = get("https://api.spoonacular.com/food/ingredients/search?" + urllib.parse.urlencode({"query": kw, "number": 1, "apiKey": key}))
            left = float(r.headers.get("X-Api-Quota-Left", 1))
            hits = json.loads(r.read())["results"]
        except Exception as e:
            print("stop:", e)
            break
        cache[kw] = ""
        if hits:
            fn = re.sub(r"[^a-z0-9]+", "-", kw) + os.path.splitext(hits[0]["image"])[1]
            try:
                open(os.path.join(OUT, fn), "wb").write(get("https://img.spoonacular.com/ingredients_500x500/" + hits[0]["image"]).read())
                cache[kw] = fn
            except Exception as e:
                print("  image failed:", kw, e)
        print("%-18s %3d products -> %s (quota left %.0f)" % (kw, n, cache[kw] or "nothing", left))
        json.dump(cache, open(cpath, "w"))
        if left < 2:
            print("daily quota used up: run again tomorrow")
            break
    mp = {code: "sp/" + cache[k] for code, k in items if k and cache.get(k)}
    json.dump(mp, open(os.path.join(ROOT, "map.json"), "w"))
    off = os.path.join(ROOT, "off", "official.json")          # producer photos from Open Food Facts win over generic ones
    if os.path.exists(off):
        mp.update(json.load(open(off)))
    mp.update({"category:" + c: "sp/" + cache[k] for c, k in CATEGORY_KW.items() if k and cache.get(k)})
    json.dump(mp, open(os.path.join(ROOT, "map.json"), "w"))
    todo = len([k for k in counts if k not in cache])
    print("%d products have a photo, %d product types still to search" % (len(mp), todo))
if __name__ == "__main__":
    main()
