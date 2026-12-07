"""Start the single-user React and FastAPI workspace on this computer."""

# Parse the desktop launcher's command-line flags and produce readable setup errors.
import argparse
# Identify the operating-system error for an already occupied listening port.
import errno
# Decode the small health response used to identify an existing workspace process.
import json
# Supply the default browser origin through process environment configuration.
import os
# Reserve a loopback listener before creating the app or importing any local data.
import socket
# Schedule browser opening without blocking the HTTP server startup.
import threading
# Open the configured workspace URL in the current computer's default browser.
import webbrowser
# Probe an existing local HTTP service with a short timeout and handle protocol failures.
from http.client import HTTPConnection, HTTPException
# Validate an explicitly supplied Codex conversation identifier as a UUID.
from uuid import UUID


# Return whether an existing listener is the same configured workspace, rather than some unrelated server.
def matches_running(port, identity):
    # Probe an anonymous, non-sensitive fingerprint before opening a running service.
    # Connect only to this computer's loopback address and bound the wait to three seconds.
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    # Run the operation while handling expected errors in the matching except/finally block.
    try:
        # Ask for the anonymous health fingerprint; no operator password or database information is sent.
        conn.request("GET", "/health/live")
        # Read the response headers before deciding whether the health result can match.
        response = conn.getresponse()
        # Accept only HTTP 200 and the expected identity, limiting the response body read to 1 KiB.
        return response.status == 200 and json.loads(response.read(1024)).get("instance") == identity
    # Treat connection failures, invalid JSON and unexpected response shapes as a non-matching server.
    except (OSError, HTTPException, ValueError, AttributeError):
        # Tell the caller not to reopen this unknown listener as its own workspace.
        return False
    # Close the probe connection even after errors or an early return.
    finally:
        # Release the probe socket.
        conn.close()


# Launch the native web application; this entry point does not create or remote-control a desktop VM.
def main():
    # Name the documented CLI and reuse the module description in its help output.
    parser = argparse.ArgumentParser(prog="python -m research_workspace", description=__doc__)
    # Allow a different local TCP port; use the normal workspace port when omitted.
    parser.add_argument("--port", type=int, default=8790)
    # Enable browser opening only when requested by this flag or the double-click launcher.
    parser.add_argument("--open", action="store_true", help="open the browser when ready")
    # Accept an optional validated thread identifier for the application's conversation integration.
    parser.add_argument("--codex-thread", type=UUID, help="explicitly link the Valuation Desk to a chat")
    # Read and validate the supplied flags before starting services.
    args = parser.parse_args()
    # Require a real usable TCP port number rather than zero or an out-of-range integer.
    if not 1 <= args.port <= 65535:
        # Print an argument error and exit before creating database or app state.
        parser.error("Choose a port between 1 and 65535.")
    # Run the operation while handling expected errors in the matching except/finally block.
    try:
        # Import the shared FastAPI factory used by the deployed application too.
        from .application import create_app
        # Import the helper that selects an external database or manages local macOS PostgreSQL.
        from .desktop import database_environment
        # Load the guarded initial import of recognized local source stores.
        from .manage import import_local_once
        # Load environment validation and storage/origin selection.
        from .settings import Settings
        # Load the ASGI HTTP server after parsing help/arguments so missing packages yield a clear setup message.
        import uvicorn
    # Convert a missing backend dependency into a setup instruction.
    except ImportError as exc:
        # Exit unsuccessfully and identify the missing module without starting a partial application.
        parser.exit(1, f"Install dependencies using the setup in README.md ({exc.name}).\n")
    # Default to a browser origin matching the chosen port while honoring an explicit existing configuration.
    os.environ.setdefault("WORKSPACE_ORIGIN", f"http://127.0.0.1:{args.port}")
    # Run the operation while handling expected errors in the matching except/finally block.
    try:
        # Hold the chosen database environment and server socket for the complete application lifetime.
        with database_environment() as managed, socket.socket() as sock:
            # Validate credentials, storage roots, origin and job configuration before serving traffic.
            settings = Settings.from_env()
            # Permit normal restart after a closed listener without bypassing an actively bound port.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # Attempt to reserve the port before application initialization and imports.
            try:
                # Bind only loopback, keeping this native launcher off public/LAN interfaces.
                sock.bind(("127.0.0.1", args.port))
            # Inspect the bind failure and distinguish an existing listener from other system errors.
            except OSError as exc:
                # If another process already owns the port, decide whether it is safe to reopen it.
                if exc.errno == errno.EADDRINUSE:
                    # Reuse only an identity-matching instance when merely opening its browser, not changing a thread link.
                    if args.open and not args.codex_thread and matches_running(args.port, settings.identity):
                        # Open the existing workspace without creating another application process.
                        webbrowser.open(settings.origin)
                        # Leave through the context managers so this launch's resources are cleaned up.
                        return
                    # Refuse an unknown/conflicting listener and explain the two supported remedies.
                    parser.exit(1, f"Port {args.port} is occupied. Close that server or choose --port.\n")
                # Propagate any other socket error to the outer operator-friendly handler.
                raise
            # Initialize the real application and pass the explicit conversation link if provided.
            app = create_app(settings, thread_id=args.codex_thread)
            # Only a locally managed Mac database performs recognized first-start imports automatically.
            if managed:
                # Import local sources through the existing guarded migration marker; external databases use explicit imports.
                import_local_once(settings)
            # Begin accepting connections on the previously reserved socket.
            sock.listen()
            # Schedule the browser only when requested; the command-line server can also run without a browser.
            if args.open:
                # Open after a short delay to allow startup; this delay is not a readiness-health-check guarantee.
                threading.Timer(0.4, webbrowser.open, args=(settings.origin,)).start()
            # Print the URL immediately so the operator can navigate manually.
            print(f"Cohilo is running at {settings.origin}", flush=True)
            # Run the app without request access logs or trusting forwarded proxy headers in this direct local mode.
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, proxy_headers=False))
            # Serve using the already bound socket until shutdown; the enclosing contexts then clean up.
            server.run(sockets=[sock])
    # Present configuration, filesystem/network and expected lifecycle failures as readable command errors.
    except (ValueError, OSError, RuntimeError) as exc:
        # Exit unsuccessfully with the original error message instead of a full traceback for expected failures.
        parser.exit(1, f"{exc}\n")


# Run the CLI when invoked as a module/script, without starting a server merely on import.
if __name__ == "__main__":
    # Dispatch to argument parsing and the controlled application lifecycle.
    main()
