"""Check HMT product pages and push a phone alert (via ntfy) when one is in stock."""
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://www.hmtwatches.in/"
LISTINGS = [BASE + "sitemap.xml", BASE + "all_product"]  # the sitemap lists every product
LINK = re.compile(r"product-\d+-hmt-[a-z0-9-]+", re.I)
MODELS = ("kohinoor", "vijay", "himalaya", "janata", "tareeq")

def status(html):
    text = re.sub(r"<(script|style).*?</\1>|<!--.*?-->", " ", html, flags=re.S | re.I)
    text = " ".join(re.sub(r"<[^>]+>", " ", text).split()).lower()
    if "product detail" not in text or "mrp" not in text:
        return "unknown"  # error page, block page or changed layout
    main_part = re.split(r"real reviews|related products", text)[0]  # skip other watches
    if re.search(r"out of stock|coming soon", main_part):
        return "out"
    return "in" if "add to cart" in main_part else "unknown"

def get(url):
    """Return (final URL, page text), trying twice because the site can be flaky."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (stock alert)"})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.geturl(), r.read().decode("utf-8", "replace")
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)

def wanted(html):
    """Links to quartz variants of the chosen models found in a page."""
    return {BASE + s.lower() for s in LINK.findall(html)
            if "quartz" in s.lower() and any(m in s.lower() for m in MODELS)}

def notify(topic, url):
    req = urllib.request.Request(
        "https://ntfy.sh/" + topic,
        data=("In stock now: " + url).encode(),
        headers={"Title": "HMT watch in stock", "Priority": "urgent", "Click": url,
                 "Actions": f"view, Buy now, {url}"},
    )
    urllib.request.urlopen(req, timeout=30).close()

def check(url, topic):
    """Return (result, note) for one product page, sending an alert if it is in stock."""
    result = "error"
    try:
        final_url, html = get(url)
        if "/product-" not in final_url:
            return "gone", ""  # removed products redirect to the home page
        result = status(html)
        if result == "in" and topic:
            notify(topic, url)
        return result, ""
    except Exception as e:
        return "error", f"(page was {result}) {e}" if result == "in" else str(e)

def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    failed = False
    with open("watches.txt") as f:
        urls = {u.strip() for u in f if u.strip() and not u.startswith("#")}
    for page in LISTINGS:  # pick up new variants
        try:
            urls |= wanted(get(page)[1])
        except Exception as e:
            print("error", page, e)
            failed = True
    urls = sorted(urls)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda u: check(u, topic), urls))
    for url, (result, note) in zip(urls, results):
        print(result, url, note)
        failed |= result in ("unknown", "error")
    if not any(result in ("in", "out") for result, _ in results):
        print("No product page could be read")
        failed = True
    if not topic:
        print("NTFY_TOPIC secret is missing, so no alert can be sent")
        failed = True
    sys.exit(1 if failed else 0)  # a failed run makes GitHub email you

if __name__ == "__main__":
    main()
