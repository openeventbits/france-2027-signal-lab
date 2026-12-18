"""Resolve versioned FR27 social images without a graphics dependency in publication jobs."""
from functools import lru_cache
from hashlib import sha256
from html import escape, unescape
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets" / "social"
ORIGIN = "https://france2027.app"
DEFAULT = ORIGIN + "/assets/og-cover.png"
PREFIX = ORIGIN + "/assets/social/"


@lru_cache(maxsize=1)
def catalog():
    return json.loads((ASSETS / "cards.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1024)
def verified(name, digest):
    if not re.fullmatch(r"[a-z]+-(fr|en)-[0-9a-f]{16}\.png", name):
        raise ValueError("Invalid preview filename")
    data = (ASSETS / name).read_bytes()
    if sha256(data).hexdigest() != digest or data[16:24] != bytes.fromhex("000004b000000276"):
        raise ValueError("Invalid or modified preview " + name)
    return PREFIX + name


def with_preview(document):
    head, end, body = document.partition("</head>")
    if DEFAULT not in head or "noindex" in head:
        return document
    path = re.search(r'<link rel="canonical" href="https://france2027\.app(/[^"]*)">', head)
    title = re.search(r"<title>(.*?)</title>", head)
    item = catalog().get(path[1]) if path else None
    # Newly published studies or revised titles keep the working dashboard fallback.
    if not item or not title or " ".join(unescape(title[1]).split()) != item["title"]:
        return document
    url = verified(item["file"], item["sha256"])
    alt = escape(item["alt"], quote=True)
    for attr in ('property="og:image"', 'name="twitter:image"'):
        head, count = re.subn(r'(<meta ' + attr + r' content=")[^"]+">', lambda m: m[1] + url + '">', head)
        if count != 1:
            raise ValueError("Missing or duplicate " + attr)
    for attr in ('property="og:image:alt"', 'name="twitter:image:alt"', 'property="og:image:width"', 'property="og:image:height"'):
        value = "1200" if "width" in attr else "630" if "height" in attr else alt
        tag = '<meta ' + attr + ' content="' + value + '">'
        if attr in head:
            head = re.sub(r'<meta ' + attr + r' content="[^"]*">', lambda _: tag, head)
        else:
            head = head.replace('<meta name="twitter:card"', tag + '\n  <meta name="twitter:card"', 1)
    return head + end + body


def semantic_head(text):
    """Map presentation-only card tags to their pre-migration semantic form."""
    if PREFIX not in text:
        return text
    head, end, body = text.partition("</head>")
    match = re.search(r'<link rel="canonical" href="https://france2027\.app(/[^"]*)">', head)
    if not match or PREFIX not in head:
        return text
    path = match[1].removeprefix("/en/")
    section = path.strip("/").split("/")[0]
    simple = section in {"analyses", "analysis", "candidates"}
    doc = "/documents/" in path
    alt = "France 2027 Signal Lab" if simple else "France 2027 Signal Lab election dashboard"
    if doc:
        alt = "FR27 election dashboard" if match[1].startswith("/en/") else "Tableau de bord électoral FR27"
    head = re.sub(re.escape(PREFIX) + r'[a-z]+-(fr|en)-[0-9a-f]{16}\.png', DEFAULT, head)
    for attr in ('property="og:image:alt"', 'name="twitter:image:alt"'):
        head = re.sub(r'(<meta ' + attr + r' content=")[^"]*">', lambda m: m[1] + alt + '">', head)
    if simple:
        head = re.sub(r'<meta property="og:image:(?:width|height)" content="\d+">\n  ', '', head)
    if not doc and section not in {"analysis", "analyses"}:
        head = re.sub(r'<meta name="twitter:image:alt" content="[^"]*">\n  ', '', head)
    return head + end + body
