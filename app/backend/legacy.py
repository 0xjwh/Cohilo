"""Start the combined local research workspace."""

import argparse
import errno
from http.client import HTTPConnection, HTTPException
import json
from uuid import UUID
import webbrowser


def same_workspace(port, expected):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/status")
        response = connection.getresponse()
        return response.status == 200 and json.loads(response.read(2048)) == expected
    except (OSError, HTTPException, ValueError):
        return False
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(prog="python -m research_workspace", description=__doc__)
    parser.add_argument("--port", type=int, default=8790, help="loopback port (default 8790)")
    parser.add_argument("--open", action="store_true", help="open the workspace in your browser")
    parser.add_argument("--codex-thread", type=UUID, metavar="UUID",
                        help="link Valuation Desk to this project chat at startup")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")

    try:
        from .features.dashboard.domain.server import running_scheduler
        from .server import Stores, WorkspaceServer
    except ModuleNotFoundError as exc:
        if exc.name not in {"jsonschema", "referencing"}:
            raise
        parser.exit(1, "Install the workspace dependencies with python -m pip install -r requirements.txt.\n")

    stores = Stores.defaults()
    try:
        thread = str(args.codex_thread) if args.codex_thread else None
        server = WorkspaceServer(args.port, stores, codex_thread=thread)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            parser.exit(1, f"Could not open the local workspace: {exc}\n")
        if args.open and thread is None and same_workspace(args.port, stores.status()):
            webbrowser.open(f"http://127.0.0.1:{args.port}/")
            return
        parser.exit(1, f"Port {args.port} is in use. Stop its server or select another port with --port.\n")
    with server, running_scheduler(server.board):
        address = f"http://127.0.0.1:{server.server_port}/"
        print(f"Cohilo is running at {address}", flush=True)
        if args.open:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
