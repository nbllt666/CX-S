"""Strata 引擎行协议客户端（stdin/stdout，asyncio）。

协议字段核对来源（vendor 只读）：
- `vendor/strata/engine/src/q4lite/q4_serve.hpp`（文件头注释 + `parse_gen` + `q4_serve`）
- `vendor/strata/engine/src/qwen35/q36_engine.cu`（`serve` 分支：`READY %d stop` / `GEN ...`）
- `vendor/strata/terminal/serve/server.py`（`StrataEngine._parse_done` / `sampling_keys`）

stdout（引擎 → 服务）::

    INFO engine=... arch=... backend=cuda model=... layers=40 vocab=248320 ...   # 启动自述（READY 之前）
    READY <max_context> stop                                                     # 就绪，最多一次
    RESUME <n>                                                                   # 前缀复用命中的 token 数
    PP <done> <total> <ms> <tok/s>                                               # 每个 prefill chunk 一行
    T <id>                                                                       # 每 token 一行（id；JSON/纯文本也兼容）
    STAT prefetch_hit=0 h2d_mb_per_tok=... decode_tps=... prefill_tps=...        # 每请求一行
    DONE <made> <prompt_tokens> <prompt_ms> <decode_ms> <finish> <drafts_acc> <drafts_off> <reused> ...
    ERR <text>                                                                   # 坏请求行：引擎不退出；forward 失败：引擎退出 1
    STEER_OK {json} / STEER_ERR {json}                                            # v4.0 §7.1 新增控制行回写

stdin（服务 → 引擎）::

    GEN <max_new> [key=value ...] <id,id,...>   # ids in / ids out：引擎自身没有 tokenizer
    STEER {json}                                # v4.0 §7.1
    STOP                                        # 取消当前请求（下一个 token / chunk 边界）
    QUIT                                        # 释放显存并退出（EOF 等价）

本模块不修改 vendor 源码，只做解析、超时、背压与进程生命周期。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from cx_serve.types import TokenCallback, TokenChunk

LOG = logging.getLogger("cx_serve.engine.line_protocol")

_SENTINEL = object()

#: T9a 的引擎时刻行（`INFO <tag> key=value …`）：`t2` / `t5` / 绑定窗口结论
INFO_STAGE_TAGS: tuple[str, ...] = ("prefill_done", "decode_start", "bind_window")


# --------------------------------------------------------------------------- 异常


class EngineError(RuntimeError):
    """行协议层错误基类。"""


class EngineStartTimeout(EngineError):
    """在 `ready_timeout_s` 内没有收到 `READY`。"""


class EngineDied(EngineError):
    """引擎进程退出或 stdio 关闭：所有等待者收到此错误。"""


class EngineTimeout(EngineError):
    """单请求超过 `request_timeout_s` 仍未 `DONE`。"""


class EngineRequestError(EngineError):
    """引擎以 `ERR` 行拒绝了请求（引擎本身仍在运行）。"""


class EngineSteerError(EngineError):
    """`STEER` 被拒绝（`STEER_ERR`）或引擎不理解 `STEER`（回 `ERR`）。"""


class EngineBindRejected(EngineError):
    """`GBIND` 被拒绝（`BIND_ERR`）或等待 ack 超时。

    `code` / `phase` / `payload` 原样保留引擎行字段（T9a：`late` / `bind_busy` / `bind_rejected` …），
    供 `decision_runtime` 映射为 `bind_status`，**不**由本地计时或本地判断顶替。
    """

    def __init__(self, code: str, payload: Mapping[str, Any] | None = None, message: str = "") -> None:
        self.code = str(code)
        self.payload = dict(payload or {})
        self.phase = str(self.payload.get("phase") or "")
        text = message or f"GBIND 被拒绝: {self.code}"
        super().__init__(text)


# --------------------------------------------------------------------------- 事件


@dataclass(frozen=True)
class EngineEvent:
    """一行解析结果。`kind` 取值见 `parse_line`。"""

    kind: str
    raw: str
    payload: dict[str, Any] = field(default_factory=dict)


def _as_int(text: str) -> int | None:
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _as_float(text: str) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _scalar(text: str) -> Any:
    """`key=value` 的值：整数 → int，浮点 → float，其余保持字符串。"""
    i = _as_int(text)
    if i is not None:
        return i
    f = _as_float(text)
    if f is not None:
        return f
    return text


def _parse_kv_words(words: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for w in words:
        key, eq, value = w.partition("=")
        if eq:
            out[key] = _scalar(value)
    return out


def parse_token_payload(rest: str) -> dict[str, Any]:
    """`T` 行负载：纯 token id / JSON 对象 / 纯文本三种形态都要兼容。

    JSON 解析失败一律按纯文本（引擎版本差异不应让服务崩掉）。
    """
    text = rest.strip()
    if not text:
        return {"token_id": None, "text": "", "json": None}
    if text[0] in "{[\"":
        try:
            obj = json.loads(text)
        except ValueError:
            return {"token_id": None, "text": text, "json": None}
        if isinstance(obj, dict):
            tid = obj.get("token_id", obj.get("id", obj.get("token")))
            chunk_text = obj.get("text", obj.get("token_text", ""))
            return {
                "token_id": tid if isinstance(tid, int) and not isinstance(tid, bool) else None,
                "text": chunk_text if isinstance(chunk_text, str) else "",
                "json": obj,
            }
        if isinstance(obj, str):
            return {"token_id": None, "text": obj, "json": None}
        return {"token_id": None, "text": text, "json": None}
    tid = _as_int(text)
    if tid is not None:
        return {"token_id": tid, "text": "", "json": None}
    return {"token_id": None, "text": text, "json": None}


def parse_done_payload(rest: str) -> dict[str, Any]:
    """`DONE` 行负载（位置字段口径与 `server.py::_parse_done` 一致）。"""
    text = rest.strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            return obj
    f = text.split()
    out: dict[str, Any] = {"fields": list(f)}
    if len(f) > 0:
        out["made"] = _as_int(f[0])
    if len(f) > 1:
        out["prompt_tokens"] = _as_int(f[1])
    if len(f) > 2:
        out["prompt_ms"] = _as_float(f[2])
    if len(f) > 3:
        out["decode_ms"] = _as_float(f[3])
    if len(f) > 4:
        out["finish"] = f[4]
    if len(f) >= 8:
        # 位置口径与 server.py::_parse_done 一致（那里的 f[0] 是 "DONE" 本身，这里已剥掉）
        out["drafts_accepted"] = _as_int(f[5])
        out["drafts_offered"] = _as_int(f[6])
        out["reused"] = _as_int(f[7])
    if len(f) >= 10:
        out["hits"] = _as_int(f[8])
        out["lookups"] = _as_int(f[9])
    if len(f) >= 13:
        out["ram_blobs"] = _as_int(f[10])
        out["file_blobs"] = _as_int(f[11])
        out["file_mb"] = _as_float(f[12])
    if len(f) >= 14:
        out["prompt_read"] = _as_int(f[13])
    return out


def parse_gen_payload(rest: str) -> dict[str, Any]:
    """`GEN` 行负载：JSON 形态或 vendor 的空格形态。"""
    text = rest.strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            return obj
    f = text.split()
    out: dict[str, Any] = {"max_new": _as_int(f[0]) if f else None, "sampling": {}, "ids": []}
    if len(f) >= 2:
        for w in f[1:-1]:
            key, eq, value = w.partition("=")
            if eq:
                out["sampling"][key] = _scalar(value)
        ids = []
        for part in f[-1].split(","):
            tid = _as_int(part)
            if tid is not None:
                ids.append(tid)
        out["ids"] = ids
    return out


def parse_line(line: str) -> EngineEvent:
    """把引擎的一行解析为 `EngineEvent`；未知行返回 `kind="unknown"`（不抛）。"""
    raw = line.rstrip("\r\n")
    s = raw.strip()
    if not s:
        return EngineEvent("unknown", raw, {"line": raw})

    if s == "READY" or s.startswith("READY "):
        words = s.split()[1:]
        max_context: int | None = None
        caps: list[str] = []
        for w in words:
            v = _as_int(w)
            if max_context is None and v is not None:
                max_context = v
            else:
                caps.append(w)
        return EngineEvent("ready", raw, {"max_context": max_context, "capabilities": caps})

    if s.startswith("INFO"):
        parts = s.split()
        tag = parts[1] if len(parts) > 1 else ""
        kv = _parse_kv_words(parts[1:])
        # T9a：`INFO prefill_done …`（t2）/ `INFO decode_start …`（t5）/ `INFO bind_window …` 是引擎时刻行，
        # 解析成独立 kind，其余 `INFO`（engine=… / gbind=1 …）保持 `info`（向后兼容）。
        if tag in INFO_STAGE_TAGS:
            return EngineEvent("info_stage", raw, {"tag": tag, "kv": kv})
        return EngineEvent("info", raw, {"kv": kv})

    if s.startswith("PP "):
        f = s.split()
        return EngineEvent(
            "progress",
            raw,
            {
                "done": _as_int(f[1]) if len(f) > 1 else None,
                "total": _as_int(f[2]) if len(f) > 2 else None,
                "ms": _as_float(f[3]) if len(f) > 3 else None,
                "tps": _as_float(f[4]) if len(f) > 4 else None,
            },
        )

    if s.startswith("RESUME "):
        return EngineEvent("resume", raw, {"tokens": _as_int(s[len("RESUME "):].strip()) or 0})

    if s.startswith("STAT "):
        return EngineEvent("stat", raw, {"kv": _parse_kv_words(s.split()[1:])})

    if s == "T" or s.startswith("T "):
        return EngineEvent("token", raw, parse_token_payload(s[1:]))

    if s.startswith("DONE"):
        return EngineEvent("done", raw, parse_done_payload(s[len("DONE"):]))

    if s.startswith("STEER_OK"):
        return EngineEvent("steer_ok", raw, {"payload": _json_tail(s[len("STEER_OK"):], {"ok": True})})

    if s.startswith("STEER_ERR"):
        return EngineEvent("steer_err", raw, {"payload": _json_tail(s[len("STEER_ERR"):], {"ok": False})})

    if s.startswith("BIND_OK"):
        return EngineEvent("bind_ok", raw, {"payload": _json_tail(s[len("BIND_OK"):], {"ok": True})})

    if s.startswith("BIND_ERR"):
        return EngineEvent("bind_err", raw, {"payload": _json_tail(s[len("BIND_ERR"):], {"ok": False})})

    if s.startswith("ERR"):
        return EngineEvent("error", raw, {"message": s[len("ERR"):].strip()})

    if s == "STOP" or s.startswith("STOP "):
        return EngineEvent("stop", raw, {})

    if s.startswith("GEN "):
        return EngineEvent("gen", raw, parse_gen_payload(s[len("GEN "):]))

    return EngineEvent("unknown", raw, {"line": raw})


def _json_tail(rest: str, default: dict[str, Any]) -> dict[str, Any]:
    text = rest.strip()
    if not text:
        return dict(default)
    try:
        obj = json.loads(text)
    except ValueError:
        kv = _parse_kv_words(text.split())
        return {**default, **kv} if kv or "=" in text else {**default, "raw": text}
    if isinstance(obj, dict):
        return obj
    return {**default, "value": obj}


# --------------------------------------------------------------------------- GEN 编码

# q4lite / q36 的 serve 都只认这些 key（`q4_serve.hpp::parse_gen`）；
# 其余（thinking / pcie_frac / spec_min_p / prefill_pipe）由引擎接受但忽略。
GEN_SAMPLING_KEYS: tuple[str, ...] = (
    "temperature", "top_p", "top_k", "min_p", "seed",
    "penalty_repeat", "penalty_freq", "penalty_present", "penalty_last_n", "pen_from",
    "loop_passes", "cache_prompt", "ignore_eos",
)


def _sampling_words(sampling: Mapping[str, Any]) -> list[str]:
    """只写非中性值（与 `server.py::sampling_keys` 的 q4 分支一致），避免引擎报 `unsupported key`。"""
    words: list[str] = []

    def num(key: str) -> float | None:
        v = sampling.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return float(v)

    t = num("temperature")
    if t is not None and t > 0.0:
        words.append(f"temperature={t!r}")
    top_p = num("top_p")
    if top_p is not None and top_p < 1.0:
        words.append(f"top_p={top_p!r}")
    top_k = sampling.get("top_k")
    if isinstance(top_k, int) and not isinstance(top_k, bool) and top_k >= 0:
        words.append(f"top_k={top_k if 1 <= top_k <= 64 else 64}")   # 引擎采样只保留 ≤64 个候选
    min_p = num("min_p")
    if min_p is not None and 0.0 < min_p <= 1.0:
        words.append(f"min_p={min_p!r}")
    penalised = False
    for key, neutral in (("penalty_repeat", 1.0), ("penalty_freq", 0.0), ("penalty_present", 0.0)):
        v = num(key)
        if v is not None and v != neutral:
            words.append(f"{key}={v!r}")
            penalised = True
    if penalised:
        pln = sampling.get("penalty_last_n")
        words.append(f"penalty_last_n={pln if isinstance(pln, int) and not isinstance(pln, bool) and pln > 0 else 64}")
    seed = sampling.get("seed")
    if isinstance(seed, int) and not isinstance(seed, bool) and seed > 0:
        words.append(f"seed={seed}")
    pen_from = sampling.get("pen_from")
    if isinstance(pen_from, int) and not isinstance(pen_from, bool) and pen_from >= 0:
        words.append(f"pen_from={pen_from}")
    loop_passes = sampling.get("loop_passes")
    if isinstance(loop_passes, int) and not isinstance(loop_passes, bool) and loop_passes >= 1:
        words.append(f"loop_passes={loop_passes}")
    for key in ("cache_prompt", "ignore_eos"):
        v = sampling.get(key)
        if isinstance(v, bool):
            words.append(f"{key}={1 if v else 0}")
    return words


def encode_gen(payload: Mapping[str, Any]) -> str:
    """`payload` → `GEN <max_new> [key=value ...] id,id,...`。

    `payload` 字段：`max_new`(int)、`ids`(list[int]，引擎无 tokenizer，必须给 ids)、
    `sampling`(可选，见 `GEN_SAMPLING_KEYS`)。
    """
    max_new = payload.get("max_new", 0)
    try:
        max_new = int(max_new)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"max_new 非法: {max_new!r}") from exc
    if max_new < 0:
        raise ValueError(f"max_new 不能为负: {max_new}")
    raw_ids = payload.get("ids") or []
    ids = [int(t) for t in raw_ids]
    if not ids:
        raise ValueError("GEN 需要非空 ids（引擎无 tokenizer：ids in / ids out）")
    words = [f"GEN {max_new}"]
    rid = payload.get("request_id")
    if isinstance(rid, int) and not isinstance(rid, bool) and rid > 0:
        # T9a P0：`GEN` 与 `GBIND` 的配对键（旧引擎静默忽略该 key）
        words.append(f"request_id={rid}")
    words.extend(_sampling_words(payload.get("sampling") or {}))
    words.append(",".join(str(t) for t in ids))
    return " ".join(words)


#: `img_keys` 单项：16 位小写 hex（= 64 bit，引擎按 `strtoull(...,16)` 读）
IMG_KEY_RE = re.compile(r"^[0-9a-f]{16}$")


def encode_geni(payload: Mapping[str, Any]) -> str:
    """`payload` → `GENI <max_new> [k=v ...] img_keys=hex16,... <sve_path> id,id,...`。

    与 `encode_gen` 的差异只有两个**顶层**成分：
    - `img_keys=<hex16>[,...]`：数量必须与 SVE 的 record 数一致；**禁止**放进 `sampling`
      （`GEN_SAMPLING_KEYS` 白名单不含它，引擎会忽略）；
    - `<sve_path>` 单 token（空格为界 → 路径不得含空白）。

    无 `emb` 时**直接抛错**，不许静默退回 `GEN`（会把图丢掉却返回 200）。
    """
    emb = payload.get("emb")
    if emb is None or not str(emb):
        raise ValueError("GENI 需要 sve_path（payload['emb']）：不许静默退回 GEN")
    sve_path = str(emb)
    if any(ch.isspace() for ch in sve_path):
        raise ValueError(f"sve_path 不得含空白（引擎按空格切分）: {sve_path!r}")
    raw_keys = payload.get("img_keys") or []
    img_keys = [str(k) for k in raw_keys]
    if not img_keys:
        raise ValueError("GENI 需要非空 img_keys（数量必须与 SVE record 数一致）")
    for key in img_keys:
        if not IMG_KEY_RE.match(key):
            raise ValueError(f"img_key 非法（需 16 位小写 hex）: {key!r}")

    max_new = payload.get("max_new", 0)
    try:
        max_new = int(max_new)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"max_new 非法: {max_new!r}") from exc
    if max_new < 0:
        raise ValueError(f"max_new 不能为负: {max_new}")
    ids = [int(t) for t in (payload.get("ids") or [])]
    if not ids:
        raise ValueError("GENI 需要非空 ids（引擎无 tokenizer：ids in / ids out）")

    words = [f"GENI {max_new}"]
    rid = payload.get("request_id")
    if isinstance(rid, int) and not isinstance(rid, bool) and rid > 0:
        words.append(f"request_id={rid}")
    words.extend(_sampling_words(payload.get("sampling") or {}))
    words.append("img_keys=" + ",".join(img_keys))
    words.append(sve_path)
    words.append(",".join(str(t) for t in ids))
    return " ".join(words)


# --------------------------------------------------------------------------- 等待者


class _Pending:
    """一个在途 GEN 请求：有界 token 队列 + 消费者任务 + DONE future。"""

    def __init__(self, req_id: int, on_token: TokenCallback | None, maxsize: int,
                 loop: asyncio.AbstractEventLoop) -> None:
        self.req_id = req_id
        self.on_token = on_token
        self.queue: asyncio.Queue[Any] | None = asyncio.Queue(maxsize=maxsize) if on_token is not None else None
        self.done_fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self.drained = asyncio.Event()
        self.consumer: asyncio.Task[None] | None = None
        self.cancelled = False
        self.index = 0
        self.first_token_at: float | None = None
        self.progress: dict[str, Any] | None = None
        self.reused = 0
        self.stat: dict[str, Any] = {}
        self.error: BaseException | None = None
        self.started_at = time.perf_counter()

    async def consume(self) -> None:
        """按序把 token 交给 `on_token`（有界队列 = 天然背压）。"""
        queue = self.queue
        assert queue is not None
        try:
            while True:
                chunk = await queue.get()
                if chunk is _SENTINEL:
                    break
                if self.error is not None:
                    continue
                try:
                    await self.on_token(chunk)  # type: ignore[misc]
                except asyncio.CancelledError:
                    raise
                except BaseException as exc:  # noqa: BLE001 - 消费者异常要回传给请求方
                    self.error = exc
        finally:
            self.drained.set()


# --------------------------------------------------------------------------- 同步桥


def _run_coro_blocking(coro, loop: asyncio.AbstractEventLoop | None, name: str = "engine") -> dict[str, Any]:
    """在同步上下文里等一个协程（`DecisionRuntime.bind` 的同步签名 ↔ 引擎行协议是 asyncio）。"""
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is not None:
        coro.close()
        raise EngineError(f"{name}: bind_blocking 不能在引擎事件循环线程内同步等待（ack 会等自己）")
    if loop is not None and loop.is_running():
        return asyncio.run_coroutine_threadsafe(coro, loop).result()
    return asyncio.run(coro)


# --------------------------------------------------------------------------- 协议客户端


class EngineLineProtocol:
    """一个引擎子进程的 stdin/stdout 行协议客户端（单请求串行，STOP 可取消）。"""

    def __init__(
        self,
        *,
        request_timeout_s: float = 120.0,
        ready_timeout_s: float = 60.0,
        token_queue_size: int = 256,
        log_path: Path | str | None = None,
        name: str = "engine",
    ) -> None:
        self.request_timeout_s = float(request_timeout_s)
        self.ready_timeout_s = float(ready_timeout_s)
        self.token_queue_size = max(1, int(token_queue_size))
        self.log_path = Path(log_path) if log_path is not None else None
        self.name = name

        self.state = "STOPPED"          # STARTING / READY / CRASHED / STOPPED
        self.max_context = 0
        self.capabilities: list[str] = []
        self.engine_info: dict[str, Any] = {}
        self.unknown_lines: list[str] = []
        self.requests_started = 0
        self.tokens_emitted = 0
        self.last_done: dict[str, Any] | None = None

        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._ready_fut: asyncio.Future[None] | None = None
        self._pending: _Pending | None = None
        self._steer_fut: asyncio.Future[dict[str, Any]] | None = None
        self._bind_fut: asyncio.Future[dict[str, Any]] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        #: T9a：引擎自有时间戳（t2/t5）与绑定结论，按 request_id 归档（只搬运引擎值，不做本地计时）
        self.engine_timing: dict[int, dict[str, Any]] = {}
        self._prefill_events: dict[int, asyncio.Event] = {}
        self._io_lock = asyncio.Lock()
        self._stopping = False
        self._eof = False               # stdout 已关闭（协议上已死，进程可能还没被回收）
        self._log_fh: Any = None

    # ---- 基本信息 -------------------------------------------------------
    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    @property
    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None and not self._eof

    @property
    def process(self) -> asyncio.subprocess.Process | None:
        return self._proc

    def status(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "state": self.state,
            "pid": self.pid,
            "alive": self.is_alive,
            "max_context": self.max_context,
            "capabilities": list(self.capabilities),
            "requests": self.requests_started,
            "tokens": self.tokens_emitted,
            "unknown_lines": len(self.unknown_lines),
            "log_path": str(self.log_path) if self.log_path is not None else "",
        }

    # ---- 生命周期 -------------------------------------------------------
    async def start(
        self,
        argv: Sequence[str],
        cwd: Path | str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        """启动引擎并等 `READY`；超时抛 `EngineStartTimeout`，启动即死抛 `EngineDied`。"""
        if self.is_alive:
            raise EngineError(f"{self.name}: 已经在运行 (pid={self.pid})")
        args = [str(a) for a in argv]
        if not args:
            raise EngineError("argv 为空")
        loop = asyncio.get_running_loop()
        self._loop = loop
        self._open_log()
        self._stopping = False
        self._eof = False
        self.state = "STARTING"
        self.unknown_lines.clear()
        self.engine_info.clear()
        self.capabilities.clear()
        self.max_context = 0
        self._ready_fut = loop.create_future()
        self._log(f"== start: {shlex.join(args)} (cwd={cwd or '.'})")
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(cwd) if cwd is not None else None,
                env=dict(env) if env is not None else None,
            )
        except (OSError, ValueError) as exc:
            self.state = "CRASHED"
            self._log(f"!! 无法启动引擎: {exc!r}")
            raise EngineError(f"{self.name}: 无法启动 {args[0]}: {exc}") from exc
        self._reader = loop.create_task(self._read_loop(), name=f"cx-serve-reader-{self.name}")
        self._stderr_task = loop.create_task(self._drain_stderr(), name=f"cx-serve-stderr-{self.name}")
        try:
            await asyncio.wait_for(self._ready_fut, timeout=self.ready_timeout_s)
        except asyncio.TimeoutError:
            await self._hard_stop()
            raise EngineStartTimeout(
                f"{self.name}: {self.ready_timeout_s:.0f}s 内没有收到 READY"
            ) from None
        except EngineDied:
            await self._hard_stop()
            raise
        self._log(f"== READY (max_context={self.max_context}, caps={self.capabilities})")

    async def stop(self, grace_s: float = 5.0) -> None:
        """`QUIT` → 等 `grace_s` → terminate → kill。"""
        self._stopping = True
        proc = self._proc
        if proc is None:
            self.state = "STOPPED"
            self._fail_pending(EngineDied(f"{self.name}: 引擎未运行"))
            self._close_log()
            return
        if proc.returncode is None:
            with contextlib.suppress(EngineError, asyncio.TimeoutError):
                await asyncio.wait_for(self.send("QUIT"), timeout=1.0)
            try:
                await asyncio.wait_for(proc.wait(), timeout=max(0.0, float(grace_s)))
            except asyncio.TimeoutError:
                self._log("== QUIT 未在 grace 内退出，terminate")
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=max(0.5, float(grace_s) / 2))
                except asyncio.TimeoutError:
                    self._log("== terminate 无效，kill")
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(proc.wait(), timeout=2.0)
        await self._cancel_tasks()
        self.state = "STOPPED"
        self._fail_pending(EngineDied(f"{self.name}: 引擎已停止"))
        self._log("== stopped")
        self._close_log()

    async def _hard_stop(self) -> None:
        """启动失败路径：不留任何子进程 / 任务。"""
        self._stopping = True
        proc = self._proc
        await self._cancel_tasks()
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
        self._fail_pending(EngineDied(f"{self.name}: 启动失败"))
        self.state = "CRASHED"
        self._close_log()

    async def _cancel_tasks(self) -> None:
        for task in (self._reader, self._stderr_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._reader = None
        self._stderr_task = None

    # ---- 发送 -----------------------------------------------------------
    async def send(self, line: str) -> None:
        """写一行（写锁保护，避免半行交错）。"""
        async with self._io_lock:
            await self._write_raw(line)

    async def _write_raw(self, line: str) -> None:
        """不加锁的写（`STOP` 与已在锁内的 GEN / STEER 用），单行原子。"""
        proc = self._proc
        if proc is None or proc.returncode is not None or proc.stdin is None:
            raise EngineDied(f"{self.name}: 引擎进程不可写（state={self.state}）")
        data = line if line.endswith("\n") else line + "\n"
        self._log(f">> {line}")
        try:
            proc.stdin.write(data.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise EngineDied(f"{self.name}: 写引擎管道失败: {exc}") from exc

    # ---- 请求 -----------------------------------------------------------
    async def request(
        self,
        req_id: int,
        payload: Mapping[str, Any],
        on_token: TokenCallback | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """发 `GEN`（`payload["emb"]` 存在时发 `GENI`），逐 token 回调，返回 `DONE` 解析结果。"""
        line = encode_geni(payload) if payload.get("emb") else encode_gen(payload)
        timeout = self.request_timeout_s if timeout_s is None else float(timeout_s)
        async with self._io_lock:
            self._require_ready()
            loop = asyncio.get_running_loop()
            pending = _Pending(int(req_id), on_token, self.token_queue_size, loop)
            if pending.queue is not None:
                pending.consumer = loop.create_task(pending.consume(), name=f"cx-serve-tokens-{req_id}")
            self._pending = pending
            self.requests_started += 1
            try:
                await self._write_raw(line)
                done = await asyncio.wait_for(pending.done_fut, timeout=timeout)
            except asyncio.TimeoutError:
                await self._send_stop()
                raise EngineTimeout(
                    f"{self.name}: 请求 {req_id} 在 {timeout:.1f}s 内没有 DONE（已发 STOP）"
                ) from None
            finally:
                self._pending = None
                await self._reap_consumer(pending)
            if pending.first_token_at is not None:
                done = {**done, "first_token_ms": round((pending.first_token_at - pending.started_at) * 1000.0, 3)}
            return done

    async def steer(
        self,
        payload: Mapping[str, Any],
        request_id: int,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """发 `STEER` 并等 `STEER_OK`；`STEER_ERR` / `ERR` / 超时都抛 `EngineSteerError`。"""
        line = "STEER " + json.dumps(dict(payload), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        timeout = self.request_timeout_s if timeout_s is None else float(timeout_s)
        async with self._io_lock:
            self._require_ready()
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[dict[str, Any]] = loop.create_future()
            fut.add_done_callback(lambda f: f.cancelled() or f.exception())
            self._steer_fut = fut
            try:
                await self._write_raw(line)
                return await asyncio.wait_for(fut, timeout=timeout)
            except asyncio.TimeoutError:
                raise EngineSteerError(
                    f"{self.name}: 引擎在 {timeout:.1f}s 内没有回应 STEER（未支持 STEER？）"
                ) from None
            finally:
                self._steer_fut = None

    # ---- T9a：GBIND（请求级 bind）+ 引擎时刻 -------------------------------------------------
    async def bind(
        self,
        body: Mapping[str, Any],
        request_id: int,
        hash_hex: str,
        deadline_ms: int,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """发 `GBIND <rid> <hash|-> <deadline_ms> <json>` 并等 `BIND_OK` / `BIND_ERR`。

        **不取 `_io_lock`**：`GEN` 在飞期间 `request()` 持有该锁，而检查点只在 prefill 完成后的
        窗口里可消费（`_send_stop()` 出于同一原因也不加锁）；单行写入仍是原子的一次 write+drain。
        超时抛 `EngineBindRejected("timeout")`；`BIND_ERR` 抛 `EngineBindRejected(<code>)`。
        """
        body_json = json.dumps(dict(body), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        line = f"GBIND {int(request_id)} {hash_hex} {int(deadline_ms)} {body_json}"
        timeout = self.request_timeout_s if timeout_s is None else float(timeout_s)
        self._require_ready()
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        fut.add_done_callback(lambda f: f.cancelled() or f.exception())
        self._bind_fut = fut
        try:
            await self._write_raw(line)
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            raise EngineBindRejected(
                "timeout", {"request_id": int(request_id), "phase": ""}, f"{self.name}: GBIND ack 超时"
            ) from None
        finally:
            self._bind_fut = None

    def bind_blocking(
        self,
        body: Mapping[str, Any],
        request_id: int,
        hash_hex: str,
        deadline_ms: int,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """同步桥（`EngineLineDecisionRuntime.bind` 是同步签名）：把协程投递到引擎事件循环。"""
        return _run_coro_blocking(
            self.bind(body, request_id, hash_hex, deadline_ms, timeout_s), self._loop, self.name
        )

    async def wait_prefill_done(self, request_id: int, timeout_s: float) -> dict[str, Any] | None:
        """等该 request 的 `INFO prefill_done`（t2）；超时返回 `None`（= identity release 的依据）。

        已经到达时立刻返回（`engine_timing` 里已有 `t2_ms`）。
        """
        rid = int(request_id)
        rec = self.engine_timing.get(rid) or {}
        if "t2_ms" in rec:
            return dict(rec)
        event = self._prefill_events.setdefault(rid, asyncio.Event())
        try:
            await asyncio.wait_for(event.wait(), timeout=max(0.001, float(timeout_s)))
        except asyncio.TimeoutError:
            return None
        return dict(self.engine_timing.get(rid) or {})

    def timing(self, request_id: int) -> dict[str, Any]:
        """该 request 的引擎时刻快照（`t2_ms` / `t5_ms` / `bind_window_state` 等；只含引擎行给出的值）。"""
        return dict(self.engine_timing.get(int(request_id)) or {})

    def _on_info_stage(self, tag: str, kv: Mapping[str, Any]) -> None:
        rid = kv.get("request_id")
        if not isinstance(rid, int) or isinstance(rid, bool):
            return
        rec = self.engine_timing.setdefault(int(rid), {"request_id": int(rid)})
        if tag == "prefill_done":
            if "t2_ms" in kv:
                rec["t2_ms"] = kv["t2_ms"]
            rec["t2_source"] = "engine_info_prefill_done"
            event = self._prefill_events.setdefault(int(rid), asyncio.Event())
            event.set()
        elif tag == "decode_start":
            if "t5_ms" in kv:
                rec["t5_ms"] = kv["t5_ms"]
            rec["t5_source"] = "engine_info_decode_start"
        elif tag == "bind_window":
            rec["bind_window_state"] = kv.get("state")
        self._prune_timing()

    def _resolve_bind(self, event: EngineEvent) -> None:
        fut = self._bind_fut
        payload = dict(event.payload.get("payload") or {})
        if event.kind == "bind_err":
            code = str(payload.get("code") or "bind_err")
            exc: BaseException = EngineBindRejected(
                code,
                payload,
                f"{self.name}: BIND_ERR {code} ({payload.get('phase', '')}) {payload.get('message', '')}".strip(),
            )
        else:
            exc = None
        if isinstance(payload.get("request_id"), int):
            rec = self.engine_timing.setdefault(
                int(payload["request_id"]), {"request_id": int(payload["request_id"])}
            )
            for key in ("t2_ms", "t4_ms", "wait_ms", "applied", "state", "units", "loaded_dirs", "hash",
                        "deadline_ms"):
                if key in payload:
                    rec[key] = payload[key]
            if event.kind == "bind_ok":
                rec["t4_source"] = "engine_bind_ok"
            self._prune_timing()
        if fut is None or fut.done():
            return
        if exc is not None:
            fut.set_exception(exc)
        else:
            fut.set_result(payload)

    def _prune_timing(self, keep: int = 64) -> None:
        if len(self.engine_timing) <= keep:
            return
        for rid in sorted(self.engine_timing)[: len(self.engine_timing) - keep]:
            self.engine_timing.pop(rid, None)
            self._prefill_events.pop(rid, None)

    async def cancel(self, req_id: int | None = None) -> bool:
        """`STOP`（引擎在下一个 token / chunk 边界收尾，`DONE ... cancel`）。"""
        pending = self._pending
        if pending is None:
            return False
        if req_id is not None and int(req_id) != pending.req_id:
            return False
        if pending.cancelled:
            return False
        pending.cancelled = True
        await self._send_stop()
        return True

    async def _send_stop(self) -> None:
        # 不加锁：取消发生在 request() 持锁等待 DONE 期间，加锁会自锁死
        with contextlib.suppress(EngineError):
            await self._write_raw("STOP")

    async def _reap_consumer(self, pending: _Pending) -> None:
        task = pending.consumer
        if task is None or task.done():
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    def _require_ready(self) -> None:
        if self._proc is None or self._proc.returncode is not None or self._eof:
            raise EngineDied(f"{self.name}: 引擎进程未运行（state={self.state}）")
        if self.state != "READY":
            raise EngineDied(f"{self.name}: 引擎状态 {self.state}（未 READY）")

    # ---- 读循环 ---------------------------------------------------------
    async def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            while True:
                try:
                    raw = await proc.stdout.readline()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - 管道异常按死亡处理
                    self._log(f"!! 读 stdout 失败: {exc!r}")
                    break
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                self._log(f"<< {line}")
                try:
                    event = parse_line(line)
                except Exception as exc:  # noqa: BLE001 - 解析绝不拖垮服务
                    LOG.debug("解析失败 %r: %r", line, exc)
                    self.unknown_lines.append(line)
                    continue
                try:
                    await self._dispatch(event)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    LOG.debug("分派失败 %r: %r", line, exc)
                    self.unknown_lines.append(line)
        finally:
            self._eof = True
            rc = proc.returncode
            if self._stopping or self.state == "STOPPED":
                self.state = "STOPPED"
            else:
                self.state = "CRASHED"
            self._fail_pending(EngineDied(f"{self.name}: 引擎 stdout 关闭（rc={rc}）"))

    async def _dispatch(self, event: EngineEvent) -> None:
        kind = event.kind
        if kind == "ready":
            self.max_context = int(event.payload.get("max_context") or 0)
            self.capabilities = list(event.payload.get("capabilities") or [])
            self.state = "READY"
            fut = self._ready_fut
            if fut is not None and not fut.done():
                fut.set_result(None)
            return
        if kind == "info":
            self.engine_info.update(event.payload.get("kv") or {})
            return
        if kind == "info_stage":
            kv = dict(event.payload.get("kv") or {})
            self.engine_info.update(kv)
            self._on_info_stage(str(event.payload.get("tag") or ""), kv)
            return
        if kind == "token":
            await self._on_token(event)
            return
        if kind == "done":
            await self._on_done(event)
            return
        if kind == "progress":
            pending = self._pending
            if pending is not None:
                pending.progress = dict(event.payload)
            return
        if kind == "resume":
            pending = self._pending
            if pending is not None:
                pending.reused = int(event.payload.get("tokens") or 0)
            return
        if kind == "stat":
            pending = self._pending
            if pending is not None:
                pending.stat = dict(event.payload.get("kv") or {})
            return
        if kind in ("steer_ok", "steer_err"):
            self._resolve_steer(event)
            return
        if kind in ("bind_ok", "bind_err"):
            self._resolve_bind(event)
            return
        if kind == "error":
            self._on_error(event)
            return
        if kind == "stop":
            return
        # unknown / gen / 其它：只记 debug，不崩
        self.unknown_lines.append(event.raw)
        LOG.debug("%s: 未识别的引擎行 %r", self.name, event.raw)

    async def _on_token(self, event: EngineEvent) -> None:
        pending = self._pending
        self.tokens_emitted += 1
        if pending is None or pending.queue is None or pending.cancelled:
            return
        payload = event.payload
        chunk = TokenChunk(
            index=pending.index,
            text=str(payload.get("text") or ""),
            token_id=payload.get("token_id"),
        )
        pending.index += 1
        if pending.first_token_at is None:
            pending.first_token_at = time.perf_counter()
        await pending.queue.put(chunk)   # 有界：队列满即对读循环施加背压

    async def _on_done(self, event: EngineEvent) -> None:
        self.last_done = event.payload
        pending = self._pending
        if pending is None:
            return
        done = dict(event.payload)
        if pending.first_token_at is not None:
            done.setdefault("first_token_ms", round((pending.first_token_at - pending.started_at) * 1000.0, 3))
        if pending.reused:
            done.setdefault("reused", pending.reused)
        if pending.stat:
            done.setdefault("stat", pending.stat)
        if pending.progress is not None:
            done.setdefault("progress", pending.progress)
        if pending.queue is not None:
            await pending.queue.put(_SENTINEL)
            await pending.drained.wait()
        if pending.error is not None:
            if not pending.done_fut.done():
                pending.done_fut.set_exception(pending.error)
            return
        if not pending.done_fut.done():
            pending.done_fut.set_result(done)

    def _on_error(self, event: EngineEvent) -> None:
        message = str(event.payload.get("message") or "")
        steer_fut = self._steer_fut
        if steer_fut is not None and not steer_fut.done():
            steer_fut.set_exception(EngineSteerError(f"{self.name}: 引擎拒绝 STEER: {message}"))
            return
        pending = self._pending
        if pending is None:
            return
        exc = EngineRequestError(f"{self.name}: 引擎报错: {message}")
        if pending.queue is not None:
            with contextlib.suppress(asyncio.QueueFull):
                pending.queue.put_nowait(_SENTINEL)
        if not pending.done_fut.done():
            pending.done_fut.set_exception(exc)

    def _resolve_steer(self, event: EngineEvent) -> None:
        fut = self._steer_fut
        payload = event.payload.get("payload") or {}
        if fut is None or fut.done():
            return
        if event.kind == "steer_ok":
            fut.set_result(dict(payload))
        else:
            fut.set_exception(EngineSteerError(f"{self.name}: STEER_ERR {json.dumps(payload, ensure_ascii=False)}"))

    def _fail_pending(self, exc: EngineError) -> None:
        ready = self._ready_fut
        if ready is not None and not ready.done():
            ready.set_exception(exc)
        pending = self._pending
        if pending is not None:
            if pending.queue is not None:
                with contextlib.suppress(asyncio.QueueFull):
                    pending.queue.put_nowait(_SENTINEL)
            if not pending.done_fut.done():
                pending.done_fut.set_exception(exc)
        steer = self._steer_fut
        if steer is not None and not steer.done():
            steer.set_exception(exc)
        bind = self._bind_fut
        if bind is not None and not bind.done():
            bind.set_exception(exc)

    async def _drain_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        while True:
            try:
                raw = await proc.stderr.readline()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                break
            if not raw:
                break
            self._log(f"[stderr] {raw.decode('utf-8', 'replace').rstrip()}")

    # ---- 日志 -----------------------------------------------------------
    def _open_log(self) -> None:
        if self._log_fh is not None or self.log_path is None:
            return
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_fh = self.log_path.open("a", encoding="utf-8", buffering=1)
        except OSError as exc:  # 日志失败不影响推理
            LOG.debug("无法打开引擎日志 %s: %r", self.log_path, exc)
            self._log_fh = None

    def _close_log(self) -> None:
        fh = self._log_fh
        self._log_fh = None
        if fh is not None:
            with contextlib.suppress(Exception):
                fh.close()

    def _log(self, message: str) -> None:
        text = f"{time.strftime('%H:%M:%S')} {message}"
        if self._log_fh is not None:
            with contextlib.suppress(Exception):
                self._log_fh.write(text + "\n")
        else:
            LOG.debug("%s", text)


__all__ = [
    "EngineBindRejected",
    "EngineDied",
    "EngineError",
    "EngineEvent",
    "EngineLineProtocol",
    "EngineRequestError",
    "EngineStartTimeout",
    "EngineSteerError",
    "EngineTimeout",
    "GEN_SAMPLING_KEYS",
    "IMG_KEY_RE",
    "INFO_STAGE_TAGS",
    "encode_gen",
    "encode_geni",
    "parse_done_payload",
    "parse_gen_payload",
    "parse_line",
    "parse_token_payload",
]
