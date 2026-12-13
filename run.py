#!/usr/bin/env python3
"""Start the voice agent chat box.

    python run.py                # http://127.0.0.1:8000
    python run.py --port 5000    # another port
    python run.py --open         # also open the browser
"""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser

from app.llm import build_llm, load_dotenv
from app.server import create_server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Voice agent chat box")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="port (default 8000)")
    parser.add_argument("--open", action="store_true", help="open the browser after starting")
    args = parser.parse_args(argv)

    load_dotenv()
    llm = build_llm()
    try:
        server = create_server(args.host, args.port, llm)
    except OSError as exc:
        print("Could not bind %s:%s - %s" % (args.host, args.port, exc))
        print("Is the port already in use? Try: python run.py --port 8001")
        return 1

    url = "http://%s:%s" % (args.host if args.host != "0.0.0.0" else "127.0.0.1", args.port)
    print("Voice agent chat box")
    print("  brain   : %s" % llm.name)
    print("  address : %s" % url)
    print("  stop    : Ctrl+C", flush=True)
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
