"""Chat and command-line entry point for the Dashboard app."""
import argparse
import json
import sys
from pathlib import Path

from .engine import configurations, create, refresh, save_configuration, verify_source
from .proposal import propose
from .server import refresh_many, serve, tick
from .sources import fetch_page, links_from_page
from .store import Store, default_db_path


def read_json(path):
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None, *, store=None):
    parser = argparse.ArgumentParser(description=__doc__)
    if store is None:
        parser.add_argument("--db", default=default_db_path())
    cmds = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ["board", "tick", "configurations"]:
        cmds.add_parser(cmd)
    for cmd in ["changes", "history", "get"]:
        cmds.add_parser(cmd).add_argument("id")
    p = cmds.add_parser("refresh")
    p.add_argument("id", nargs="?", help="Omit to refresh every watch")
    for name, help_text in (("save", "Validate and save a new configuration"),
                            ("create", "Register a watch for its first refresh")):
        p = cmds.add_parser(name, help=help_text)
        p.add_argument("definition", nargs="?", default="-", help="JSON file or - for stdin")
    p = cmds.add_parser("propose", help="Build a draft using public HTML and a monitoring request")
    p.add_argument("url_or_question", help="Question alone, or a source URL followed by a description")
    p.add_argument("intent", nargs="?", help="What to monitor on the supplied URL")
    p = cmds.add_parser("update", help="Revalidate every configured source before replacing the active definition")
    p.add_argument("id")
    p.add_argument("revision", help="Revision from the configurations command")
    p.add_argument("definition", nargs="?", default="-", help="Definition JSON file or stdin")
    p = cmds.add_parser("verify-source")
    p.add_argument("id")
    p.add_argument("definition", nargs="?", default="-", help="Candidate source JSON file or stdin")
    p = cmds.add_parser("inspect", help="Show public HTML or visible links to configure a watch")
    p.add_argument("url")
    p.add_argument("--links", action="store_true")
    p = cmds.add_parser("schedule")
    p.add_argument("id")
    p.add_argument("interval", help="Minutes, or off")
    p = cmds.add_parser("move")
    p.add_argument("id")
    p.add_argument("x", type=int)
    p.add_argument("y", type=int)
    cmds.add_parser("read").add_argument("notice_id", type=int)
    p = cmds.add_parser("evidence", help="Write the exact saved publisher response to stdout")
    p.add_argument("sha256")
    p = cmds.add_parser("serve")
    p.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if args.cmd == "propose":
        url = args.url_or_question if args.intent is not None else None
        question = args.intent if url else args.url_or_question
        print(json.dumps(propose(url, question), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "inspect":
        page = fetch_page(args.url)
        result = {k: page[k] for k in ("url", "fetched_at", "sha256")}
        result.update({"links": links_from_page(page)} if args.links else {"html": page["html"]})
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if store is None:
        store = Store(args.db)
    failed = False
    if args.cmd == "serve":
        serve(store, args.port)
        return 0
    if args.cmd == "evidence":
        sys.stdout.buffer.write(store.snapshot(args.sha256))
        return 0
    if args.cmd == "board":
        store.check_calendar()
        result = store.board()
    elif args.cmd == "get":
        result = store.get(args.id)
    elif args.cmd == "create":
        result = create(store, read_json(args.definition))
    elif args.cmd == "save":
        result = save_configuration(store, read_json(args.definition))
    elif args.cmd == "configurations":
        result = configurations(store)
    elif args.cmd == "update":
        result = save_configuration(store, read_json(args.definition), key=args.id, revision=args.revision)
    elif args.cmd == "verify-source":
        result = verify_source(store, args.id, read_json(args.definition))
    elif args.cmd == "changes":
        result = store.changes(args.id)
    elif args.cmd == "history":
        result = store.history(args.id)
    elif args.cmd == "move":
        result = store.move(args.id, args.x, args.y)
    elif args.cmd == "schedule":
        current = next((c for c in configurations(store) if c["id"] == args.id), None)
        if current is None:
            raise KeyError("Unknown monitor: " + args.id)
        definition = current["definition"]
        definition["config"]["interval_minutes"] = None if args.interval == "off" else int(args.interval)
        result = save_configuration(store, definition, key=args.id, revision=current["revision"])
    elif args.cmd == "read":
        result = store.read_notice(args.notice_id)
    elif args.cmd == "tick":
        result = tick(store)
        failed = any(r["status"] == "error" for r in result)
    elif args.cmd == "refresh":
        if args.id:
            result = refresh(store, args.id)
            failed = result["status"] == "error"
        else:
            result = refresh_many(store, [m["id"] for m in store.board()["monitors"]])
            failed = any(r["status"] == "error" for r in result)
        store.check_calendar()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(failed)
