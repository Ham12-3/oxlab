"""FastAPI application for the Relay public API."""

from fastapi import FastAPI

from relay.api.routers import admin, auth, keys, proxy_usage, scrape, web, whoami


def create_app() -> FastAPI:
    app = FastAPI(title="Relay API", version="0.1.0")

    @app.get("/healthz", tags=["ops"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    for module in (auth, keys, admin, whoami, proxy_usage, scrape, web):
        app.include_router(module.router)
    return app


app = create_app()
