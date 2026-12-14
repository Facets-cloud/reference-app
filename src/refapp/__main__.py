"""Entry point: `refapp api|worker|cron|migrate`. One image, role picked by the command."""

from __future__ import annotations

import logging
import sys


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    role = sys.argv[1] if len(sys.argv) > 1 else "api"
    if role == "api":
        import uvicorn

        from .config import settings

        uvicorn.run(
            "refapp.api:app",
            host="0.0.0.0",
            port=settings().port,
            proxy_headers=True,
            forwarded_allow_ips="*",
        )
    elif role == "worker":
        from .worker import run

        run()
    elif role == "cron":
        from .cron import run

        run()
    elif role == "migrate":
        from . import db

        db.migrate()
    else:
        sys.exit(f"unknown role {role!r}; use api | worker | cron | migrate")


if __name__ == "__main__":
    main()
