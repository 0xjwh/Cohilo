"""PostgreSQL revision storage for the existing capture, review and export workflows."""

import errno
from pathlib import Path
from tempfile import NamedTemporaryFile

import psycopg
from psycopg.types.json import Jsonb

from .domain.contracts import read_json, validate
from .domain.library import ID, REVISION_FILE, ItemNotFound, Library, digest_file, item_id
from .domain.record_files import materialize_record_files


class PostgresLibrary(Library):
    """Immutable structured revisions in PostgreSQL and verified blobs on a volume."""

    def __init__(self, dsn, blob_root):
        super().__init__(blob_root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.dsn = dsn

    def first_revision_exists(self, identity):
        with psycopg.connect(self.dsn) as db:
            return db.execute("SELECT 1 FROM hub_revisions WHERE hub_id=%s AND revision=1",
                              (identity,)).fetchone() is not None

    def original_revision(self, identity, revision_num):
        with psycopg.connect(self.dsn) as db:
            row = db.execute("SELECT document FROM hub_revisions WHERE hub_id=%s AND revision=%s",
                             (identity, revision_num)).fetchone()
        if row is None:
            raise ItemNotFound(f"No saved revision {revision_num} for {identity}")
        return row[0]

    def latest(self, key, *, materialize=True):
        identity = key if ID.fullmatch(key) else item_id(key)
        with psycopg.connect(self.dsn) as db:
            row = db.execute("SELECT revision, document FROM hub_revisions WHERE hub_id=%s "
                             "ORDER BY revision DESC LIMIT 1", (identity,)).fetchone()
        if row is None:
            raise ItemNotFound(f"No saved item for {key}")
        return self.record_view(row[1], identity, row[0], materialize=materialize)

    def items(self):
        with psycopg.connect(self.dsn) as db:
            rows = db.execute("SELECT DISTINCT ON (hub_id) hub_id, revision, document FROM hub_revisions "
                              "ORDER BY hub_id, revision DESC")
            for identity, revision, document in rows:
                yield self.record_view(document, identity, revision, materialize=False)

    def save_revision(self, record, stage):
        validate("record", record)
        with psycopg.connect(self.dsn) as db:
            result = db.execute("INSERT INTO hub_revisions (hub_id, revision, document) VALUES (%s, %s, %s) "
                                "ON CONFLICT DO NOTHING", (record["id"], record["revision"], Jsonb(record)))
            if result.rowcount != 1:
                # The base capture/review operations translate collision into their domain conflict.
                raise FileExistsError(f"Revision {record['revision']} already exists.")
        materialize_record_files(self, record)

    @staticmethod
    def _copy_blob(original, target):
        with NamedTemporaryFile(dir=target.parent, prefix=".blob-") as staged:
            if digest_file(original, staged) != target.name:
                raise ValueError(f"Source blob failed SHA-256 verification: {target.name}")
            staged.flush()
            Library.install_blob(staged.name, target)

    def install_blob(self, staged, target):
        try:
            super().install_blob(staged, target)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            # blobs/ can be its own volume. Publish from a verified temp file on that volume.
            self._copy_blob(staged, target)

    def _import_blob(self, source, attachment):
        if attachment["status"] != "available":
            return
        relative = attachment["blob_path"]
        original = source.root / relative
        target = self.root / relative
        if original.resolve() != original or target.resolve() != target:
            raise ValueError("Hub import requires regular files within the selected libraries.")
        target.parent.mkdir(exist_ok=True, parents=True)
        self._copy_blob(original, target)

    def import_library(self, source_library: Path):
        """Import all original revisions per item in one transaction, retaining earlier versions."""
        source = Library(source_library)
        if not source.root.is_dir():
            raise FileNotFoundError(f"Source library is missing: {source.root}")
        added = unchanged = 0
        for folder in sorted(source.records.glob("ih_*")):
            if not ID.fullmatch(folder.name):
                continue
            files = sorted((p for p in folder.glob("*.json") if REVISION_FILE.fullmatch(p.name)),
                           key=lambda p: int(p.stem))
            with psycopg.connect(self.dsn) as db:
                for expected, path in enumerate(files, 1):
                    if path.resolve() != path or int(path.stem) != expected:
                        raise ValueError(f"Uncontained or missing revision in {folder.name} at {expected}")
                    original = read_json(path)
                    record = source.record_view(original, folder.name, expected, materialize=False)
                    for attachment in record["attachments"]:
                        self._import_blob(source, attachment)
                    result = db.execute(
                        "INSERT INTO hub_revisions (hub_id, revision, document) VALUES (%s,%s,%s) "
                        "ON CONFLICT DO NOTHING", (folder.name, expected, Jsonb(original)),
                    )
                    if result.rowcount:
                        added += 1
                    else:
                        saved = db.execute("SELECT document FROM hub_revisions WHERE hub_id=%s AND revision=%s",
                                           (folder.name, expected)).fetchone()
                        if saved[0] != original:
                            raise ValueError(f"Conflicting content for {folder.name} revision {expected}")
                        unchanged += 1
        return {"inserted_revisions": added, "unchanged_revisions": unchanged}
