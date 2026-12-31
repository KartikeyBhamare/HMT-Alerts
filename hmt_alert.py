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
MODELS = ("kohinoor", "vijay", "himalaya", "janata", "tareeq", "stellar", "pilot")  # quartz only
ALWAYS = ("sangam-mgss-04", "sangam-mgss-05", "sangam-mgss-06", "stellar-pilot")  # quartz, but the link may not say so
STATE = "alerted.txt"  # watches already alerted for their current restock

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
    links = {s.lower() for s in LINK.findall(html)}
    return {BASE + s for s in links
            if any(name in s for name in ALWAYS)
            or ("quartz" in s and any(m in s for m in MODELS))}

def notify(topic, url):
    req = urllib.request.Request(
        "https://ntfy.sh/" + topic,
        data=("In stock now: " + url).encode(),
        headers={"Title": "HMT watch in stock", "Priority": "urgent", "Click": url,
                 "Actions": f"view, Buy now, {url}"},
    )
    urllib.request.urlopen(req, timeout=30).close()

def check(url, topic, alerted):
    """Return (result, note) for one product page, alerting once per restock."""
    result = "error"
    try:
        final_url, html = get(url)
        if "/product-" not in final_url:
            return "gone", ""  # removed products redirect to the home page
        result = status(html)
        if result == "in" and url in alerted:
            return result, "(already alerted)"
        if result == "in" and topic:
            notify(topic, url)
            return result, "(alert sent)"
        return result, ""
    except Exception as e:
        return "error", f"(page was {result}) {e}" if result == "in" else str(e)

def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    failed = False
    alerted = set()
    if os.path.exists(STATE):
        with open(STATE) as f:
            alerted = set(f.read().split())
    before = set(alerted)
    with open("watches.txt") as f:
        urls = {u.strip() for u in f if u.strip() and not u.startswith("#")}
    for page in LISTINGS:  # pick up new variants
        try:
            urls |= wanted(get(page)[1])
        except Exception as e:
            print("error", page, e)
            failed = True
    urls = sorted(urls | alerted)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda u: check(u, topic, before), urls))
    for url, (result, note) in zip(urls, results):
        print(result, url, note)
        failed |= result in ("unknown", "error")
        if result == "in" and topic:
            alerted.add(url)
        elif result in ("out", "gone"):
            alerted.discard(url)  # alert again at the next restock
    if alerted != before:
        with open(STATE, "w") as f:
            f.write("\n".join(sorted(alerted)))
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write("changed=true\n")
    if not any(result in ("in", "out") for result, _ in results):
        print("No product page could be read")
        failed = True
    if not topic:
        print("NTFY_TOPIC secret is missing, so no alert can be sent")
        failed = True
    sys.exit(1 if failed else 0)  # a failed run makes GitHub email you

if __name__ == "__main__":
    main()
