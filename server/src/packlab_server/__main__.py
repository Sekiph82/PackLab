"""Run the PackLab Server: ``python -m packlab_server --data DIR (--oidc FILE | --tokens FILE)``.

``--oidc`` names a JSON file: ``{"issuer", "audience", "jwks_uri" | "jwks_file", "role_claim",
"role_map": {"<IdP role>": "<PackLab role>"}, "service_accounts": {"<client id>": {"role": "<role>", "subject": "<IdP sub of that
client's service account>"}}}``.
With both, IdP tokens and the static token file are accepted side by side.
With PACKLAB_ERP_* set, released packaging is published to ERP in the background (see
``erp_publisher``).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .api import PackLabServer
from .auth import Authenticator, TokenRegistry
from .erp_publisher import from_env as erp_publisher_from_env
from .object_store import from_env as object_store_from_env
from .oidc import JwksCache, OidcAuthenticator, fetch_jwks
from .store import LibraryStore


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="packlab_server")
    parser.add_argument("--data", type=Path, default=os.environ.get("PACKLAB_SERVER_DATA"))
    parser.add_argument("--tokens", type=Path, default=os.environ.get("PACKLAB_SERVER_TOKENS"))
    parser.add_argument("--oidc", type=Path, default=os.environ.get("PACKLAB_SERVER_OIDC"))
    parser.add_argument("--host", default=os.environ.get("PACKLAB_SERVER_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("PACKLAB_SERVER_PORT", "8740"))
    )
    args = parser.parse_args(argv)
    if args.data is None or (args.tokens is None and args.oidc is None):
        parser.error("--data and --oidc and/or --tokens (or PACKLAB_SERVER_*) are required")
    registry = None if args.tokens is None else TokenRegistry.from_file(args.tokens)
    authenticator: Authenticator = (
        registry if args.oidc is None else oidc_from_file(args.oidc, registry)  # type: ignore[assignment]
    )
    try:  # PL-0503: only when PACKLAB_S3_ENDPOINT is set; checked before the socket binds
        mirror = object_store_from_env()
    except ValueError as error:
        parser.error(str(error))  # setting names only, never values
    store = LibraryStore(args.data, mirror=mirror)
    try:  # PL-0514: only when PACKLAB_ERP_BASE_URL is set; checked before the socket binds
        publisher = erp_publisher_from_env(store)
    except ValueError as error:
        store.close()
        parser.error(str(error))  # setting names only, never values
    server = PackLabServer((args.host, args.port), store, authenticator)
    if publisher is not None:
        publisher.start()
    print(f"packlab-server listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if publisher is not None:
            publisher.stop()
        store.close()


def oidc_from_file(path: Path, fallback: TokenRegistry | None) -> OidcAuthenticator:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if config.get("jwks_file"):
        jwks = JwksCache.static(json.loads(Path(config["jwks_file"]).read_text(encoding="utf-8")))
    else:
        uri = str(config["jwks_uri"])
        jwks = JwksCache(fetch=lambda: fetch_jwks(uri))
    return OidcAuthenticator(
        issuer=str(config["issuer"]),
        audience=str(config["audience"]),
        jwks=jwks,
        role_map=dict(config.get("role_map", {})),
        role_claim=str(config.get("role_claim", "roles")),
        service_accounts=dict(config.get("service_accounts", {})),
        fallback=fallback,
    )


if __name__ == "__main__":
    main()
