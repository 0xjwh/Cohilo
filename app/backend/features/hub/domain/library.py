"""Local storage adapter. Public operations exchange ordinary versioned JSON."""

import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit, urlunsplit

from research_workspace.paths import DATA

from .contracts import read_json, validate, valid_source_url
from .curation import apply_review, retrieve
from .record_files import materialize_record_files
from .taxonomy import from_legacy, legacy_version, normalize_groups, tag_inventory


ID = re.compile(r"ih_[0-9a-f]{24}")
REVISION_FILE = re.compile(r"[1-9][0-9]*\.json")


class ItemNotFound(LookupError):
    pass


def default_library_path():
    return Path(os.environ.get("INFORMATION_HUB_STORE", DATA / "hub" / "library"))


def canonical_url(value):
    if not valid_source_url(value):
        raise ValueError("Supply a source URL beginning with http:// or https://")
    url = urlsplit(value)
    host = url.hostname.lower()
    if host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"):
        post = re.fullmatch(r"/(?:[\w]+|i/web)/status/(\d+)/?", url.path)
        if post:
            return f"https://x.com/i/web/status/{post[1]}"
    video = None
    if host == "youtu.be":
        video = url.path.lstrip("/")
    elif host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        if url.path == "/watch":
            video = parse_qs(url.query).get("v", [None])[0]
        elif url.path.startswith(("/shorts/", "/live/", "/embed/")):
            video = url.path.split("/")[-1]
    if video and re.fullmatch(r"[\w-]{11}", video, flags=re.ASCII):
        return f"https://www.youtube.com/watch?v={video}"
    authority = f"[{host}]" if ":" in host else host
    if url.port and url.port != {"https": 443, "http": 80}[url.scheme]:
        authority += f":{url.port}"
    return urlunsplit((url.scheme, authority, url.path or "/", url.query, url.fragment))


def item_id(url):
    return "ih_" + hashlib.sha256(canonical_url(url).encode()).hexdigest()[:24]


def digest_file(source, copy_to=None):
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            if copy_to is not None:
                copy_to.write(chunk)
    return digest.hexdigest()


def write_json(path, value):
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")


class Library:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.records = self.root / "records"

    def latest(self, key, *, materialize=True):
        identity = key if ID.fullmatch(key) else item_id(key)
        folder = self.records / identity
        revisions = [int(p.stem) for p in folder.glob("*.json") if REVISION_FILE.fullmatch(p.name)]
        if not revisions:
            raise ItemNotFound(f"No saved item for {key}")
        if 1 not in revisions:
            raise ValueError(f"Missing first revision in {folder}")
        return self.revision(identity, max(revisions), materialize=materialize)

    def revision(self, key, revision_num, *, materialize=True):
        if type(revision_num) is not int or revision_num < 1:
            raise ValueError("Revision must be a positive integer.")
        identity = key if ID.fullmatch(key) else item_id(key)
        original = self.original_revision(identity, revision_num)
        return self.record_view(original, identity, revision_num, materialize=materialize)

    def original_revision(self, identity, revision_num):
        path = self.records / identity / f"{revision_num}.json"
        try:
            return read_json(path)
        except FileNotFoundError as exc:
            raise ItemNotFound(f"No saved revision {revision_num} for {identity}") from exc

    def first_revision_exists(self, identity):
        return (self.records / identity / "1.json").is_file()

    def record_view(self, original, identity, revision_num, *, materialize):
        version = original.get("schema_version") if isinstance(original, dict) else None
        legacy = version in ("1.0", "2.0", "3.0")
        validate(f"v{version[0]}/record" if legacy else "record", original)
        record = {**original, "schema_version": "4.0"}
        # Format only the view. The immutable file retains its original tag spelling.
        for field in ("suggested_tags", "reviewed_tags"):
            tags = original[field]
            if tags is not None:
                record[field] = normalize_groups(from_legacy(tags) if legacy else tags)
        if record != original:
            validate("record", record)
        if (record["id"] != identity or record["revision"] != revision_num
                or item_id(record["source"]["url"]) != identity):
            raise ValueError(f"Identity or revision mismatch in {identity} revision {revision_num}")
        for attachment in record["attachments"]:
            if attachment["status"] == "available" and attachment["blob_path"] != f"blobs/{attachment['sha256']}":
                raise ValueError(f"Attachment path and hash disagree in {identity}")
        if materialize:
            materialize_record_files(self, record)
        return record

    def items(self):
        for folder in sorted(self.records.glob("ih_*")):
            if ID.fullmatch(folder.name):
                try:
                    record = self.latest(folder.name, materialize=False)
                except ItemNotFound:
                    # A concurrent first capture may still be publishing its first file.
                    continue
                yield record

    def save_revision(self, record, stage):
        validate("record", record)
        folder = self.records / record["id"]
        folder.mkdir(parents=True, exist_ok=True)
        pending = stage / "item.json"
        write_json(pending, record)
        # Only one writer can publish a given revision, even across chat processes.
        os.link(pending, folder / f"{record['revision']}.json")
        materialize_record_files(self, record)

    def attachments(self, inputs, input_dir, stage):
        saved = []
        files = {}
        base = input_dir.resolve()
        for index, attachment in enumerate(inputs):
            stored = dict(attachment)
            name = stored.pop("local_file")
            stored.update(blob_path=None, sha256=None)
            if name is not None:
                source = (base / name).resolve()
                if not source.is_relative_to(base) or not source.is_file():
                    raise ValueError(f"Missing or invalid staged attachment: {name}")
                copy = stage / str(index)
                with copy.open("xb") as output:
                    digest = digest_file(source, output)
                blob_path = f"blobs/{digest}"
                stored.update(blob_path=blob_path, sha256=digest)
                files[blob_path] = copy
            saved.append(stored)
        return saved, files

    @staticmethod
    def install_blob(staged, target):
        """Publish a verified staged file once, preserving an existing blob."""
        try:
            os.link(staged, target)
        except FileExistsError:
            if digest_file(target) != target.name:
                raise ValueError(f"Stored attachment failed SHA-256 verification: {target.name}")

    @staticmethod
    def prepare_input(operation, payload, field):
        tags = payload.get(field) if isinstance(payload, dict) else None
        version = legacy_version(tags)
        if version:
            validate(f"{version}/{operation}", payload)
            payload = {**payload, field: from_legacy(tags)}
        validate(operation, payload)
        return payload

    def capture(self, payload, input_dir, update_revision=None):
        payload = self.prepare_input("capture", payload, "suggested_tags")
        payload = {**payload, "suggested_tags": normalize_groups(payload["suggested_tags"])}
        identity = item_id(payload["source"]["url"])
        self.root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.root, prefix=".capture-") as temp:
            stage = Path(temp)
            attachments, files = self.attachments(payload["attachments"], input_dir, stage)
            record = {
                **payload, "schema_version": "4.0", "id": identity, "revision": 1,
                "reviewed_tags": None, "weight": None, "weight_reason": None,
                "attachments": attachments,
            }
            if update_revision is not None:
                previous = self.latest(identity)
                if previous["revision"] != update_revision:
                    raise ValueError(f"Expected revision {update_revision}, current revision is "
                                     f"{previous['revision']}. Read the current item before updating.")
                if self.same_evidence(previous, record):
                    self.verify_attachments([previous])
                    return previous
                record["revision"] = update_revision + 1
            elif self.first_revision_exists(identity):
                return self.existing_capture(record)
            validate("record", record)
            for relative, copy in files.items():
                dest = self.root / relative
                dest.parent.mkdir(exist_ok=True)
                self.install_blob(copy, dest)
            try:
                self.save_revision(record, stage)
            except FileExistsError:
                if update_revision is not None:
                    raise ValueError("Another writer changed this item. Read its current revision.")
                return self.existing_capture(record)
            return record

    @staticmethod
    def same_evidence(existing, incoming):
        old_source = dict(existing["source"])
        new_source = dict(incoming["source"])
        for source in (old_source, new_source):
            source["url"] = canonical_url(source["url"])
            source.pop("accessed_at")
        return old_source == new_source and existing["attachments"] == incoming["attachments"]

    def existing_capture(self, incoming):
        existing = self.latest(incoming["id"])
        if not self.same_evidence(existing, incoming):
            raise ValueError(f"Different source evidence is already saved under {incoming['id']}. "
                             "Use get to inspect it before submitting an intentional update.")
        self.verify_attachments([existing])
        return existing

    def review(self, request):
        request = self.prepare_input("review", request, "tags")
        current = self.latest(request["id"])
        updated = apply_review(current, request)
        self.verify_attachments([current])
        with TemporaryDirectory(dir=self.root, prefix=".review-") as temp:
            try:
                self.save_revision(updated, Path(temp))
            except FileExistsError as exc:
                raise ValueError("Another review changed this item. Read its current revision.") from exc
        return updated

    def upgrade(self, key):
        """Persist the latest format in a new revision, retaining old evidence and reviews."""
        while True:
            current = self.latest(key)
            if self.original_revision(current["id"], current["revision"]) == current:
                return current
            updated = {**current, "revision": current["revision"] + 1}
            self.verify_attachments([current])
            with TemporaryDirectory(dir=self.root, prefix=".upgrade-") as temp:
                try:
                    self.save_revision(updated, Path(temp))
                except FileExistsError:
                    # Another writer published first. Re-evaluate its latest revision.
                    continue
                return updated

    def verify_attachments(self, items, dest=None):
        seen = set()
        for record in items:
            for attachment in record["attachments"]:
                relative = attachment["blob_path"]
                if relative is None or relative in seen:
                    continue
                source = self.root / relative
                if dest is None:
                    digest = digest_file(source)
                else:
                    output = dest / relative
                    output.parent.mkdir(exist_ok=True)
                    with output.open("xb") as stream:
                        digest = digest_file(source, stream)
                if digest != attachment["sha256"]:
                    raise ValueError(f"Stored attachment failed SHA-256 verification: {relative}")
                seen.add(relative)

    @staticmethod
    def _bundle(records, query):
        bundle = retrieve(records, query)
        validate("bundle", bundle)
        return bundle

    def search(self, query):
        validate("query", query)
        return self._bundle(self.items(), query)

    def export_revision(self, identity, revision):
        """Prepare a verified handoff of one exact revision, including its blob references."""
        record = self.revision(identity, revision, materialize=False)
        self.verify_attachments([record])
        return self._bundle([record], {})

    def export(self, query, dest):
        dest = dest.resolve()
        if dest.is_relative_to(self.root):
            raise ValueError("Choose an export folder outside the library.")
        if dest.exists():
            raise FileExistsError(f"Export destination already exists: {dest}")
        bundle = self.search(query)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent, prefix=".hub-export-") as temp:
            staging = Path(temp) / "export"
            staging.mkdir()
            self.verify_attachments(bundle["items"], staging)
            write_json(staging / "bundle.json", bundle)
            staging.rename(dest)
        return {"count": bundle["count"], "bundle": str(dest / "bundle.json")}

    def tags(self):
        return tag_inventory(self.items())
