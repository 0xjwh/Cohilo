"""Bounded acquisition for the local hub. No cookies, credentials or browser sessions."""

from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
import http.client
import ipaddress
import json
from pathlib import Path
import re
import socket
import ssl
from tempfile import NamedTemporaryFile
import time
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit


PAGE_LIMIT = 2 * 1024 * 1024
MEDIA_LIMIT = 8 * 1024 * 1024
MEDIA_COUNT = 8
X_HOSTS = {"twitter.com", "www.twitter.com", "mobile.twitter.com", "x.com", "www.x.com", "mobile.x.com"}
VIDEO_HOSTS = {"youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "vimeo.com", "www.vimeo.com"}


def public_address(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return public_address(str(ip.ipv4_mapped))
        if (ip.sixtofour or ip.teredo or ip.is_site_local
                or ip in ipaddress.ip_network("64:ff9b::/96")
                or ip in ipaddress.ip_network("64:ff9b:1::/48")):
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def public_url(value):
    if not isinstance(value, str) or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise ValueError("Supply a public HTTP or HTTPS source link.")
    parts = urlsplit(value)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.port not in (None, {"http": 80, "https": 443}[parts.scheme])):
        raise ValueError("Use a public HTTP or HTTPS link without credentials or a custom port.")
    return parts


def pinned_connection(url, deadline):
    host = url.hostname.encode("idna").decode("ascii")
    port = url.port or (443 if url.scheme == "https" else 80)
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(not public_address(addr[4][0]) for addr in addresses):
        raise ValueError("Only publicly routed source and attachment addresses are supported.")
    timeout = time_left(deadline)
    conn = (http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
            if url.scheme == "https" else http.client.HTTPConnection(host, port, timeout=timeout))

    # Connect to precisely the vetted addresses. The hostname remains the HTTP Host and TLS identity.
    def connect(_address, _timeout=None, _source_address=None):
        last_error = None
        for family, socktype, protocol, _, addr in addresses:
            sock = socket.socket(family, socktype, protocol)
            try:
                sock.settimeout(time_left(deadline))
                sock.connect(addr)
                return sock
            except OSError as exc:
                sock.close()
                last_error = exc
        raise OSError("No public source address responded.") from last_error

    conn._create_connection = connect
    return conn


def time_left(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Source acquisition timed out.")
    return min(8.0, remaining)


def fetch(url, limit, deadline):
    """Return bytes, type and final URL. Validate and pin every redirect hop."""
    try:
        for _ in range(5):
            time_left(deadline)
            parsed = public_url(url)
            conn = pinned_connection(parsed, deadline)
            try:
                path = quote(urlunsplit(("", "", parsed.path or "/", parsed.query, "")),
                             safe="/?&=%:;,@+$!~*'()-._")
                conn.request("GET", path, headers={
                    "User-Agent": "InformationHub/1.0", "Accept-Encoding": "identity",
                    "Accept": "*/*", "Connection": "close",
                })
                with conn.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308):
                        target = response.getheader("Location")
                        if not target:
                            raise ValueError("Source returned a redirect without a destination.")
                        url = urljoin(url, target)
                        continue
                    if not 200 <= response.status < 300:
                        raise ValueError(f"Source returned HTTP {response.status}.")
                    if response.getheader("Content-Encoding", "identity").lower() != "identity":
                        raise ValueError("Source returned an unsupported compressed response.")
                    length = response.getheader("Content-Length")
                    if length and int(length) > limit:
                        raise ValueError("Source exceeds the download size limit.")
                    result = bytearray()
                    while True:
                        time_left(deadline)
                        chunk = response.read1(min(65536, limit + 1 - len(result)))
                        if not chunk:
                            break
                        result.extend(chunk)
                        if len(result) > limit:
                            raise ValueError("Source exceeds the download size limit.")
                    return bytes(result), response.headers.get_content_type(), url
            finally:
                conn.close()
    except (OSError, http.client.HTTPException, UnicodeError) as exc:
        raise ValueError(f"Public source could not be read ({type(exc).__name__}).") from exc
    raise ValueError("Source redirected too many times.")


def attachment(name, kind, url, note):
    return {"name": name, "kind": kind, "url": url, "note": note,
            "status": "unavailable", "local_file": None}


def image_type(data):
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return ".avif"
    return None


def save_attachments(items, stage, deadline):
    stage = Path(stage)
    stage.mkdir(parents=True, exist_ok=True)
    for index, item in enumerate(items):
        url = item["url"]
        if not url:
            continue
        try:
            if index >= MEDIA_COUNT:
                raise ValueError("Automatic download limit reached for this source.")
            if item["kind"] not in ("image", "document"):
                raise ValueError("Upload the media file to keep a local copy.")
            data, mime, _ = fetch(url, MEDIA_LIMIT, deadline)
            if item["kind"] == "image":
                ext = image_type(data)
                if not ext:
                    raise ValueError("The URL did not return a supported raster image.")
            elif data.startswith(b"%PDF-"):
                ext = ".pdf"
            else:
                raise ValueError(f"Automatic document capture supports PDF. Received {mime}.")
            with NamedTemporaryFile(dir=stage, prefix="media-", suffix=ext, delete=False) as output:
                output.write(data)
            item.update(local_file=Path(output.name).name, status="available")
            if not Path(item["name"]).suffix:
                item["name"] += ext
        except ValueError as exc:
            item["note"] = f"{item['note']} {exc}"


def read_json_url(url, deadline):
    data, _, _ = fetch(url, PAGE_LIMIT, deadline)
    try:
        result = json.loads(data)
    except RecursionError as exc:
        raise ValueError("Invalid public post response.") from exc
    if not isinstance(result, dict):
        raise ValueError("Invalid public post response.")
    return result


def post_identity(post, modern):
    author = post.get("author" if modern else "user") or {}
    if not isinstance(author, dict):
        raise ValueError("Public post has no attributable author.")
    user = author.get("screen_name", "")
    pid = str(post.get("id" if modern else "id_str", ""))
    if (not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,15}", user)
            or not re.fullmatch(r"[0-9]{1,22}", pid)):
        raise ValueError("Public post identity could not be verified.")
    return pid, user, author.get("name") or user


def parse_post(post, modern, label):
    pid, user, name = post_identity(post, modern)
    body = post.get("text")
    if not isinstance(body, str) or not body.strip():
        raise ValueError("Post has no readable text.")
    modern_media = post.get("media")
    media = ((modern_media.get("all", []) if isinstance(modern_media, dict) else []) if modern
             else post.get("mediaDetails", []))
    if not media and not modern:
        photos = post.get("photos")
        if isinstance(photos, list):
            media = [{"type": "photo", "media_url_https": m.get("url")}
                     for m in photos if isinstance(m, dict)]
    attachments = []
    for number, m in enumerate(media or [], 1):
        if not isinstance(m, dict):
            continue
        raw = m.get("type")
        kind = {"photo": "image", "video": "video", "animated_gif": "video", "gif": "video"}.get(raw, "other")
        url = m.get("url") if modern else m.get("media_url_https")
        # X's non-photo media_url_https points at the preview image, not the video.
        if kind == "video" and not modern:
            info = m.get("video_info")
            variants = (info.get("variants") or []) if isinstance(info, dict) else []
            url = next((v.get("url") for v in variants
                        if isinstance(v, dict) and v.get("content_type") == "video/mp4"), None)
        try:
            if url:
                parsed = public_url(url)
                if kind == "image" and parsed.hostname == "pbs.twimg.com":
                    params = dict(parse_qsl(parsed.query))
                    params["name"] = "orig"
                    url = urlunsplit(parsed._replace(query=urlencode(params)))
        except ValueError:
            url = None
        prompt = f"{label} attachment by @{user}."
        alt = m.get("altText") or m.get("alt_text") or m.get("alt")
        if isinstance(alt, str) and alt.strip():
            prompt += f" Alt text: {alt.strip()}."
        if not url:
            prompt += " A public download URL was unavailable."
        attachments.append(attachment(f"{label} {kind} {number}", kind, url, prompt))
    return pid, user, name, body.strip(), attachments


def x_post(url, handle, pid, deadline):
    official_url = f"https://cdn.syndication.twimg.com/tweet-result?id={pid}&lang=en&token=0"
    official = None
    x_errors = []
    try:
        candidate = read_json_url(official_url, deadline)
        confirmed_id, confirmed_user, _ = post_identity(candidate, False)
        if confirmed_id != pid or (handle and confirmed_user.lower() != handle.lower()):
            raise ValueError("Official embed identity did not match the requested post.")
        official = candidate
    except ValueError as exc:
        x_errors.append(str(exc))
    modern = False
    post = official
    limited = False
    provenance = official_url
    quote = official.get("quoted_tweet") if official else None
    if (not official or official.get("note_tweet") or official.get("isNoteTweet") or official.get("is_note_tweet")
            or (isinstance(quote, dict) and (quote.get("note_tweet") or quote.get("isNoteTweet")))):
        # Some official embeds abbreviate long posts; match the independently served ID and author.
        expected = handle or (post_identity(official, False)[1] if official else None)
        mirror_url = f"https://api.fxtwitter.com/{expected or 'i'}/status/{pid}"
        try:
            candidate = read_json_url(mirror_url, deadline).get("tweet")
            if not isinstance(candidate, dict):
                raise ValueError("The full public post was unavailable.")
            cid, user, _ = post_identity(candidate, True)
            if cid != pid or (expected and user.lower() != expected.lower()):
                raise ValueError("The full public post identity did not match the request.")
            post, modern, provenance = candidate, True, mirror_url
        except ValueError as exc:
            x_errors.append(str(exc))
            limited = True
    if post is None:
        raise ValueError("Could not read the selected X post. Paste its text and attach any media. " + " ".join(x_errors))
    _, user, name, body, media = parse_post(post, modern, "Main post")
    limitations = [f"Post and attachment inventory obtained from {provenance}."]
    if limited:
        limitations.append("Full long-form text could not be confirmed from the public embed.")
    quote = post.get("quote" if modern else "quoted_tweet")
    if isinstance(quote, dict):
        try:
            qid, quser, _, qbody, qmedia = parse_post(quote, modern, "Quoted post")
            body += f"\n\n[Quoted post by @{quser}: https://x.com/{quser}/status/{qid}]\n{qbody}"
            media.extend(qmedia)
        except ValueError as exc:
            limited = True
            limitations.append(f"Quoted post could not be fully read. {exc}")
    return {"url": url, "kind": "x_post", "title": f"Post by @{user}", "author": f"{name} (@{user})",
            "acquisition": "post_text", "coverage": "partial" if limited else "complete",
            "text": body, "limitations": limitations}, media


VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
EXCLUDED = {"script", "style", "header", "nav", "footer", "aside", "form", "noscript", "template", "dialog", "button"}
BLOCKS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "dt", "dd", "pre", "td", "th", "figcaption"}
CHROME = re.compile(r"(?:^|[^a-z0-9])(?:logo|icon|avatar|favicon|pixel|spacer|tracking|navbar|sidebar|masthead|site-header|site-footer|social-share)(?:$|[^a-z0-9])", re.I)


def image_candidate(attrs):
    for key in ("data-srcset", "srcset"):
        candidates = []
        for variant in (attrs.get(key) or "").split(","):
            fields = variant.split()
            if not fields or fields[0].startswith("data:") or len(fields) > 2:
                continue
            # A comma inside an inline data URI must not become a new URL.
            if (attrs.get(key) or "").lstrip().startswith("data:"):
                break
            score = re.fullmatch(r"(\d+(?:\.\d+)?)[wx]", fields[1]) if len(fields) == 2 else None
            candidates.append((float(score[1]) if score else 1, fields[0]))
        if candidates:
            return max(candidates, key=lambda pair: pair[0])[1]
    return next((attrs[key] for key in ("data-src", "data-lazy-src", "data-original", "src")
                 if attrs.get(key)), None)


def decorative_image(attrs, url):
    if "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true":
        return True
    if CHROME.search(" ".join(attrs.get(key) or "" for key in ("id", "class", "alt"))):
        return True
    if url and CHROME.search(url.split("?", 1)[0].rsplit("/", 1)[-1]):
        return True
    dimensions = [attrs.get(key) or "" for key in ("width", "height")]
    style = attrs.get("style") or ""
    return (any(re.fullmatch(r"\s*[01](?:px)?\s*", size, re.I) for size in dimensions)
            or bool(re.search(r"(?:^|;)\s*(?:width|height)\s*:\s*[01](?:px)?\s*(?:;|$)", style, re.I)))


class PublicPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.parts = []
        self.media = []
        self.tracks = []
        self.video = False
        self.video_metadata = False
        self.title = []
        self.author = None
        self.picture = None
        self.chrome_depth = None

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag not in VOID_TAGS:
            if len(self.stack) >= 256:
                raise ValueError("The page structure is too deeply nested. Paste its text instead.")
            self.stack.append(tag)
            if self.chrome_depth is None and (CHROME.search(" ".join(d.get(key) or "" for key in ("class", "id")))
                    or d.get("role") in ("navigation", "banner", "contentinfo", "complementary")
                    or "hidden" in d or d.get("aria-hidden") == "true"):
                self.chrome_depth = len(self.stack)
        if tag == "meta":
            key = (d.get("property") or d.get("name") or "").lower()
            if key == "author":
                self.author = d.get("content") or self.author
            if key in ("og:type", "twitter:card") and "video" in (d.get("content") or "").lower():
                self.video_metadata = True
        if set(self.stack).intersection(EXCLUDED):
            return
        if tag in BLOCKS or tag in ("br", "div", "section"):
            self.parts.append((self.priority(), "\n"))
        if tag == "video":
            self.video = True
        if tag == "track" and d.get("kind", "subtitles").lower() in ("captions", "subtitles") and d.get("src"):
            self.tracks.append(d["src"])
        if self.chrome_depth is not None:
            return
        if tag == "picture":
            self.picture = {"source": None, "has_img": False}
        if tag == "source" and self.picture is not None and not self.picture["source"]:
            self.picture["source"] = image_candidate(d)
        if tag == "img":
            candidate = image_candidate(d)
            if self.picture is not None:
                candidate = self.picture["source"] or candidate
                self.picture["has_img"] = True
            if not decorative_image(d, candidate):
                self.media.append((self.priority(), "image", candidate, d.get("alt") or "Article image"))
        if tag == "a" and d.get("href") and d["href"].split("?", 1)[0].lower().endswith(".pdf"):
            self.media.append((self.priority(), "document", d["href"], "Article document"))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            if tag == "picture" and self.picture is not None:
                if not self.picture["has_img"] and self.picture["source"]:
                    self.media.append((self.priority(), "image", self.picture["source"], "Article image"))
                self.picture = None
            if tag in BLOCKS:
                self.parts.append((self.priority(), "\n"))
            del self.stack[len(self.stack) - 1 - self.stack[::-1].index(tag):]
            if self.chrome_depth is not None and self.chrome_depth > len(self.stack):
                self.chrome_depth = None

    def priority(self):
        return 2 if "article" in self.stack else 1 if "main" in self.stack else 0

    def handle_data(self, data):
        if "title" in self.stack:
            self.title.append(data)
        if not set(self.stack).intersection(EXCLUDED) and any(t in BLOCKS for t in self.stack):
            self.parts.append((self.priority(), data))


def caption_text(data):
    lines = data.decode("utf-8-sig").splitlines()
    if not lines or not lines[0].lstrip().startswith("WEBVTT"):
        raise ValueError("The linked caption track was not a readable WebVTT transcript.")
    result = []
    for block in re.split(r"\n[ \t]*\n", "\n".join(lines)):
        cues = block.splitlines()
        timing = next((i for i, line in enumerate(cues) if " --> " in line), None)
        if timing is None or not cues[timing + 1:]:
            continue
        speech = " ".join(cues[timing + 1:])
        speech = re.sub(r"<v\s+([^>]+)>", r"\1: ", speech, flags=re.I)
        speech = unescape(re.sub(r"<[^>]+>", "", speech)).strip()
        if speech:
            result.append(f"[{cues[timing].split()[0]}] {speech}")
    if not result:
        raise ValueError("The public caption track contained no readable cues.")
    return "\n".join(result)


def article(url, deadline):
    data, mime, final_url = fetch(url, PAGE_LIMIT, deadline)
    parts = public_url(final_url)
    if mime not in ("text/html", "application/xhtml+xml"):
        raise ValueError("This link does not expose an HTML article or video page. Paste its text or transcript.")
    page = PublicPage()
    page.feed(data.decode("utf-8", errors="replace"))
    page.close()
    title = " ".join("".join(page.title).split()) or parts.hostname
    if re.search(r"just a moment|access denied|verify (?:you are|you're) human|captcha|sign in to continue", title, re.I):
        raise ValueError("This source requires browser access. Paste the text or transcript.")
    is_video = page.video_metadata or parts.hostname in VIDEO_HOSTS or page.video
    top = max((priority for priority, content in page.parts if content.strip()), default=0)
    text = "\n".join(line for line in (" ".join(l.split()) for l in
                     "".join(v for p, v in page.parts if p == top).splitlines()) if line)
    limitations = []
    kind, method, coverage = "article", "page_text", "partial"
    if is_video and page.tracks:
        for track in page.tracks[:3]:
            try:
                path = urljoin(final_url, track)
                captions, _, _ = fetch(path, PAGE_LIMIT, deadline)
                text = caption_text(captions)
                limitations = [f"Captured the published caption track at {path}. Visuals have not been transcribed."]
                break
            except ValueError:
                continue
        else:
            raise ValueError("The public caption tracks were unreadable. Paste the transcript or upload the captions.")
        kind, method, coverage = "video", "transcript", "complete"
    elif is_video and (page.video_metadata or top < 2 or parts.hostname in VIDEO_HOSTS):
        raise ValueError("No readable public WebVTT track was exposed. Paste the transcript or upload the captions.")
    else:
        if len(text) < 80:
            raise ValueError("The page did not expose enough readable article text. Paste the text or transcript.")
        limitations.append("Captured the article text and media references in the HTML. Script-rendered text, CSS background images, JavaScript galleries and tables may be incomplete.")
    links = []
    seen = set()
    for priority, category, path, desc in page.media:
        if priority < top:
            continue
        try:
            if not path:
                raise ValueError("No image URL in the markup.")
            absolute = urljoin(final_url, path)
            public_url(absolute)
        except ValueError:
            links.append(attachment(desc, category, None, "No usable public attachment URL in the article markup. Upload a copy to keep it."))
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        links.append(attachment(desc, category, absolute, f"Referenced by {final_url}."))
    return {"url": url, "kind": kind, "title": title, "author": page.author, "acquisition": method,
            "coverage": coverage, "text": text, "limitations": limitations}, links


def acquire_url(url, stage):
    parsed = public_url(url)
    deadline = time.monotonic() + 40
    if parsed.hostname.lower() in X_HOSTS:
        identity = re.fullmatch(r"/(?:(?P<user>[A-Za-z0-9_]{1,15})|i/web)/status/(?P<id>[0-9]{1,22})(?:/(?:photo|video)/[0-9]+)?/?", parsed.path)
        if not identity:
            raise ValueError("Supply a link to a specific X post or paste its text.")
        source, attachments = x_post(url, identity["user"], identity["id"], deadline)
    else:
        source, attachments = article(url, deadline)
    save_attachments(attachments, stage, deadline)
    source["accessed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return source, attachments
