import re
from collections import defaultdict, deque
from urllib.parse import quote, urlsplit

import requests

from .model import Image, Source, filename_key, safe_name
from .network import Temporary


def pages(net, host, params):
    params = dict(params, prop="imageinfo", iiprop="url|size|sha1|mime")
    if net.opt.metadata:
        params.update(
            iiprop=params["iiprop"] + "|extmetadata",
            iiextmetadatafilter="Artist|Credit|Attribution|LicenseShortName|LicenseUrl|UsageTerms|Copyrighted|ImageDescription",
        )
    more = {}
    while True:
        result = net.query(host, {**params, **more})
        yield from result.get("query", {}).get("pages", [])
        if "continue" not in result:
            break
        more = result["continue"]
        # Standalone imageinfo continuations point at older revisions.
        if not any(key in more for key in ("gcmcontinue", "gimcontinue")):
            break


def batches(titles):
    chunk = []
    for title in titles:
        if len(chunk) == 50 or len(quote("|".join(chunk + [title]))) > 5500:
            yield chunk
            chunk = []
        chunk.append(title)
    if chunk:
        yield chunk


def parse_image(page):
    info = page["imageinfo"][0]
    url = urlsplit(info["url"])
    if (url.scheme, url.netloc) != ("https", "upload.wikimedia.org") or not re.fullmatch(
        "[a-fA-F0-9]{40}", info["sha1"]
    ):
        raise ValueError("Missing or invalid Wikimedia URL or SHA-1")
    name = safe_name(page["title"].split(":", 1)[-1])
    credits = {k: v.get("value", "") for k, v in info.get("extmetadata", {}).items()}
    return Image(
        name,
        info["url"],
        info["descriptionurl"],
        info["size"],
        info["width"],
        info["height"],
        info["sha1"].lower(),
        info["mime"],
        credits or None,
    )


def discover(net, sources):
    opt = net.opt
    queue = deque()
    visited = set()
    files = defaultdict(dict)

    def enqueue(src, depth):
        if src not in visited:
            visited.add(src)
            queue.append((src, depth))

    for src in sources:
        if src.kind == "file":
            files[src.host][src.title] = None
        else:
            enqueue(src, 0)
    for host, titles in files.items():
        for batch in batches(titles):
            enqueue(Source(host, "file", "|".join(batch)), 0)
    seen = set()
    names = {}
    while queue:
        net.wait()
        src, depth = queue.popleft()
        descend = opt.depth < 0 or depth < opt.depth
        net.emit("scan", name=src.title, depth=depth, pending=len(queue))
        if src.kind == "category":
            params = dict(
                generator="categorymembers",
                gcmtitle=src.title,
                gcmlimit=50,
                gcmtype="file|subcat" if descend else "file",
            )
        elif src.kind == "page":
            params = dict(generator="images", titles=src.title, gimlimit=50, redirects=1)
        else:
            params = dict(titles=src.title, redirects=1)
        try:
            for page in pages(net, src.host, params):
                net.wait()
                if page.get("ns") == 14 and descend and src.kind == "category":
                    enqueue(Source(src.host, "category", page["title"]), depth + 1)
                    continue
                if not page.get("imageinfo"):
                    if src.kind == "file" or page.get("ns") == 6:
                        net.emit(
                            "failed", name=page["title"], detail="File missing or inaccessible"
                        )
                    continue
                try:
                    image = parse_image(page)
                except (KeyError, IndexError, ValueError) as exc:
                    net.emit(
                        "failed",
                        name=page.get("title", "?"),
                        detail=f"Invalid file metadata: {exc}",
                    )
                    continue
                if image.url in seen or not image.matches(opt):
                    continue
                seen.add(image.url)
                key = filename_key(image.name)
                if key in names:
                    if names[key] != image.sha1:
                        net.emit(
                            "failed",
                            name=image.name,
                            detail="Different images share this filename. Use separate folders.",
                        )
                    continue
                names[key] = image.sha1
                yield image
                if opt.limit and len(names) >= opt.limit:
                    return
        except (requests.RequestException, Temporary, ValueError, KeyError) as exc:
            net.emit("failed", name=src.title, detail=str(exc))
