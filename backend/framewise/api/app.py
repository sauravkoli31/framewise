from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from framewise.config import get_settings
from framewise.api.auth import PasswordGate
from framewise.api.deps import get_engine
from framewise.api.security import HostOriginGuard
from framewise.api.routers import jobs as jobs_router
from framewise.db.readiness import DatabaseNotReady, check_database_readiness


def create_app(serve_spa: bool = True) -> FastAPI:
    settings = get_settings()
    engine = get_engine()
    check_database_readiness(engine)
    app = FastAPI(title="Framewise API", version="0.0.0")
    app.add_middleware(
        HostOriginGuard,
        allowed_origins={o.strip() for o in settings.allowed_origins.split(",")},
    )
    # Optional password gate (issue #8). Mounted ONLY when an operator sets
    # FRAMEWISE_PASSWORD_HASH — the default (unset) leaves the stack byte-for-byte
    # unchanged, so the local loopback UX and the whole test suite are unaffected.
    # Added AFTER HostOriginGuard, so it is the OUTERMOST middleware and auth is
    # checked first; liveness endpoints stay exempt (see PasswordGate).
    if settings.password_hash:
        app.add_middleware(PasswordGate, password_hash=settings.password_hash)

    @app.get("/api/health")
    def health():
        try:
            check_database_readiness(engine)
        except DatabaseNotReady:
            return JSONResponse(
                status_code=503,
                content={"ok": False, "data": {"status": "unavailable"}},
            )
        return {"ok": True, "data": {"status": "up"}}

    app.include_router(jobs_router.router, prefix="/api")

    from framewise.api.routers import sources as sources_router
    app.include_router(sources_router.router, prefix="/api")

    from framewise.api.routers import faces as faces_router
    app.include_router(faces_router.router, prefix="/api")

    from framewise.api.routers import people as people_router
    from framewise.api.routers import identity as identity_router
    from framewise.api.routers import videos as videos_router
    app.include_router(people_router.router, prefix="/api")
    app.include_router(identity_router.router, prefix="/api")
    app.include_router(videos_router.router, prefix="/api")

    from framewise.api.routers import stream as stream_router
    app.include_router(stream_router.router, prefix="/api")

    from framewise.api.routers import discovery as discovery_router
    app.include_router(discovery_router.router, prefix="/api")

    from framewise.api.routers import activity as activity_router
    app.include_router(activity_router.router, prefix="/api")

    from framewise.api.routers import system as system_router
    app.include_router(system_router.router, prefix="/api")

    from framewise.api.routers import progress as progress_router
    app.include_router(progress_router.router, prefix="/api")

    from framewise.api.routers import clustering as clustering_router
    app.include_router(clustering_router.router, prefix="/api")

    from framewise.api.routers import library as library_router
    app.include_router(library_router.router, prefix="/api")

    from framewise.api.routers import preview as preview_router
    app.include_router(preview_router.router, prefix="/api")

    from framewise.api.routers import ml_config as ml_config_router
    app.include_router(ml_config_router.router, prefix="/api")

    # Serve the built SPA (history fallback) when present. Registered AFTER the
    # API routes so /api/* and /openapi.json take precedence over the catch-all.
    # serve_spa=False is used by the API contract test so the static catch-all
    # doesn't shadow Starlette's proper 405+Allow handling on /api/* paths.
    static_override = settings.static_dir
    dist = Path(static_override) if static_override else Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if serve_spa and dist.exists():
        from fastapi.staticfiles import StaticFiles
        from starlette.exceptions import HTTPException as StarletteHTTPException

        class SPAStaticFiles(StaticFiles):
            """Serve built assets, but fall back to index.html on 404 so deep
            client routes (e.g. /review, /library/5) survive a refresh/bookmark.
            Unknown /api/* paths keep their JSON 404 (not the SPA shell).

            The index.html shell is served ``Cache-Control: no-cache`` so the browser
            always revalidates it and picks up a freshly-built bundle (whose hashed
            asset filenames change) without a manual hard-reload — otherwise the whole
            SPA can be served from browser cache and run stale code indefinitely. The
            hashed assets keep StaticFiles' default ETag caching (their names bust)."""
            async def get_response(self, path, scope):
                try:
                    response = await super().get_response(path, scope)
                except StarletteHTTPException as exc:
                    if exc.status_code == 404 and not (path == "api" or path.startswith("api/")):
                        response = await super().get_response("index.html", scope)
                    else:
                        raise
                if response.headers.get("content-type", "").startswith("text/html"):
                    response.headers["Cache-Control"] = "no-cache"
                return response

        app.mount("/", SPAStaticFiles(directory=dist, html=True), name="spa")
    return app
