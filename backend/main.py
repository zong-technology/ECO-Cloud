from contextlib import asynccontextmanager
import logging

import psutil
from fastapi import FastAPI, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import auth, system, ota, telemetry
from .boundary import Boundary, Metrics, error_body
from .common import ApiError, Config, ROOT, VERSION, init_control


def create_app(config: Config | None = None):
    from . import home_link
    from .deskbox.api import router as deskbox
    from .eco.api import router as eco
    from .intelligence.api import router as intelligence

    @asynccontextmanager
    async def lifespan(app):
        init_control(app.state.config)
        from .intelligence.management import load_registry
        try:
            app.state.ai_registry = load_registry(app.state.config.data_dir)
        except Exception:
            raise RuntimeError("服务器模型配置不可用，请核对目录、密钥与模型编号") from None
        from .intelligence.trial import Trial
        app.state.trial = Trial(app.state.config.data_dir)
        app.state.process = psutil.Process()
        app.state.process.cpu_percent()
        await home_link.startup_home(app)
        try:
            yield
        finally:
            app.state.trial.clear()
            await home_link.shutdown_home(app)

    app = FastAPI(
        title="Aveia Cloud",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = config or Config()
    app.state.metrics = Metrics()
    app.state.listeners = {}
    app.add_middleware(Boundary)

    @app.exception_handler(ApiError)
    async def handle(request, exc):
        if isinstance(request, WebSocket):
            await request.close(
                code=4401 if exc.status == 401 else 4403, reason=exc.code[:80]
            )
            return
        return JSONResponse(
            error_body(exc.code, exc.message, request.state.request_id),
            status_code=exc.status,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        fields = [".".join(str(v) for v in e["loc"]) for e in exc.errors()[:6]]
        return JSONResponse(
            error_body(
                "INVALID_INPUT",
                "请核对输入字段 " + "、".join(fields),
                request.state.request_id,
            ),
            status_code=422,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse(
            error_body(
                "HTTP_" + str(exc.status_code), "请求无法处理", request.state.request_id
            ),
            status_code=exc.status_code,
        )

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        rid = getattr(request.state, "request_id", "")
        logging.getLogger("eco.gateway").error(
            "request_id=%s error_type=%s", rid, type(exc).__name__
        )
        return JSONResponse(
            error_body("INTERNAL_ERROR", "服务处理失败", rid),
            status_code=500,
            headers={"X-Request-ID": rid},
        )

    for router in (
        auth.router,
        telemetry.router,
        system.router,
        home_link.router,
        eco,
        deskbox,
        intelligence,
        ota.router,
    ):
        app.include_router(router)
    dist = ROOT / "apps/dist"

    @app.get("/", include_in_schema=False)
    async def index():
        return RedirectResponse("/eco")

    async def shell():
        path = dist / "index.html"
        if not path.is_file():
            raise ApiError(503, "WEB_BUILD_REQUIRED", "请先运行前端构建")
        return FileResponse(path)

    for route in ("/eco", "/deskbox", "/admin"):
        app.add_api_route(route, shell, methods=["GET"], include_in_schema=False)

    @app.get("/sw.js", include_in_schema=False)
    async def worker():
        if not (dist / "sw.js").is_file():
            raise ApiError(404, "WORKER_MISSING", "前端尚未构建")
        return FileResponse(dist / "sw.js", media_type="application/javascript")

    app.mount(
        "/assets",
        StaticFiles(directory=dist / "assets", check_dir=False),
        name="assets",
    )
    return app


app = create_app()
