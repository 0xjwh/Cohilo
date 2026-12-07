"""Build a source-only release for transfer to a machine without a shared checkout."""

# Read the destination filename and optional development-mode flag from the command line.
import argparse
# Write a gzip-compressed stream around the tar archive.
import gzip
# Walk source directories and obtain file sizes from already opened descriptors.
import os
# Represent source and output paths without constructing platform-specific path strings manually.
from pathlib import Path
# Create portable tar members with explicitly chosen names, sizes and permissions.
import tarfile


# Find the workspace root from this script's location, regardless of the current shell directory.
ROOT = Path(__file__).resolve().parents[1]
# Always include these explicitly named build and startup inputs, even without an allowed suffix.
ENTRIES = (
    # Include Docker context rules, image recipe, service topology and the Python package entry point.
    ".dockerignore", "Dockerfile", "compose.yaml", "research_workspace/__init__.py",
    # Include HTTPS configuration, credential generation and first-start database initialization.
    "deploy/Caddyfile", "deploy/compose.https.yaml", "deploy/create_env.py", "deploy/init-database.sh",
    # Include the Linux worker installer/unit and coordinated backup/restore helper.
    "deploy/install_worker.sh", "deploy/research-worker.service", "deploy/recovery.sh",
    # Include the browser entry document and exact frontend dependency descriptions.
    "app/frontend/index.html", "app/frontend/package.json", "app/frontend/pnpm-lock.yaml",
    # Include package-manager workspace settings and TypeScript compiler settings.
    "app/frontend/pnpm-workspace.yaml", "app/frontend/tsconfig.json",
)
# Development checkouts need the public instructions, native launcher and CI recipe too.
# List these files individually: data/ and hidden directories must never become recursive source trees.
DEVELOPMENT_ENTRIES = (
    # Preserve repository instructions and the application map linked by the main README.
    "README.md", "AGENTS.md", "app/README.md",
    # Preserve the Finder-launchable native entry point; .command files receive executable archive permissions.
    "Open Cohilo.command", "Open Research Workspace.command",
    # Include this public workflow only, without copying any other hidden repository or account state.
    ".github/workflows/verify.yml", ".github/workflows/deploy-development.yml",
    # Keep the public ignore rules so a new guest Git checkout does not add generated private data.
    ".gitignore",
    # Explain storage layout without transferring any database, credential or financial evidence under data/.
    "data/README.md",
)
# Recursively inspect these source trees; this is an allowlist, not a copy of the whole workspace.
TREES = ("app/backend", "app/frontend/src", "app/frontend/scripts", "app/frontend/tests", "deploy")
# Only include known source/configuration/documentation suffixes from the recursive trees.
SOURCE_TYPES = {".py", ".sql", ".md", ".json", ".txt", ".lock", ".tsx", ".ts", ".mts",
                # Also permit JavaScript, browser assets, YAML and launcher/shell scripts used by this
                # project.
                ".cjs", ".mjs", ".js", ".html", ".css", ".yaml", ".command", ".sh"}
# Mark these shell entry points executable even if their local filesystem mode differs.
EXECUTABLES = {"deploy/install_worker.sh", "deploy/recovery.sh"}
# Skip caches, installed dependencies, build outputs, runtime data and private financial workbooks.
OMIT = {"__pycache__", "node_modules", "dist", "data", "archive", "StockValution"}


# Yield source paths lazily; development=True additionally supplies docs and backend test sources.
def release_files(*, development=False):
    # Add only named public development inputs; the writer still rejects missing files and symlinks.
    entries = (*ENTRIES, *DEVELOPMENT_ENTRIES) if development else ENTRIES
    # Convert each explicitly allowed relative filename to an absolute path and yield it.
    yield from (ROOT / relative for relative in entries)
    # Add the design catalogue/tree only for development archives.
    for tree in (*TREES, "design") if development else TREES:
        # Walk each permitted tree without following symlinked directories into unrelated locations.
        for folder, directories, files in os.walk(ROOT / tree, followlinks=False):
            # Wrap the currently visited directory as a Path for subsequent joining and comparisons.
            base = Path(folder)
            # Compute its workspace-relative location to recognize backend test directories below.
            relative = base.relative_to(ROOT)
            # Prune excluded/hidden directories in place so os.walk does not descend into them; sort
            # for stable output.
            directories[:] = sorted(d for d in directories if d not in OMIT and not d.startswith("."))
            # For a production package, recognize top-level backend and individual feature roots.
            if not development and (relative == Path("app/backend") or
                                    # A feature root is an immediate child of app/backend/features;
                                    # its tests may be omitted.
                                    relative.parent == Path("app/backend/features")):
                # Remove test subdirectories from production traversal; development packages retain
                # them.
                directories[:] = [d for d in directories if d != "tests"]
            # Visit filenames in a stable order so identical inputs produce a reproducible archive.
            for filename in sorted(files):
                # Join the current source directory with this individual filename.
                file = base / filename
                # Exclude hidden files and anything whose suffix is not in the source allowlist.
                if not filename.startswith(".") and file.suffix in SOURCE_TYPES:
                    # Yield this approved file to the archive writer; no file bytes are read here yet.
                    yield file


# Write a gzip/tar release to an already opened binary stream; callers choose where it goes.
def write_archive(stream, *, development=False):
    # Deduplicate files collected through explicit entries and recursive trees, then sort relative
    # paths.
    files = sorted({file.relative_to(ROOT) for file in release_files(development=development)})
    # Collect all parent directories except the root entry, so extracted permissions are predictable.
    directories = {parent for file in files for parent in file.parents if parent != Path(".")}
    # Explicit modes and parent entries let non-root containers read transferred source.
    # Omitting "." keeps the operator's private release-directory permissions intact.
    # Omit the original filename and fix gzip's timestamp at zero for reproducible compressed headers.
    with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as compressed:
        # Write an uncompressed tar stream into gzip, which supplies the compression layer.
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            # Emit parent directories in lexical order before writing their contained files.
            for directory in sorted(directories):
                # Create a tar header using forward-slash relative paths portable to Linux.
                member = tarfile.TarInfo(directory.as_posix())
                # Identify this header as a directory rather than a regular file.
                member.type = tarfile.DIRTYPE
                # Use 0755: the owner may write; everyone may read/traverse these source directories.
                member.mode = 0o755
                # Write the directory metadata; a directory has no file-content stream.
                archive.addfile(member)
            # Now process each deduplicated source file in the stable order computed above.
            for relative in files:
                # Resolve the selected relative filename back to its source on this machine.
                file = ROOT / relative
                # Reject symlinks and non-files instead of transferring link targets or special
                # devices.
                if file.is_symlink() or not file.is_file():
                    # Abort packaging with the offending path rather than producing a misleading
                    # release.
                    raise ValueError(f"Expected a regular release source file: {relative}")
                # Create a fresh file header instead of inheriting local ownership or timestamps.
                member = tarfile.TarInfo(relative.as_posix())
                # Use 0755 for launcher/approved shell executables and 0644 for ordinary source files.
                member.mode = 0o755 if member.name in EXECUTABLES or file.suffix == ".command" else 0o644
                # Open source bytes in binary mode so text encodings/newlines are not transformed.
                with file.open("rb") as source:
                    # Get the size from the opened file descriptor; tar requires a byte count before
                    # the content.
                    member.size = os.fstat(source.fileno()).st_size
                    # Write the header and stream those source bytes into the archive.
                    archive.addfile(member, source)


# CLI entry point: validate a new output path and remove any incomplete archive on failure.
def main():
    # Describe this command using the opening module description.
    parser = argparse.ArgumentParser(description=__doc__)
    # Require a destination path; its parent directory must already exist.
    parser.add_argument("output", type=Path, help="New .tar.gz destination outside the source tree")
    # Store True when --development is present; the default package is for application deployment.
    parser.add_argument("--development", action="store_true",
                        # Explain that this option includes the files needed to work and test in a
                        # separate checkout.
                        help="Include backend tests and design docs for a separate development checkout")
    # Parse the requested output and archive mode.
    args = parser.parse_args()
    # Normalize the destination to an absolute path, resolving existing symlinks.
    output = args.output.resolve()
    # Reject destinations at or inside the source tree to avoid packaging generated release artifacts.
    if ROOT == output or ROOT in output.parents:
        # Exit with a usage error before opening an unsafe output path.
        parser.error("Choose an output path outside the workspace.")
    # Create a new binary file exclusively: xb refuses to overwrite an existing archive.
    with output.open("xb") as stream:
        # Ensure both ordinary failures and interruptions trigger partial-output cleanup.
        try:
            # Build the archive using the selected production/development source set.
            write_archive(stream, development=args.development)
        # Catch BaseException so even a keyboard interruption cannot leave a seemingly complete
        # archive.
        except BaseException:
            # Remove the incomplete destination; the surrounding with block still closes its
            # descriptor.
            output.unlink()
            # Propagate the original failure so callers see packaging did not succeed.
            raise
    # Report only the final destination and size; no source content or credentials are printed.
    print(f"Created {output} ({output.stat().st_size:,} bytes).")


# Keep imports side-effect free; only direct script execution creates an output archive.
if __name__ == "__main__":
    # Run the argument-validation and archive-writing routine.
    main()
