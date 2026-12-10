"""Local-only API and a single, locked owner of every simulation trajectory."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
import math
import os
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import urlsplit
import uuid
import zipfile

import numpy as np
from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tanksim import __version__
from tanksim.config import default_config, load_config
from tanksim.io.export import clean_json, export_dataset
from tanksim.sim.runner import Runner


PACKAGE = Path(__file__).resolve().parents[1]
WEB = PACKAGE / "web"
TAIL_FIELDS = ("t", "target_state", "target_projection", "source_state", "fine_observation", "coarse_observation", "u_target")


def _local_origin(origin: str | None, host: str) -> bool:
    if origin is None:
        return True  # Non-browser clients do not send Origin.
    try:
        parsed = urlsplit(origin)
        return parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost", "::1") and parsed.netloc == host
    except ValueError:
        return False


class Owner:
    """The worker computes ticks; clients only observe bounded snapshots."""

    def __init__(self, config=None):
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.worker = None
        self.runner = Runner(config)
        self.run_id = uuid.uuid4().hex
        self.status = "completed" if self.runner.done else "paused"
        self.speed = 1.0
        self.error = None
        self.remaining_steps = None

    def _check_id(self, run_id):
        if run_id != self.run_id:
            raise HTTPException(409, "run_id 已过期；请刷新当前运行")

    def reset(self, config, run_id):
        with self.lock:
            self._check_id(run_id)
        candidate = Runner(load_config(config))
        with self.lock:
            # Another client may have reset while this configuration was validated.
            self._check_id(run_id)
            self.runner = candidate
            self.run_id = uuid.uuid4().hex
            self.status = "completed" if candidate.done else "paused"
            self.speed = 1.0
            self.error = None
            self.remaining_steps = None
            return self.snapshot()

    def control(self, body):
        with self.lock:
            self._check_id(body.get("run_id"))
            action = body.get("action")
            if action == "speed":
                speed = body.get("speed")
                if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed) or not 1 <= speed <= 200:
                    raise ValueError("倍速须为1至200的有限数值")
                self.speed = float(speed)
            elif action == "pause":
                if self.status == "running":
                    self.status = "paused"
            elif action in ("run", "step", "batch"):
                if self.status in ("completed", "error"):
                    raise HTTPException(409, "运行已结束或出错，请重置后继续")
                if action == "run":
                    self.remaining_steps = None
                    self.status = "running"
                elif action == "step":
                    if self.status != "paused":
                        raise HTTPException(409, "单步只能在暂停时执行")
                    if type(body.get("steps", 1)) is not int or body.get("steps", 1) != 1:
                        raise ValueError("单步只推进1步；多步请使用 batch")
                    try:
                        self.runner.step(1)
                    except Exception as exc:
                        self.status = "error"
                        self.error = f"{type(exc).__name__}: {exc}"
                    else:
                        if self.runner.done:
                            self.status = "completed"
                else:
                    if self.status != "paused":
                        raise HTTPException(409, "批量推进只能在暂停时开始")
                    steps = body.get("steps", 1000)
                    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 100000:
                        raise ValueError("批量步数须为1至100000的整数")
                    self.remaining_steps = steps
                    self.status = "running"
            else:
                raise ValueError("未知控制命令")
            return self.snapshot()

    def advance(self, count=64):
        """Compute at most 64 ticks under the lock; used by worker and tests."""
        with self.lock:
            if self.status != "running":
                return 0
            count = min(64, max(0, int(count)))
            if self.remaining_steps is not None:
                count = min(count, self.remaining_steps)
            start = self.runner.tick
            try:
                self.runner.step(count)
            except Exception as exc:
                self.status = "error"
                self.error = f"{type(exc).__name__}: {exc}"
                return self.runner.tick - start
            advanced = self.runner.tick - start
            if self.remaining_steps is not None:
                self.remaining_steps -= advanced
            if self.runner.done:
                self.status = "completed"
            elif self.remaining_steps == 0:
                self.status = "paused"
            return advanced

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        self.stop_event.clear()
        self.worker = threading.Thread(target=self._work, name="tanksim-owner", daemon=True)
        self.worker.start()

    def close(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=2)

    def _work(self):
        previous = time.monotonic()
        credit = 0.0
        last_id = self.run_id
        while not self.stop_event.wait(.01):
            now = time.monotonic()
            with self.lock:
                if self.status != "running" or last_id != self.run_id:
                    credit = 0.0
                elif self.remaining_steps is not None:
                    # Explicit batch generation runs as fast as possible, in bounded blocks.
                    credit = 64.0
                else:
                    credit = min(128., credit + min(now - previous, 1.) * self.speed / self.runner.config["dt"])
                last_id = self.run_id
                if self.status == "running" and credit >= 1:
                    credit -= self.advance(int(credit))
            previous = now

    def snapshot(self, window=300., limit=1000):
        with self.lock:
            runner = self.runner
            n = len(runner.rows)
            start = 0 if window == 0 else max(0, math.ceil((runner.t - window) / runner.config["dt"] - 1e-9))
            start = min(start, n - 1)
            indices = np.arange(start, n) if n - start <= limit else np.linspace(start, n - 1, limit, dtype=int)
            tail = {key: [runner.rows[i][key] for i in indices] for key in TAIL_FIELDS}
            latest = runner.rows[-1]
            return clean_json(dict(
                run_id=self.run_id, status=self.status, t=runner.t, duration=runner.config["duration"],
                dt=runner.config["dt"], speed=self.speed, total_records=n, latest=latest, tail=tail,
                flow=dict(outlet=runner.p.a * np.sqrt(2 * runner.p.g * runner.x), pump=runner.p.k * latest["u_target"]),
                error=self.error, remaining_steps=self.remaining_steps,
                coarse_domain="target_virtual_sensor" if runner.z is None else "independent_source",
                display_decimated=len(indices) < n - start,
            ))

    def event(self, body):
        with self.lock:
            self._check_id(body.get("run_id"))
            if not isinstance(body.get("set"), dict):
                raise ValueError("set 须为参数对象")
            if self.status in ("completed", "error"):
                raise HTTPException(409, "运行已结束，请重置后设置事件")
            event = {"time": min((self.runner.tick + 1) * self.runner.config["dt"], self.runner.config["duration"]),
                     "domain": body.get("domain", "target"), "set": body.get("set", {})}
            self.runner.schedule_event(event)
            return {"run_id": self.run_id, "event": clean_json(event), "state": self.snapshot()}

    def dataset(self, run_id):
        with self.lock:
            self._check_id(run_id)
            return self.runner.dataset()


def _presets():
    labels = {
        "p_minus": ("P− 最小相位", "两泵独立 PRBS，目标下层与粗尺度虚拟传感器"),
        "p_plus": ("P+ 非最小相位", "使用独立泵增益和解析参考稳态"),
        "transfer_mismatch": ("独立源域失配", "固定10%孔径/泵增益失配，独立源观测不作为目标观测融合"),
        "sparse_fine": ("稀疏细观测", "细观测5秒、粗观测1秒；单测h1的弱可观测基线"),
    }
    paths = sorted((PACKAGE / "configs").glob("*.yaml"))
    values = [(p.stem, load_config(p)) for p in paths] if paths else [(name, default_config(name)) for name in ("p_minus", "p_plus")]
    return {"items": [{"id": name, "name": labels.get(name, (name, ""))[0], "description": labels.get(name, (name, ""))[1], "config": config} for name, config in values]}


def create_app(config=None, background=True):
    owner = Owner(config)

    @asynccontextmanager
    async def lifespan(application):
        if background:
            owner.start()
        try:
            yield
        finally:
            owner.close()

    # FastAPI's default docs pages fetch CDN JavaScript; keep this app offline.
    app = FastAPI(title="水箱跨尺度仿真", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.owner = owner
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not _local_origin(request.headers.get("origin"), request.headers.get("host", "")):
            return JSONResponse({"detail": "仅允许本机同源网页访问"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ValueError)
    async def value_error(request: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.get("/api/health")
    def health():
        return {"app": "tanksim", "version": __version__}

    @app.get("/api/state")
    def state(window: float = Query(300, ge=0, le=1e7), limit: int = Query(1000, ge=1, le=1000)):
        return owner.snapshot(window, limit)

    @app.get("/api/config")
    def get_config():
        with owner.lock:
            return clean_json(deepcopy(owner.runner.config))

    @app.get("/api/model")
    def get_model():
        with owner.lock:
            return clean_json(owner.runner._model())

    @app.get("/api/presets")
    def presets():
        return clean_json(_presets())

    @app.post("/api/reset")
    def reset(body: dict = Body(...)):
        if not isinstance(body.get("config"), dict):
            raise ValueError("config 须为配置对象")
        try:
            return owner.reset(body["config"], body.get("run_id"))
        except (KeyError, TypeError) as exc:
            raise ValueError(f"配置结构无效：{exc}") from exc

    @app.post("/api/control")
    def control(body: dict = Body(...)):
        return owner.control(body)

    @app.post("/api/event")
    def event(body: dict = Body(...)):
        try:
            return owner.event(body)
        except (KeyError, TypeError) as exc:
            raise ValueError(f"事件配置结构无效：{exc}") from exc

    @app.get("/api/export")
    def export(format: str, run_id: str):
        if format not in ("json", "npz", "mat", "csv"):
            raise ValueError("导出格式须为 json/npz/mat/csv")
        dataset = owner.dataset(run_id)
        local_tmp = Path(os.environ.get("TANKSIM_TMPDIR", PACKAGE.parent / ".tmp"))
        local_tmp.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="tanksim-export-", dir=local_tmp) as folder:
            output = export_dataset(dataset, Path(folder) / f"data.{format}")
            if format == "csv":
                archive = Path(folder) / "data.zip"
                with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
                    z.write(output, "data.csv")
                    z.write(output.with_suffix(".meta.json"), "data.meta.json")
                data, extension, media = archive.read_bytes(), "zip", "application/zip"
            else:
                data, extension = output.read_bytes(), format
                media = "application/json" if format == "json" else "application/octet-stream"
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="tanksim-{run_id[:8]}.{extension}"', "Cache-Control": "no-store"})

    @app.websocket("/ws")
    async def stream(websocket: WebSocket):
        if not _local_origin(websocket.headers.get("origin"), websocket.headers.get("host", "")):
            await websocket.close(code=1008)
            return
        try:
            window = float(websocket.query_params.get("window", "300"))
            limit = int(websocket.query_params.get("limit", "1000"))
            if not math.isfinite(window) or not 0 <= window <= 1e7 or not 1 <= limit <= 1000:
                raise ValueError("非法快照窗口")
        except ValueError:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            while True:
                # One awaited frame per client; slow clients accumulate no queue.
                await websocket.send_json(owner.snapshot(window, limit))
                await asyncio.sleep(.1)
        except (WebSocketDisconnect, OSError, RuntimeError):
            pass

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app


app = create_app()
