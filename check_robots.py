"""Run: python check_robots.py  -- shows what each site's robots.txt says and why URLs are allowed/blocked."""
import requests
from rei.fetch import PoliteFetcher, USER_AGENT

SITES = {
    "https://www.gharghaderi.com": ["/house-for-sale/kathmandu/", "/land-for-sale/kathmandu/",
                                    "/house/3902-House-for-sale-in-Gothatar-Height/"],
    "https://99aana.com": ["/buy-sell-or-rent-land-house-flat-or-any-real-estate-in-nepal/",
                           "/property/land-for-sale-at-chhampi-lalitpur/"],
}
f = PoliteFetcher()
for host, paths in SITES.items():
    print("=" * 70, "\n", host)
    for ua_name, ua in [("our bot UA", USER_AGENT),
                        ("browser-like UA (viewing only, for comparison)", "Mozilla/5.0")]:
        try:
            r = requests.get(host + "/robots.txt", headers={"User-Agent": ua}, timeout=20)
            print(f"robots.txt with {ua_name}: HTTP {r.status_code}")
            if ua_name == "our bot UA" and r.status_code == 200:
                print("---- robots.txt ----"); print(r.text[:3000]); print("---- end ----")
        except Exception as e:
            print(f"robots.txt with {ua_name}: error {e}")
    for p in paths:
        ok, why = f.check(host + p)
        print(f"{'ALLOWED' if ok else 'BLOCKED':8} {p}  ->  {why}")
