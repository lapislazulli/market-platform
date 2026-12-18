"""Creates the sales points (stores) with REAL coordinates."""
import re
import time
import urllib.parse

from common import Api, http

STORES = [  # (city, street used for geocoding)
    ("Paris", "Rue des Martyrs, 75009 Paris"), ("Paris", "Boulevard Barbès, 75018 Paris"), ("Paris", "Avenue du Maine, 75014 Paris"),
    ("Lyon", "Cours Lafayette, 69003 Lyon"), ("Lyon", "Rue de Marseille, 69007 Lyon"),
    ("Lille", "Rue Solférino, 59000 Lille"), ("Lille", "Rue Gambetta, 59800 Lille"),
    ("Marseille", "La Canebière, 13001 Marseille"), ("Marseille", "Rue de Rome, 13006 Marseille"),
    ("Bordeaux", "Cours du Médoc, 33300 Bordeaux"), ("Toulouse", "Rue d'Alsace Lorraine, 31000 Toulouse"),
    ("Nantes", "Rue Crébillon, 44000 Nantes"),
]


def geocode(query, attempts=3):
    url = "https://api-adresse.data.gouv.fr/search/?limit=1&q=" + urllib.parse.quote(query)
    for attempt in range(attempts):   # the public API sometimes answers empty or fails: try again before skipping a store
        status, body = http("GET", url)
        if status == 200 and (body or {}).get("features"):
            break
        time.sleep(1.5 * (attempt + 1))
    else:
        return None
    lon, lat = body["features"][0]["geometry"]["coordinates"]       # GeoJSON order is lon, lat
    return lat, lon, body["features"][0]["properties"]["label"]


def main():
    api = Api()
    created = skipped = 0
    for city, street in STORES:
        geo = geocode(street)
        if geo is None:
            print("  ! no coordinates for %r, skipped" % street)
            continue
        lat, lon, label = geo
        # name = the street the geocoder ACTUALLY matched, so a store never carries a name that disagrees with its position
        name = "Market %s - %s" % (city, re.sub(r"\s+\d{5}\s+.*$", "", label))
        status, body = api.call("POST", "/v1/warehouses", {"name": name, "city": city, "lat": round(lat, 5),
                                                          "lon": round(lon, 5), "capacity": 3000, "kind": "store"})
        if status == 201:
            created += 1
            print("  + %-42s %.4f, %.4f   (%s)" % (name, lat, lon, label))
        elif status == 409:
            skipped += 1
        else:
            print("  ! %s -> %s %s" % (name, status, body))
        time.sleep(0.15)                       # be polite with the public geocoder
    print("stores: %d created, %d already existed" % (created, skipped))


if __name__ == "__main__":
    main()
