"""Human-readable, independently writable copies of a record's verified blobs."""

import hashlib
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit


def filename_for_attachment(index, attachment):
    digest = attachment["sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("An available attachment requires its SHA-256.")
    title = re.sub(r"[^\w .()-]", "_", attachment["name"]).strip(" .") or "attachment"
    base, extension = os.path.splitext(title)
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", extension):
        base = title
        extension = Path(urlsplit(attachment.get("url") or "").path).suffix
        if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", extension):
            extension = ".bin"
    base = base.encode("utf-8")[:115].decode("utf-8", errors="ignore").rstrip(" .")
    return f"{index + 1:02d} {base} [{digest}]{extension}"


def file_hash(path, dest=None):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            if dest is not None:
                dest.write(chunk)
    return digest.hexdigest()


def materialize_record_files(lib, record):
    """Repair the generated copies. A user editing one never changes its source blob."""
    if not re.fullmatch(r"ih_[0-9a-f]{24}", record["id"]):
        raise ValueError("Invalid record ID for attachment copies.")
    root = lib.root.resolve()
    directory = root / "records" / record["id"] / "attachments"
    if directory.resolve() != directory or (root / "blobs").is_symlink():
        raise ValueError("Attachment folders must be inside the selected library.")
    for index, attachment in enumerate(record["attachments"]):
        if attachment["status"] != "available":
            continue
        name = filename_for_attachment(index, attachment)
        digest = attachment["sha256"]
        if attachment["blob_path"] != f"blobs/{digest}":
            raise ValueError("Attachment reference does not match its SHA-256.")
        source = root / attachment["blob_path"]
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Missing or invalid source blob {source.name}")
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / name
        if target.is_file() and not target.is_symlink() and file_hash(target) == digest:
            continue
        # Publish a fully verified independent inode, including when two readers backfill it.
        with NamedTemporaryFile(dir=directory, prefix=".copy-", delete=False) as output:
            pending = Path(output.name)
            try:
                if file_hash(source, output) != digest:
                    raise ValueError(f"Stored attachment failed SHA-256 verification: {digest}")
                output.flush()
                os.replace(pending, target)
            finally:
                pending.unlink(missing_ok=True)
