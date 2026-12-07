"""Bounded, portable ZIP files shared by agent workers and the workspace API."""

# Deployment/runtime boundary: these ZIP helpers are shared by the API and worker
# when transferring job inputs and outputs. They do not back up a deployment or
# migrate its PostgreSQL/file volumes; deploy/recovery.sh owns those operations.
#
# Treat archive names, metadata and sizes as untrusted at both ends. Validation
# prevents traversal, alias collisions, symlink/special-file access and unbounded
# expansion, keeping one job's files inside its intended workspace. Extraction is
# into an empty directory; result packing reads only ordinary single-link files.
# The limits below constrain transport and memory use, not job execution duration.

from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import stat
import struct
import unicodedata
import zipfile
import zlib


# Maximum ZIP transport size: 64 MiB, before base64 encoding in the API message.
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
# Maximum combined uncompressed file content: 128 MiB.
MAX_EXPANDED_BYTES = 128 * 1024 * 1024
# Bound both listed archive entries and tracked implicit filesystem nodes.
MAX_ENTRIES = 4096


# Validate portable, relative archive names before joining them to a workspace.
# Reject traversal/dot segments, empty parts, backslashes, drive-like colons,
# control characters and oversized/deep paths; PurePosixPath matches ZIP naming.
def safe_relative_path(name: str) -> PurePosixPath:
    if (not isinstance(name, str) or not name or len(name.encode("utf-8")) > 4096
            or "\\" in name or ":" in name or any(ord(c) < 32 or ord(c) == 127 for c in name)
            or any(part in {"", ".", ".."} or len(part.encode("utf-8")) > 255 for part in name.split("/"))
            or len(name.split("/")) > 128):
        raise ValueError("Archive paths must be relative to the workspace.")
    return PurePosixPath(name)


# Track both explicitly listed entries and implicit parent directories. This
# rejects duplicate names, file/directory collisions, Unicode normalization aliases
# and case-only aliases that could behave differently on Linux and macOS.
class _Paths:
    """Catch file/directory conflicts and aliases even on case-insensitive laptops."""

    # Keep an exact-name set for duplicate detection and a normalized-node map for
    # portable directory/file identity checks across all archive entries.
    def __init__(self):
        self.entries = set()
        self.nodes = {}

    # Validate an entry and every parent, applying the entry/node count limit before
    # accepting it. A normalized name must retain the same original spelling and
    # directory status, so extraction cannot depend on filesystem case behavior.
    def add(self, name, directory):
        path = safe_relative_path(name)
        if name in self.entries:
            raise ValueError("Archive contains a duplicate entry.")
        self.entries.add(name)
        if len(self.entries) > MAX_ENTRIES:
            raise ValueError("Archive has too many entries.")
        for item in (*reversed(path.parents), path):
            if item == PurePosixPath("."):
                continue
            spelling = item.as_posix()
            key = unicodedata.normalize("NFC", spelling).casefold()
            node = (spelling, item != path or directory)
            if self.nodes.setdefault(key, node) != node:
                raise ValueError("Archive contains conflicting paths.")
            if len(self.nodes) > MAX_ENTRIES:
                raise ValueError("Archive has too many entries.")


# Inspect the ordinary ZIP end record and central-directory count before ZipFile
# allocates one object per entry. Reject inconsistent offsets/counts, multipart
# archives and unsupported layouts; this complements compressed/expanded limits.
def _check_directory(raw):
    # ZipFile builds one Python object per central-directory entry at construction.
    # Check the actual entry count before letting it allocate that list.
    end = raw.rfind(b"PK\x05\x06", max(0, len(raw) - 65557))
    if end < 0 or end + 22 > len(raw):
        raise ValueError("Invalid ZIP directory.")
    disk, start_disk, local_count, count, length, offset, comment = struct.unpack_from("<4H2IH", raw, end + 4)
    if (disk or start_disk or local_count != count or count > MAX_ENTRIES
            or offset + length != end or end + 22 + comment != len(raw)):
        raise ValueError("Invalid or oversized ZIP directory.")
    for _ in range(count):
        if offset + 46 > end or raw[offset:offset + 4] != b"PK\x01\x02":
            raise ValueError("Invalid ZIP directory entry.")
        name, extra, note = struct.unpack_from("<3H", raw, offset + 28)
        offset += 46 + name + extra + note
    if offset != end:
        raise ValueError("ZIP directory count does not match its entries.")


# Fully validate a bounded ZIP before returning its filename-to-bytes mapping.
# Permit only ordinary files/directories and stored/deflated entries; reject links,
# encryption, path aliases and excess expansion. Directory headers and actual
# read sizes must agree; ZIP/decompression failures become consistent ValueErrors.
def read_archive(raw: bytes) -> dict[str, bytes]:
    if len(raw) > MAX_ARCHIVE_BYTES:
        raise ValueError("Compressed archive exceeds its size limit.")
    _check_directory(raw)
    files = {}
    paths = _Paths()
    total = 0
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            if len(archive.infolist()) > MAX_ENTRIES:
                raise ValueError("Archive has too many entries.")
            for member in archive.infolist():
                directory = member.is_dir()
                name = member.orig_filename.removesuffix("/") if directory else member.orig_filename
                paths.add(name, directory)
                kind = stat.S_IFMT(member.external_attr >> 16)
                if (kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                        or member.flag_bits & 1 or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or (directory and member.file_size)):
                    raise ValueError("Archive contains an unsupported entry.")
                total += member.file_size
                if total > MAX_EXPANDED_BYTES:
                    raise ValueError("Expanded archive exceeds its size limit.")
                if not directory:
                    with archive.open(member) as stream:
                        content = stream.read(member.file_size + 1)
                    if len(content) != member.file_size:
                        raise ValueError("ZIP entry size does not match its directory.")
                    files[name] = content
    except (zipfile.BadZipFile, zlib.error, EOFError, UnicodeError) as error:
        raise ValueError("Invalid ZIP archive.") from error
    return files


# Validate all archive contents first, then write only into an empty ordinary
# workspace directory. Create private subdirectories and open files exclusively
# with xb so existing files are never overwritten by extraction.
def unpack_archive(raw: bytes, destination: Path) -> None:
    files = read_archive(raw)
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.is_symlink() or any(destination.iterdir()):
        raise ValueError("Extract into an empty workspace directory.")
    for name, content in files.items():
        target = destination / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(content)


# Collect the result tree into a bounded ZIP for the API callback. Exact relative
# exclusions omit control files such as request.json; descriptor-relative traversal
# and O_NOFOLLOW reject symlink substitutions, while fstat rejects hard links and
# special files. Validate portable names and content sizes while reading, then
# check the finished ZIP size again after the central directory is written.
def pack_directory(directory: Path, exclude=None) -> bytes:
    """Collect regular files; excluded names are exact paths relative to directory."""
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Expected an ordinary archive directory.")
    excluded = set(exclude or ())
    paths = _Paths()
    total = 0
    encoded = BytesIO()

    # Propagate traversal errors instead of producing a misleading partial archive.
    def raise_error(error):
        raise error

    with zipfile.ZipFile(encoded, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for base, folders, names, parent_fd in os.fwalk(directory, onerror=raise_error):
            relative = Path(base).relative_to(directory)
            for folder in sorted(folders):
                info = os.stat(folder, dir_fd=parent_fd, follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode):
                    raise ValueError("Archive directory contains a link.")
                paths.add((relative / folder).as_posix(), True)
            for filename in sorted(names):
                name = (relative / filename).as_posix()
                paths.add(name, False)
                if name in excluded:
                    continue
                fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(fd)
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise ValueError("Archive contains a link or special file.")
                    if total + info.st_size > MAX_EXPANDED_BYTES:
                        raise ValueError("Expanded archive exceeds its size limit.")
                    content = stream.read(info.st_size + 1)
                    if len(content) != info.st_size:
                        raise ValueError("Archive input changed while it was read.")
                    total += len(content)
                    archive.writestr(name, content)
                if encoded.tell() > MAX_ARCHIVE_BYTES:
                    raise ValueError("Compressed archive exceeds its size limit.")
    if encoded.tell() > MAX_ARCHIVE_BYTES:
        raise ValueError("Compressed archive exceeds its size limit.")
    return encoded.getvalue()
