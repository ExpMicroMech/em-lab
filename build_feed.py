"""Build an RSS feed, with images, from the EM Lab's public Bluesky posts."""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from email.utils import format_datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

ACTOR = "ubc-emlab.bsky.social"
COUNT = 10  # posts kept in the feed; the web page chooses how many to show
API = ("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"
       f"?actor={ACTOR}&filter=posts_no_replies&limit=30")
PROFILE = f"https://bsky.app/profile/{ACTOR}"


def anchor(href, inner):
    return f'<a href="{escape(href)}">{inner}</a>'


def image(src, alt):
    return f'<img src="{escape(src)}" alt="{escape(alt or "")}" width="600" />'


def rich_text(record):
    """Post text as HTML, keeping links, hashtags and line breaks."""
    data = record.get("text", "").encode("utf-8")  # Bluesky counts in bytes
    out, pos = [], 0

    def plain(chunk):
        return escape(chunk.decode("utf-8", "replace"))

    for facet in sorted(record.get("facets", []), key=lambda f: f["index"]["byteStart"]):
        start, end = facet["index"]["byteStart"], facet["index"]["byteEnd"]
        feature = facet["features"][0]
        href = feature.get("uri")
        if "tag" in feature:
            href = "https://bsky.app/hashtag/" + urllib.parse.quote(feature["tag"])
        elif "did" in feature:
            href = "https://bsky.app/profile/" + feature["did"]
        if start < pos or not (href or "").startswith(("http://", "https://")):
            continue
        out.append(plain(data[pos:start]))
        out.append(anchor(href, plain(data[start:end])))
        pos = end
    out.append(plain(data[pos:]))
    return "<p>" + "".join(out).replace("\n", "<br />") + "</p>"


def media(embed, post_url):
    """Images, link previews (for example YouTube) and video stills."""
    if not embed:
        return ""
    embed = embed.get("media", embed)
    if "images" in embed:
        return "".join(f"<p>{anchor(i['fullsize'], image(i['thumb'], i.get('alt')))}</p>"
                       if i.get("alt") else f"<p>{image(i['thumb'], '')}</p>"
                       for i in embed["images"])
    if "external" in embed:
        card = embed["external"]
        if not card["uri"].startswith(("http://", "https://")):
            return ""
        title = escape(card.get("title") or card["uri"])
        thumb = image(card["thumb"], "") + "<br />" if card.get("thumb") else ""
        return f"<p>{anchor(card['uri'], thumb + title)}</p>"
    if "thumbnail" in embed:
        still = image(embed["thumbnail"], embed.get("alt"))
        return f"<p>{anchor(post_url, still + '<br />Watch the video on Bluesky')}</p>"
    return ""


def build(data):
    items = []
    for entry in data["feed"]:
        if entry.get("reason"):  # skip reposts and pinned copies
            continue
        post = entry["post"]
        url = f"{PROFILE}/post/{post['uri'].rsplit('/', 1)[-1]}"
        when = datetime.fromisoformat(post["record"]["createdAt"].replace("Z", "+00:00"))
        local = when.astimezone(ZoneInfo("America/Vancouver"))
        title = f"Lab update, {local.day} {local:%B %Y}"
        pictures = media(post.get("embed"), url)
        body = (f"<p><strong>{local.day} {local:%B %Y}</strong></p>"
                + rich_text(post["record"]) + pictures
                + f"<p>{anchor(url, 'View this post on Bluesky')}</p><hr />")
        # The enclosure lets blocks such as UBC's WP RSS Block show a picture.
        found = re.search(r'<img src="([^"]+)"', pictures)
        enclosure = (f'<enclosure url="{found[1]}" length="0" type="image/jpeg" />'
                     if found else "")
        items.append(
            "<item>"
            f"<title>{escape(title)}</title>"
            f"<link>{escape(url)}</link>"
            f"<guid>{escape(url)}</guid>"
            f"<pubDate>{format_datetime(when)}</pubDate>"
            f"<description>{escape(body)}</description>"
            + enclosure +
            "</item>"
        )
        if len(items) == COUNT:
            break
    if not items:
        sys.exit("No posts returned; keeping the previously published feed.")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            "<title>Electron Microscopy Laboratory at UBC</title>"
            f"<link>{PROFILE}</link>"
            "<description>News and updates from the EM Lab</description>"
            + "".join(items) + "</channel></rss>\n")


if __name__ == "__main__":
    request = urllib.request.Request(API, headers={"User-Agent": "UBC-EMLab-feed"})
    with urllib.request.urlopen(request, timeout=30) as response:
        feed = build(json.load(response))
    Path("public").mkdir(exist_ok=True)
    Path("public/feed.xml").write_text(feed, encoding="utf-8")
    print("Wrote public/feed.xml")
