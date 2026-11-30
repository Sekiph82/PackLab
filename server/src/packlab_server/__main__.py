"""Run the PackLab Server: ``python -m packlab_server --data DIR --tokens FILE``."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .api import PackLabServer
from .auth import TokenRegistry
from .store import LibraryStore


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="packlab_server")
    parser.add_argument("--data", type=Path, default=os.environ.get("PACKLAB_SERVER_DATA"))
    parser.add_argument("--tokens", type=Path, default=os.environ.get("PACKLAB_SERVER_TOKENS"))
    parser.add_argument("--host", default=os.environ.get("PACKLAB_SERVER_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("PACKLAB_SERVER_PORT", "8740"))
    )
    args = parser.parse_args(argv)
    if args.data is None or args.tokens is None:
        parser.error("--data and --tokens (or PACKLAB_SERVER_DATA/_TOKENS) are required")
    store = LibraryStore(args.data)
    server = PackLabServer((args.host, args.port), store, TokenRegistry.from_file(args.tokens))
    print(f"packlab-server listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()


if __name__ == "__main__":
    main()
