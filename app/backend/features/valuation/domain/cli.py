"""Start the local app or inspect a conversation from a project chat."""

import argparse
import errno
import json
import os
import sys
import threading
import uuid
import webbrowser
from pathlib import Path
from urllib.request import urlopen

from ..paths import default_data_root

from .workspace import Conflict, Workspace


def main(argv=None, *, workspace_factory=Workspace, workflow_factory=None, root=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8740, help="local HTTP port (default 8740)")
    parser.add_argument("--open", action="store_true", help="open the workspace in the default browser")
    parser.add_argument("--codex-thread", type=uuid.UUID, help="link a project conversation for Run in Codex")
    cli = parser.add_subparsers(dest="action")
    cli.add_parser("history", help="show saved records and their IDs")
    conv = cli.add_parser("conversation", help="read the browser chat for a record")
    conv.add_argument("record")
    stages = cli.add_parser("stages", help="inspect a record's stages, evidence and review decisions")
    stages.add_argument("record")
    review = cli.add_parser("review", help="apply a JSON stage review action from the project chat")
    review.add_argument("request", type=Path, help="JSON with record, stage, action and revision")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("Choose a local port between 0 and 65535.")
    inherited = os.environ.get("CODEX_THREAD_ID", "")
    try:
        inherited = str(uuid.UUID(inherited)) if inherited else None
    except ValueError:
        inherited = None
    # A read-only CLI lookup from another conversation must not rebind the app.
    link = str(args.codex_thread) if args.codex_thread else (inherited if not args.action else None)
    store = workspace_factory(root if root is not None else default_data_root(), link)
    if args.action == "history":
        print(json.dumps([{k: r[k] for k in ("id", "ticker", "date", "status", "title", "summary")}
                          for r in store.records()], indent=2))
        return
    if args.action == "conversation":
        try:
            store.get(args.record)
        except KeyError:
            parser.error("Unknown research record.")
        print(json.dumps(store.messages(args.record), ensure_ascii=False, indent=2))
        return
    if args.action in {"stages", "review"}:
        workflow = workflow_factory(store) if workflow_factory else store.stage_workflow()
        try:
            if args.action == "stages":
                result = workflow.snapshot(args.record)
            else:
                payload = json.loads(args.request.read_text(encoding="utf-8"))
                allowed = {"record", "stage", "action", "revision", "comment", "customization", "selections"}
                if not isinstance(payload, dict) or payload.keys() - allowed:
                    raise ValueError("The stage review request contains unknown fields.")
                result = workflow.update(
                    payload.get("record"), payload.get("stage"), payload.get("action"), payload.get("revision"),
                    comment=payload.get("comment", ""), customization=payload.get("customization"),
                    selections=payload.get("selections"),
                )
        except (OSError, ValueError, KeyError, Conflict) as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    from .server import LocalServer
    try:
        server = LocalServer(args.port, store)
    except OSError as exc:
        if args.open and exc.errno == errno.EADDRINUSE:
            url = f"http://127.0.0.1:{args.port}/"
            try:
                with urlopen(url + "api/health", timeout=2) as response:
                    same = json.load(response) == {"application": "EvaluationTool", "workspace": store.identifier}
                if same:
                    webbrowser.open(url)
                    return
            except (OSError, ValueError):
                pass
        sys.exit(f"Could not start the local app on port {args.port} ({exc.strerror}). Try --port 8741.")
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"EvaluationTool is running at {url}", flush=True)
    if args.open:
        threading.Timer(0.2, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
