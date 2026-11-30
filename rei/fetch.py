"""Polite fetcher: honours robots.txt, rate-limits, retries with backoff.

robots.txt is read with the SAME User-Agent we crawl with, and the reason for any
refusal is printed, so a blocked robots.txt (HTTP 403) is not mistaken for a real
"Disallow" rule.
"""
import time
import urllib.robotparser
from urllib.parse import urlparse

import requests

USER_AGENT = "real-estate-intel-portfolio-bot/0.1 (personal learning project)"


class PoliteFetcher:
    def __init__(self, delay=2.0, retries=3, timeout=20):
        self.delay, self.retries, self.timeout = delay, retries, timeout
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._robots, self._last = {}, 0.0

    def _load_robots(self, host):
        """Return (parser_or_None, state). state in ok / missing / blocked / unreachable."""
        try:
            r = self.session.get(host + "/robots.txt", timeout=self.timeout)
        except requests.RequestException as e:
            return None, f"unreachable ({e.__class__.__name__})"
        if r.status_code == 200:
            rp = urllib.robotparser.RobotFileParser()
            rp.parse(r.text.splitlines())
            return rp, "ok"
        if r.status_code in (404, 410):
            return None, "missing"                     # no robots.txt = no restrictions
        return None, f"blocked (HTTP {r.status_code})"

    def check(self, url):
        """Return (allowed, reason)."""
        host = "{0.scheme}://{0.netloc}".format(urlparse(url))
        if host not in self._robots:
            self._robots[host] = self._load_robots(host)
            rp, state = self._robots[host]
            if rp and rp.crawl_delay(USER_AGENT):
                self.delay = max(self.delay, float(rp.crawl_delay(USER_AGENT)))
        rp, state = self._robots[host]
        if state == "ok":
            ok = rp.can_fetch(USER_AGENT, url)
            return ok, "allowed by robots.txt" if ok else "disallowed by a rule in robots.txt"
        if state == "missing":
            return True, "no robots.txt"
        # Could not read robots.txt: do not guess. Be conservative and say why.
        return False, f"robots.txt could not be read: {state}"

    def get(self, url):
        """Return HTML text, or None if not allowed / failed."""
        ok, reason = self.check(url)
        if not ok:
            print(f"[robots] skipping {url}\n         reason: {reason}")
            return None
        for attempt in range(1, self.retries + 1):
            wait = self.delay - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            try:
                r = self.session.get(url, timeout=self.timeout)
                if r.status_code == 200:
                    return r.text
                if r.status_code in (404, 410):
                    return None
                print(f"[http {r.status_code}] {url} (attempt {attempt})")
            except requests.RequestException as e:
                print(f"[error] {url}: {e} (attempt {attempt})")
            time.sleep(2 ** attempt)
        return None
