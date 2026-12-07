"""Chat commands shared by the local library and deployed PostgreSQL store."""

import argparse
import json
from pathlib import Path
import sys

from .contracts import read_json
from .library import ItemNotFound, Library, default_library_path


def main(argv=None, *, library=None):
    parser = argparse.ArgumentParser(description="Save and retrieve Information Hub JSON")
    if library is None:
        parser.add_argument("--store", type=Path,
                            default=default_library_path(),
                            help="Library directory (default: INFORMATION_HUB_STORE or data/hub/library in the workspace)")
    actions = parser.add_subparsers(dest="action", required=True)
    for name, description in (
        ("capture", "Save a prepared source and its attachments"),
        ("review", "Save the user's label edits or belief score"),
        ("search", "Return a JSON bundle of every matching item"),
        ("export", "Write a portable bundle with matching attachment files"),
    ):
        command = actions.add_parser(name, help=description)
        command.add_argument("input", type=Path, help="Request JSON file")
        if name == "capture":
            command.add_argument("--update-revision", type=int, metavar="N",
                                 help="Replace changed evidence as a new revision of the same item")
        if name == "export":
            command.add_argument("destination", type=Path, help="New export directory")
    actions.add_parser("get", help="Read the latest revision").add_argument("id_or_url")
    actions.add_parser("upgrade", help="Save a current-format revision of a legacy record").add_argument("id_or_url")
    actions.add_parser("tags", help="List all tags in use, their record counts, and vocabulary by level")
    server = actions.add_parser("serve", help="Open the library's local web backend")
    server.add_argument("--port", type=int, default=8787)
    server.add_argument("--open", action="store_true", help="Open the library in your browser")
    args = parser.parse_args(argv)
    lib = library if library is not None else Library(args.store)

    try:
        if args.action == "serve":
            from .server import serve
            serve(lib, args.port, args.open)
            return 0
        if args.action == "upgrade":
            result = lib.upgrade(args.id_or_url)
        elif args.action == "get":
            result = lib.latest(args.id_or_url)
            lib.verify_attachments([result])
        elif args.action == "tags":
            result = lib.tags()
        else:
            payload = read_json(args.input)
            if args.action == "capture":
                result = lib.capture(payload, args.input.parent, args.update_revision)
            elif args.action == "review":
                result = lib.review(payload)
            elif args.action == "export":
                result = lib.export(payload, args.destination)
            else:
                result = lib.search(payload)
                lib.verify_attachments(result["items"])
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0
    except ItemNotFound as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
