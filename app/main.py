import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import auth
from app.providers import ProviderError
from app.routers import (
    portfolio,
    stocks,
    analytics,
    watchlist,
    alerts,
    ipo,
    mutualfunds,
    live,
    ai_prediction,
    screener,
    intelligence,
    research,
    data_health,
    limits,
    agent,
)
from app.scheduler import start_scheduler, shutdown_scheduler
from app.security import (
    ACCESS_COOKIE,
    COOKIE_SECURE,
    IS_PRODUCTION,
    REFRESH_COOKIE,
    csrf_ok,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("dalal_street.api")

# Every response from a model-driven endpoint carries this header, so any
# client (not only our dashboard) sees that it is not investment advice.
RESEARCH_PREFIXES = ("/prediction", "/screener", "/research", "/sentiment", "/analytics/regime")
RESEARCH_DISCLAIMER = (
    "Research demo, not investment advice. Outputs of experimental models on demo data, "
    "not recommendations to buy or sell."
)

# Browsers may call the API only from these sites. Set ALLOWED_ORIGINS in .env,
# comma-separated, for example: https://dalal-street-pro.vercel.app
ALLOWED_ORIGINS = [
    o.strip().rstrip("/")
    for o in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,https://dalal-street-pro.vercel.app",
    ).split(",")
    if o.strip()
]

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# These start a session, so there is no session yet to protect. SameSite cookies
# and the Origin check below still apply to them.
CSRF_EXEMPT = {"/auth/login", "/auth/register", "/auth/guest"}
MAX_BODY_BYTES = 1_000_000

# Interactive API docs are handy in development; hide them in production unless asked.
SHOW_DOCS = not IS_PRODUCTION or os.getenv("ENABLE_DOCS", "").lower() == "true"

app = FastAPI(
    title="Dalal Street Pro API",
    version="2.3.0",
    docs_url="/docs" if SHOW_DOCS else None,
    redoc_url="/redoc" if SHOW_DOCS else None,
    openapi_url="/openapi.json" if SHOW_DOCS else None,
)

for r in [
    auth.router,
    portfolio.router,
    stocks.router,
    analytics.router,
    watchlist.router,
    alerts.router,
    ipo.router,
    mutualfunds.router,
    live.router,
    ai_prediction.router,
    screener.router,
    intelligence.router,
    research.router,
    data_health.router,
    limits.router,
    agent.router,
]:
    app.include_router(r)


@app.on_event("startup")
def _on_startup():
    if IS_PRODUCTION and not COOKIE_SECURE:
        logger.warning("COOKIE_SECURE is off in production: session cookies could travel over plain HTTP.")
    start_scheduler()


@app.on_event("shutdown")
def _on_shutdown():
    shutdown_scheduler()


@app.exception_handler(ProviderError)
async def provider_unavailable(request, exc: ProviderError):
    """A data source that can't answer (for example Fyers not logged in today) is a 503, with the fix in the message."""
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """Log the details; tell the browser nothing about the internals."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})


def _security_headers(response, request: Request):
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    h.setdefault("Cross-Origin-Resource-Policy", "same-site")
    if not request.url.path.startswith(("/docs", "/redoc")):
        # The API only returns JSON: nothing in a response should ever run or load.
        h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if request.url.path.startswith("/auth"):
        h["Cache-Control"] = "no-store"
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    if proto == "https":
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


def _deny(status: int, detail: str, request: Request):
    response = JSONResponse(status_code=status, content={"detail": detail})
    _security_headers(response, request)
    return response


# Addresses like /stocks/ also answer as /stocks, inside the app, with no redirect.
# A redirect would send the browser to this server's own address, which the site's
# /api proxy (and its CSP) can't follow; and Vercel's proxy drops trailing slashes.
_SLASH_PATHS = None


def _slash_paths():
    global _SLASH_PATHS
    if _SLASH_PATHS is None:
        _SLASH_PATHS = {r.path for r in app.routes
                        if getattr(r, "path", "").endswith("/") and len(r.path) > 1 and "{" not in r.path}
    return _SLASH_PATHS


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    if request.method in UNSAFE_METHODS:
        # Reject oversized bodies before reading them.
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
            return _deny(413, "Request is too large.", request)

        # A browser always sends Origin on cross-site POSTs; refuse sites we don't know.
        origin = (request.headers.get("origin") or "").rstrip("/")
        if origin and origin not in ALLOWED_ORIGINS:
            return _deny(403, "Requests from this site are not allowed.", request)

        # Cookie sessions must prove the request came from our page (double-submit CSRF token).
        uses_cookie = ACCESS_COOKIE in request.cookies or REFRESH_COOKIE in request.cookies
        uses_bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
        if uses_cookie and not uses_bearer and request.url.path not in CSRF_EXEMPT and not csrf_ok(request):
            return _deny(403, "Security check failed. Refresh the page and try again.", request)

    path = request.scope["path"]
    if not path.endswith("/") and path + "/" in _slash_paths():
        request.scope["path"] = path + "/"

    response = await call_next(request)

    if request.url.path.startswith(RESEARCH_PREFIXES):
        response.headers["X-Research-Disclaimer"] = RESEARCH_DISCLAIMER
    _security_headers(response, request)
    return response


# Added last so it runs first: CORS answers preflight requests before the checks above.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
    max_age=600,
)


@app.get("/health", include_in_schema=False)
def health():
    """For Docker and the host's health checks: 200 when the database answers, 503 when it doesn't."""
    from app.database import query
    from app.providers import get_provider

    try:
        query("SELECT 1", fetch=True)
    except Exception:  # noqa: BLE001
        logger.exception("Health check: database unavailable")
        return JSONResponse(status_code=503, content={"status": "unhealthy", "database": "down"})
    return {"status": "ok", "database": "up", "data_provider": get_provider().name}


@app.get("/")
def root():
    return {
        "app": "Dalal Street Pro API",
        "version": "2.3",
        "docs": "/docs" if SHOW_DOCS else None,
        "disclaimer": "Portfolio tracker demo. Tax figures are estimates. AI features are a research demo, not investment advice.",
    }
