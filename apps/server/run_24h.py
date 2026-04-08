from __future__ import annotations

import os

import uvicorn


if __name__ == "__main__":
    os.environ.setdefault("ARIA_SERVER_RUN_ALARM_WORKER", "true")
    host = os.getenv("ARIA_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("ARIA_SERVER_PORT", "8000"))
    uvicorn.run("apps.server.main:app", host=host, port=port, reload=False)
