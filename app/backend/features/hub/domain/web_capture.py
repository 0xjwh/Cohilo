"""Turn a browser submission into the same capture request used in chat."""

import base64
import binascii
from datetime import datetime, timezone
import mimetypes
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unicodedata import normalize
from urllib.parse import urlsplit

from .acquisition import acquire_url, caption_text
from .library import ItemNotFound, canonical_url
from .summary import summarize
from .taxonomy import LEVELS


# A term found in a source can suggest its broader categories during capture.
CAPTURE_CATEGORIES = (
    ("Finance", "Digital assets", "Bitcoin", "On-chain analysis", "Realized price crossovers"),
    ("Finance", "Digital assets", "Bitcoin", "Network economics", "Transaction fees"),
    ("Finance", "Public markets", "Equities", "Company earnings", "Revenue growth"),
    ("Finance", "Macroeconomics", "Monetary policy", "Interest rates", "Central bank decisions"),
    ("Finance", "Portfolio management", "Asset allocation", "Diversification", "Portfolio concentration"),
    ("Science & technology", "Computing", "Artificial intelligence", "Language models", "Evaluation methods"),
    ("Science & technology", "Earth science", "Climate", "Temperature records", "Ocean warming"),
    ("Society & policy", "Public institutions", "Public libraries", "Community programs", "Seed libraries"),
    ("Culture & design", "Design", "Architecture", "Urban housing", "Adaptive reuse"),
    ("Health & life", "Biology", "Ecology", "Pollination", "Native bees"),
)


# Common names for catalog subjects, including terms used in bilingual captures.
SUBJECT_NAMES = {
    "digital assets": ("cryptocurrency", "crypto", "加密资产", "加密货币"),
    "bitcoin": ("btc", "比特币", "比特幣"),
    "on-chain analysis": ("on-chain", "onchain", "链上", "鏈上"),
    "realized price crossovers": ("realized price crossover", "紫绿金叉", "紫綠金叉"),
    "macroeconomics": ("macroeconomic", "macroeconomy", "宏观经济", "宏觀經濟"),
    "monetary policy": ("货币政策", "貨幣政策"),
    "interest rates": ("interest rate", "利率"),
    "artificial intelligence": ("AI", "人工智能"),
    "language models": ("large language model", "LLM", "大语言模型"),
}


def label_mentioned(label, text):
    for term in (label, *SUBJECT_NAMES.get(label.casefold(), ())):
        if term.isascii():
            if re.search(r"(?<![a-z0-9])" + re.escape(term.casefold()) + r"(?![a-z0-9])", text):
                return True
        elif normalize("NFC", term.casefold()) in text:
            return True
    return False


def short_extract(text, limit):
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    prefix = text[:limit]
    ends = list(re.finditer(r"[。！？]|[.!?](?=\s)", prefix))
    if ends and ends[-1].end() >= limit // 3:
        return prefix[:ends[-1].end()]
    return prefix.rstrip() + "…"


def suggest_tags(taxonomy, source, summary):
    """Find saved labels and infer categories from terms mentioned in the source."""
    title = source["title"]
    evidence = normalize("NFC", (title + "\n" + summary + "\n" + source["text"][:12000]).casefold())
    selected = {
        level: {entry["label"].casefold(): entry["label"] for entry in taxonomy["tags_by_level"][level]
                if label_mentioned(entry["label"], evidence)}
        for level in LEVELS
    }
    for categories in CAPTURE_CATEGORIES:
        for index in reversed(range(len(categories))):
            if label_mentioned(categories[index], evidence):
                for level, label in zip(LEVELS, categories[:index + 1]):
                    selected[level].setdefault(label.casefold(), label)
                break
    kind_labels = {"video": "Videos", "x_post": "Social posts", "article": "Articles", "other": "Documents"}
    fallback = ["Reference", "Collected sources", kind_labels[source["kind"]], "Source notes", short_extract(title, 72)]
    return {level: list(selected[level].values()) or [default] for level, default in zip(LEVELS, fallback)}


def supplied_source(url, text, title):
    host = urlsplit(url).hostname.lower()
    canonical = canonical_url(url)
    if canonical.startswith("https://x.com/i/web/status/"):
        kind = "x_post"
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "vimeo.com", "www.vimeo.com"}:
        kind = "video"
    else:
        kind = "article"
    return {
        "url": url, "kind": kind, "title": title or short_extract(text.splitlines()[0], 90),
        "author": None, "text": text, "acquisition": "user_provided",
        "accessed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "coverage": "partial", "limitations": ["Saved from text supplied in the web form. Source completeness was not checked."],
    }


def add_uploads(files, staging):
    if not isinstance(files, list):
        raise ValueError("Supply files as a list.")
    attachments = []
    for number, upload in enumerate(files):
        if not isinstance(upload, dict) or set(upload) != {"name", "content_base64"}:
            raise ValueError("Each uploaded file needs a name and base64 contents.")
        name, encoded = upload["name"], upload["content_base64"]
        if not isinstance(name, str) or not name.strip() or not isinstance(encoded, str):
            raise ValueError("An uploaded file is missing its name or contents.")
        name = Path(name.replace("\\", "/")).name
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError(f"Invalid file data for {name}") from exc
        if not data:
            raise ValueError(f"{name} is empty.")
        local = staging / f"file-{number}"
        local.write_bytes(data)
        media_type = (mimetypes.guess_type(name)[0] or "application/octet-stream").split("/")[0]
        attachments.append({
            "name": name, "kind": media_type if media_type in {"image", "audio", "video"} else "document",
            "url": None, "local_file": str(local.relative_to(staging.parent)),
            "status": "available", "note": "Uploaded with this capture.",
        })
    return attachments


def capture_submission(library, submission):
    permitted = {"url", "text", "title", "summary", "files"}
    if not isinstance(submission, dict) or submission.keys() - permitted:
        raise ValueError("Capture accepts URL, text, title, summary and files.")
    fields = {}
    for k in ("url", "text", "title", "summary"):
        value = submission.get(k, "")
        if not isinstance(value, str):
            raise ValueError(f"{k} must be text.")
        fields[k] = value.strip()
    url = fields["url"]
    if not url:
        raise ValueError("Enter the source URL.")
    canonical_url(url)
    files = submission.get("files", [])
    if not isinstance(files, list):
        raise ValueError("Supply files as a list.")
    try:
        existing = library.latest(url)
    except ItemNotFound:
        existing = None
    if existing:
        if files or any(fields[k] for k in ("text", "title", "summary")):
            raise ValueError("This source is already saved. Open its record, or ask the hub in chat to update it with new material.")
        return existing

    with TemporaryDirectory(prefix="hub-web-capture-") as directory:
        stage = Path(directory)
        uploaded = []
        if files:
            uploads = stage / "uploads"
            uploads.mkdir()
            uploaded = add_uploads(files, uploads)
        if fields["text"]:
            source, attachments = supplied_source(url, fields["text"], fields["title"]), []
        else:
            try:
                source, attachments = acquire_url(url, stage)
            except ValueError as exc:
                captions = [a for a in uploaded if Path(a["name"]).suffix.lower() in (".vtt", ".srt")]
                if len(captions) != 1:
                    raise
                track = captions[0]
                data = (stage / track["local_file"]).read_bytes()
                if track["name"].lower().endswith(".srt"):
                    data = b"WEBVTT\n\n" + data
                source = supplied_source(url, caption_text(data), fields["title"] or track["name"])
                source["kind"] = "video"
                source["limitations"] = [f"Saved from the uploaded caption file {track['name']}. "
                                         f"Online source check: {exc}"]
                attachments = []
            if fields["title"]:
                source["title"] = fields["title"]
        attachments.extend(uploaded)
        summary = fields["summary"] or summarize(source["text"], source["title"])
        request = {
            "source": source, "summary": summary,
            "suggested_tags": suggest_tags(library.tags(), source, summary),
            "attachments": attachments,
        }
        return library.capture(request, stage)
