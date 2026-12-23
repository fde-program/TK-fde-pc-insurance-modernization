"""Show what happens when the assistant can't read something (W3-08, W3-10).

Usage, beside the normal app, on the same database:
    uv run python -m scripts.demo_failed_run      # http://127.0.0.1:8766/claims/JVM-CL-260016

It starts a second copy of the app on this computer only, where one thing is broken: the
assistant's evidence lookup. Nothing in the app itself can switch this on, and stopping this copy
(Ctrl+C) puts everything back. The failed run is saved like any other, so the normal app lists it
under "Earlier runs".
"""

from __future__ import annotations

import os

import uvicorn

from app.modernization.claim_tools import ClaimLookups

PORT = 8766


def unreadable(self: ClaimLookups):
    raise ConnectionError("Demo: the evidence can't be read.")


def main() -> None:
    from app.main import app

    ClaimLookups._evidence = unreadable  # this process only
    port = int(os.getenv("LOSS_DESK_DEMO_PORT", str(PORT)))
    print("DEMO COPY: the assistant can't read evidence here. Press Ctrl+C to stop.")
    print(f"Open http://127.0.0.1:{port}/claims/JVM-CL-260016 and prepare the next step.")
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
