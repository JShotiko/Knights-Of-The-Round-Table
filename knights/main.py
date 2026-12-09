from __future__ import annotations
import os
from pathlib import Path
import uvicorn
from knights.storage.db import Database
from knights.storage.settings import load_settings, load_secrets
from knights.storage.pricing import load_pricing
from knights.web.app import LOOPBACK_HOSTS, build_app


def main() -> None:
    data_dir = Path(os.environ.get("KNIGHTS_DATA", "data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    settings = load_settings(data_dir / "settings.toml")
    secrets = load_secrets(data_dir / "secrets.env")
    pricing = load_pricing(data_dir / "pricing.toml")

    db = Database(data_dir / "sessions.db")
    db.init_schema()
    # Nothing survives a restart, so any session still "running" is dead.
    db.mark_running_interrupted()

    host = os.environ.get("KNIGHTS_HOST", "127.0.0.1")
    port = int(os.environ.get("KNIGHTS_PORT", "7777"))
    # A wildcard bind (Docker's 0.0.0.0) is reached via 127.0.0.1:7777.
    # To use it from another machine, set KNIGHTS_HOST to that address.
    allowed_hosts = LOOPBACK_HOSTS | ({host} - {"0.0.0.0", "::"})

    app = build_app(
        db=db,
        settings=settings,
        secrets=secrets,
        pricing=pricing,
        data_dir=data_dir,
        allowed_hosts=allowed_hosts,
        price_sync=True,
    )
    if host not in ("127.0.0.1", "localhost", "::1"):
        # Knights has no auth/CSRF — DELETE and POST endpoints are wide open.
        # Binding to a non-loopback interface exposes them to anything that
        # can reach the host. Keep this an explicit warning, not a refusal,
        # so power users can still bind to a tailnet/LAN if they understand.
        import sys
        sys.stderr.write(
            f"\n!! WARNING: KNIGHTS_HOST={host!r} binds to a non-loopback address.\n"
            "   Knights has no authentication. Anyone who can reach this host "
            "can run sessions, edit settings, and delete data.\n"
            "   Set KNIGHTS_HOST=127.0.0.1 (the default) for localhost-only.\n\n"
        )
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
