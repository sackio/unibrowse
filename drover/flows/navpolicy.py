"""Per-site navigation rules, checked on the host before a URL reaches the browser.

amazon.com: no direct navigation past the entry page. Ben, Slack #shopping-amazon 2026-12-06
10:13 ET: "direct nav should be disallowed on amazon". That morning drover:amazon got
Amazon's "Access restricted -- unauthorized AI agent" page after ~14 typed-URL loads of
order-details pages in ~6 min (thread-shopping-4, msg e4a401d2). Flows move by following
links on the page instead (act click on the link). The homepage is the only URL a flow may
load directly.
⚠️ This reverses the 12-05 advice (unibrowse/p0of) to read a link's href and navigate to it.
"""
from urllib.parse import urlsplit

AMAZON_HOSTS = ("amazon.com", "www.amazon.com", "smile.amazon.com")
AMAZON_ENTRY_PATHS = ("", "/")


def refuse(url):
    """Return a reason string if this URL may not be loaded directly, else None."""
    try:
        u = urlsplit(url or "")
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host in AMAZON_HOSTS and (u.path not in AMAZON_ENTRY_PATHS or u.query):
        return ("⛔ direct navigation to %s is refused on amazon.com (Ben, #shopping-amazon 12-06): "
                "load https://www.amazon.com/ and follow links on the page (act click), "
                "never a typed URL or a link's href" % url)
    return None
