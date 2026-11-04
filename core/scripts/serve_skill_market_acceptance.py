"""Opt-in isolated UI fixture: no requests go to an external marketplace."""
import argparse
import sys
from pathlib import Path

import pytest
import uvicorn

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "tests"))
from test_skill_market import upstream  # noqa: E402
from ruojing.app import app  # noqa: E402

patches = pytest.MonkeyPatch()
fixture = upstream.__wrapped__(patches)


@app.post("/api/fixture/market-next-version")
async def next_version():
    fixture["latest"] = "2.0.0"
    return {"fixture": "isolated synthetic data", "latest": fixture["latest"]}


@app.get("/api/fixture/market-requests")
async def request_summary():
    return {"fixture": "isolated synthetic data",
            "publications": sum(request.method == "POST" and request.url.path == "/api/v1/plugins"
                                for request, _ in fixture["requests"])}


if __name__ == "__main__":
    # The production app mounts the frontend at "/"; fixture-only routes must
    # precede that catch-all mount while retaining the creator middleware.
    fixture_routes = [route for route in app.router.routes if getattr(route, "path", "").startswith("/api/fixture/")]
    app.router.routes[:] = fixture_routes + [route for route in app.router.routes if route not in fixture_routes]
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
