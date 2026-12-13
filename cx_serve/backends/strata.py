"""Strata 后端：`EngineBackend` 的默认实现（行协议 → OpenAI 语义）。

字段映射按 vendor serve 协议核对（见 `cx_serve/engine/line_protocol.py` 顶部注释）：
- 引擎 **没有 tokenizer**（ids in / ids out），所以 `messages` 必须在服务侧编码成 ids；
  编码器由 `configs/models/*.yaml` 的 `tokenizer` 字段指定（或构造时注入）。
- `GEN` 行是空格形态 `GEN <max_new> [key=value ...] <id,id,...>`，不是 JSON（vendor `parse_gen`）。
- `STEER` 行是 JSON，schema 严格按 v4.0 §7.1；`enabled=false` 时只发开关（显式清除 sticky）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, AsyncIterator, Mapping, Sequence

from cx_serve import vision
from cx_serve.config import ModelConfig, ServiceConfig, resolve_path
from cx_serve.engine.line_protocol import (
    EngineDied,
    EngineLineProtocol,
    EngineRequestError,
    EngineSteerError,
    EngineTimeout,
)
from cx_serve.engine.supervisor import EngineSupervisor
from cx_serve.types import (
    ChatMessage,
    EngineStatus,
    GenRequest,
    GenResult,
    SteerPlan,
    Timings,
    TokenChunk,
)
from cx_steer.profiles import get_profile
from cx_steer.types import InjectUnit

LOG = logging.getLogger("cx_serve.backends.strata")

_SENTINEL = object()


class BackendError(RuntimeError):
    """后端层错误（配置缺失 / 引擎未就绪 / tokenizer 不可用）。"""


class SteerUnsupported(BackendError):
    """引擎未支持 `STEER`（回 `ERR` / `STEER_ERR` / 无响应）：由上层降级为恒等。"""


# --------------------------------------------------------------------------- 编码（纯函数，可单测）


def _finite(value: Any) -> float | None:
    """非有限值 → `None`（JSON 没有 NaN/±inf）。

    - `g_raw=NaN`（derived 单元）→ null（§7.1）；
    - 单侧 clamp 的另一侧是 ±inf（见 `InjectUnit.clamp_side`）→ null；字段位置已能区分方向：
      `clamp_lo=null` 即 −inf，`clamp_hi=null` 即 +inf，引擎侧按无界处理。
    """
    if value is None:
        return None
    v = float(value)
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return v


def build_gen_payload(req: GenRequest, ids: Sequence[int], *, request_id: int | None = None) -> dict[str, Any]:
    """`GenRequest` + ids → 行协议 `GEN` 负载（`cx_serve.engine.line_protocol.encode_gen` 消费）。

    `request_id`（T9a P0）与 `GBIND` 的第一字段配对；缺省不写该 key（旧引擎逐字节兼容）。
    """
    payload: dict[str, Any] = {
        "max_new": int(req.max_tokens),
        "ids": [int(t) for t in ids],
        "sampling": {
            "temperature": float(req.temperature),
            "top_p": float(req.top_p),
        },
    }
    if isinstance(request_id, int) and not isinstance(request_id, bool) and request_id > 0:
        payload["request_id"] = int(request_id)
    return payload


def build_unit_payload(unit: InjectUnit) -> dict[str, Any]:
    """`InjectUnit` → §7.1 的单单元 JSON（字段名与顺序即契约）。"""
    return {
        "layer": int(unit.layer),
        "dir_slot": int(unit.dir_slot),
        "layer_group": int(unit.layer_group),
        "alpha_abs": _finite(unit.alpha_abs),
        "g": _finite(unit.g),
        "g_raw": _finite(unit.g_raw),
        "p_bar": float(unit.p_bar),
        "inv_sigma": float(unit.inv_sigma),
        "clamp_lo": _finite(unit.clamp_lo),
        "clamp_hi": _finite(unit.clamp_hi),
        "write_weight": [float(x) for x in unit.write_weight],
        "unit_role": int(unit.unit_role),
        "flags": int(unit.flags),
        "pair_mode": int(unit.pair_mode),
        "opp_unit_index": int(unit.opp_unit_index),
    }


def build_steer_payload(
    plan: SteerPlan,
    request_id: int,
    *,
    hidden: int,
    n_streams: int,
) -> dict[str, Any]:
    """`SteerPlan` → §7.1 的 `STEER` JSON（`enabled=false` 只发开关）。"""
    payload: dict[str, Any] = {
        "v": 1,
        "request_id": int(request_id),
        "enabled": bool(plan.enabled),
        "n_streams": int(n_streams),
        "hidden": int(hidden),
        "epsilon": [float(plan.epsilon[0]), float(plan.epsilon[1])],
    }
    if not plan.enabled:
        # 引擎解析器要求 n_streams/hidden/epsilon 必填；恒等轮带空 units 显式清 sticky
        payload["units"] = []
        return payload
    audit = plan.audit or {}
    payload.update(
        {
            "n_streams": int(n_streams),
            "hidden": int(hidden),
            "epsilon": [float(plan.epsilon[0]), float(plan.epsilon[1])],
            "units": [build_unit_payload(u) for u in plan.units],
            "omega_tilde_layer": [[float(x) for x in row] for row in (plan.omega_tilde_layer or [])],
            "tau_layer": [float(x) for x in (plan.tau_layer or [])],
            "audit": {
                "enabled": bool(audit.get("enabled", True)),
                "max_units": int(audit.get("max_units", 64)),
                "max_tokens": int(audit.get("max_tokens", 4096)),
            },
        }
    )
    return payload


def render_prompt(messages: Sequence[ChatMessage]) -> str:
    """无 tokenizer chat template 时的 Qwen 形态兜底渲染（诊断用，不参与真实验收）。"""
    parts = [f"<|im_start|>{m.role}\n{m.content}<|im_end|>\n" for m in messages]
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def _parts_messages(messages: Sequence[ChatMessage]) -> list[dict[str, Any]]:
    """`ChatMessage`（含图）→ 模板可吃的 OpenAI parts 形态。

    图在文本之前（与 T2b 事实 §3.3 的实测 parts 顺序一致：`image_url` 先、`text` 后），
    图与图之间保持 parts 顺序（决定 SVE record 顺序与 `img_keys` 顺序）。
    """
    out: list[dict[str, Any]] = []
    for m in messages:
        parts: list[dict[str, Any]] = []
        for src in getattr(m, "images", None) or []:
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": vision.to_data_url(src.data, src.mime)},
                }
            )
        text = _text_of(m)
        if text or not parts:
            parts.append({"type": "text", "text": text})
        out.append({"role": m.role, "content": parts})
    return out


def _text_of(message: ChatMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        return "".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, Mapping) and part.get("type") == "text"
        )
    return ""


def _percentile(sorted_values: Sequence[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(float(sorted_values[0]), 3)
    rank = (len(sorted_values) - 1) * (pct / 100.0)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = rank - lo
    return round(float(sorted_values[lo]) * (1 - frac) + float(sorted_values[hi]) * frac, 3)


# --------------------------------------------------------------------------- 后端


class StrataBackend:
    """Strata 引擎后端（进程托管委托 `EngineSupervisor`）。"""

    name = "strata"
    # chat/chat_stream 内部已按 request_id 下发 STEER；app 层不要再发一次
    steers_in_chat = True

    def __init__(
        self,
        model: ModelConfig,
        service: ServiceConfig | None = None,
        *,
        supervisor: EngineSupervisor | None = None,
        protocol: EngineLineProtocol | None = None,
        tokenizer: Any | None = None,
        vision_encoder: Any | None = None,
        max_metric_samples: int = 512,
        decision_gate: Any | None = None,
    ) -> None:
        self.model = model
        self.service = service
        self._tokenizer = tokenizer
        self._protocol = protocol
        self._vision = vision_encoder
        #: T9a：`FirstTokenGate`（hold/released/abandoned）。非 None 时首 token 在 `hold` 期间不对外放行
        self.decision_gate = decision_gate
        self.supervisor = supervisor or EngineSupervisor(model, service, on_ready=self._on_engine_ready)
        self._max_samples = int(max_metric_samples)
        self._ttft_ms: list[float] = []
        self._requests = 0
        self._tokens = 0
        self._decode_tps = 0.0
        self._steer_applied = 0
        self._steer_degraded = 0
        self._last_steer_error = ""
        self._next_request_id = 1
        self._ready_info: dict[str, Any] = {}

    # ---- 生命周期 -------------------------------------------------------
    async def start(self) -> None:
        await self.supervisor.start()

    async def stop(self) -> None:
        await self.supervisor.stop()

    async def restart(self) -> None:
        """重启引擎进程（配置切换 / steer 方向表换表后的重新加载入口）。

        只做「停 → 起」，复用 `EngineSupervisor` 既有的启动重试、watchdog 与
        `on_ready` 回调；**不改动引擎行协议**。重启窗口内的对话请求按既有语义
        以 503（`engine_unavailable`）失败，不做排队等待。
        """
        await self.supervisor.stop()
        await self.supervisor.start()

    async def health(self) -> EngineStatus:
        return self.supervisor.status()

    def _on_engine_ready(self, protocol: Any) -> None:
        """supervisor 的 READY 回调：缓存引擎自述，供后续加载方向表 / 校验 compat。"""
        self._ready_info = dict(getattr(protocol, "engine_info", {}) or {})
        self._ready_info["max_context"] = getattr(protocol, "max_context", 0)
        self._check_profile(getattr(protocol, "max_context", 0))
        LOG.info("%s: 引擎就绪 %s", self.model.name, self._ready_info)

    def _check_profile(self, engine_max_context: int) -> None:
        """配置与 `cx_steer` 档案的流数一致性（不一致只告警，不阻断恒等轮）。"""
        try:
            profile = get_profile(self.model.tag)
        except KeyError:
            LOG.warning("%s: 未知模型档案 %s，跳过 compat 校验", self.model.name, self.model.tag)
            return
        if int(profile.n_streams) != int(self.model.n_streams):
            LOG.warning(
                "%s: n_streams 配置 %d 与档案 %d 不一致（write_weight 长度会错）",
                self.model.name, self.model.n_streams, profile.n_streams,
            )
        if int(engine_max_context or 0) and int(engine_max_context) > int(self.model.context_length):
            LOG.info(
                "%s: 引擎 max_context=%d 大于配置 context_length=%d",
                self.model.name, engine_max_context, self.model.context_length,
            )

    # ---- 推理 -----------------------------------------------------------
    @property
    def supports_vision(self) -> bool:
        """是否装配了视觉编码器（`app._preflight_vision` 据此决定 503 `main_visual_unavailable`）。"""
        return self._vision is not None

    def _require_vision(self) -> Any:
        if self._vision is None:
            raise vision.vision_error(
                "encoder_not_configured",
                f"{self.model.name}: 未装配视觉编码器（ImageEncoder），带图请求不得降级为纯文本",
            )
        return self._vision

    def _context_length(self) -> int:
        return int(getattr(self.model, "context_length", 0) or 0)

    def _geni_payload(
        self, req: GenRequest, encoded: Sequence[Any], ids: Sequence[int], sve_path: str
    ) -> tuple[dict[str, Any], dict[str, int]]:
        """带图负载 + 发车前 6 条硬校验（任一失败即不发 `GENI`）。"""
        payload = vision.build_geni_payload(
            req,
            ids,
            sve_path=sve_path,
            img_keys=[item.img_key for item in encoded],
        )
        options = req.vision
        stats = vision.check_geni_payload(
            ids=payload["ids"],
            img_keys=payload["img_keys"],
            n_rows=[int(item.n_rows) for item in encoded],
            sve_path=sve_path,
            max_new=int(payload["max_new"]),
            context_length=self._context_length(),
            total_image_tokens_max=int(
                getattr(options, "total_image_tokens_max", vision.TOTAL_IMAGE_TOKENS_MAX)
                or vision.TOTAL_IMAGE_TOKENS_MAX
            ),
        )
        return payload, stats

    def _engine(self) -> Any:
        proto = self._protocol or self.supervisor.protocol
        if proto is None:
            raise BackendError(f"{self.model.name}: 引擎未启动")
        return proto

    # ---- T9a：首 token 受控缓冲 -----------------------------------------
    def bind_decision_gate(self, gate: Any | None) -> None:
        """接/换 `FirstTokenGate`（T9a）：换轮时由调用方更新或清空。"""
        self.decision_gate = gate

    async def _gate_first_token(self) -> None:
        """首 token 闸：`hold` 期间**不**向客户端放行；`abandoned` 整轮作废（抛错）。"""
        gate = self.decision_gate
        if gate is None:
            return
        state = getattr(gate, "state", "released")
        if state == "hold":
            budget_s = max(0.005, float(getattr(gate, "wait_budget_ms", 250)) / 1000.0)
            deadline = time.perf_counter() + budget_s
            while getattr(gate, "state", "released") == "hold" and time.perf_counter() < deadline:
                await asyncio.sleep(0.005)
            state = getattr(gate, "state", "released")
            if state == "hold":
                # 预算用尽仍未裁决：按 identity 放行（引擎侧在窗口末尾同样是 identity release）
                gate.release(reason="gate_wait_timeout")
                state = "released"
        if state == "abandoned":
            raise BackendError("decision gate abandoned：bind 被拒/取消，不得向客户端放出首 token")
        mark = getattr(gate, "mark_stream_started", None)
        if callable(mark):
            mark()

    def _request_id(self, req: GenRequest) -> int:
        rid = int(req.request_id or 0)
        if rid <= 0:
            rid = self._next_request_id
        self._next_request_id = max(self._next_request_id + 1, rid + 1)
        return rid

    def _encode_prompt(
        self, messages: Sequence[ChatMessage], encoded: Sequence[Any] = ()
    ) -> list[int]:
        """`messages` → 引擎 ids；有图时必须走模板 parts + pad 展开（见 `_encode_prompt_vision`）。"""
        if encoded:
            return self._encode_prompt_vision(messages, encoded)
        if not messages:
            raise BackendError("messages 为空：引擎需要 ids，无法生成空 prompt")
        tok = self._get_tokenizer(required=True)
        template = getattr(tok, "apply_chat_template", None)
        if callable(template):
            try:
                rendered = template(
                    [{"role": m.role, "content": m.content} for m in messages],
                    add_generation_prompt=True,
                )
                ids = list(rendered) if not isinstance(rendered, str) else list(tok.encode(rendered))
                if ids:
                    return [int(t) for t in ids]
            except Exception as exc:  # noqa: BLE001 - 模板差异不应阻塞，退回兜底渲染
                LOG.debug("%s: apply_chat_template 失败，退回 render_prompt: %r", self.model.name, exc)
        ids = list(tok.encode(render_prompt(messages)))
        if not ids:
            raise BackendError("tokenizer 编码结果为空")
        return [int(t) for t in ids]

    def _encode_prompt_vision(
        self, messages: Sequence[ChatMessage], encoded: Sequence[Any]
    ) -> list[int]:
        """带图 prompt：模板 parts → ids → 把每图 1 个 pad 展开为 `n_rows` 个。

        **禁止** `render_prompt` 兜底：它不产 `vision_start/image_pad/vision_end`，
        引擎必然报 `image k has n rows but fewer <|image_pad|> tokens`。
        """
        if not messages:
            raise BackendError("messages 为空：引擎需要 ids，无法生成空 prompt")
        tok = self._get_tokenizer(required=True)
        template = getattr(tok, "apply_chat_template", None)
        if not callable(template):
            raise vision.vision_error(
                "chat_template_failed",
                f"{self.model.name}: 带图请求必须有 apply_chat_template（render_prompt 不产 vision 标记）",
            )
        try:
            rendered = template(_parts_messages(messages), add_generation_prompt=True)
        except Exception as exc:  # noqa: BLE001 - 带图路径不兜底，直接主视觉失败
            raise vision.vision_error(
                "chat_template_failed", f"{self.model.name}: 带图模板渲染失败: {exc}"
            ) from exc
        ids = list(rendered) if not isinstance(rendered, str) else list(tok.encode(rendered))
        if not ids:
            raise vision.vision_error("chat_template_failed", "带图模板编码结果为空")
        return vision.expand_image_pads(
            [int(t) for t in ids], [int(item.n_rows) for item in encoded]
        )

    def _get_tokenizer(self, *, required: bool) -> Any | None:
        if self._tokenizer is not None:
            return self._tokenizer
        if not self.model.tokenizer:
            if required:
                raise BackendError(
                    f"{self.model.name}: 未配置 tokenizer（Strata 引擎 ids in / ids out，GEN 必须给 ids）；"
                    "请在 configs/models/*.yaml 的 tokenizer 字段指定"
                )
            return None
        try:
            from transformers import AutoTokenizer  # 延迟导入：CPU 契约测试不依赖
        except ImportError as exc:
            raise BackendError("缺少 transformers：无法把 messages 编码成引擎所需 ids") from exc
        source = self.model.tokenizer
        candidate = resolve_path(source)
        if candidate.exists():
            source = str(candidate)
        self._tokenizer = AutoTokenizer.from_pretrained(source, trust_remote_code=False)
        return self._tokenizer

    def _decode(self, ids: Sequence[int]) -> str:
        tok = self._get_tokenizer(required=False)
        decode = getattr(tok, "decode", None)
        if not callable(decode) or not ids:
            return ""
        try:
            return str(decode([int(t) for t in ids]))
        except Exception:  # noqa: BLE001
            return ""

    async def _apply_steer(self, plan: SteerPlan | None, request_id: int) -> dict[str, Any]:
        if plan is None:
            return {}
        try:
            ack = await self.steer(plan, request_id)
        except SteerUnsupported as exc:
            if not plan.enabled:
                # 恒等轮：引擎不接受 STEER 也无碍（默认就是未注入状态），不算降级
                return {"applied": False, "degraded": False, "reason": "identity"}
            self._steer_degraded += 1
            self._last_steer_error = str(exc)
            LOG.warning("%s: STEER 不支持，降级恒等: %s", self.model.name, exc)
            return {"applied": False, "degraded": True, "reason": str(exc)}
        if plan.enabled:
            self._steer_applied += 1
        return {"applied": bool(plan.enabled), "degraded": bool(plan.degraded), **ack}

    async def chat(self, req: GenRequest) -> GenResult:
        if req.images:
            return await self._chat_vision(req)
        ids = self._encode_prompt(req.messages)
        request_id = self._request_id(req)
        payload = build_gen_payload(req, ids, request_id=request_id)
        steer_ack = await self._apply_steer(req.steer, request_id)
        proto = self._engine()
        chunks: list[TokenChunk] = []

        async def on_token(chunk: TokenChunk) -> None:
            if chunk.index == 0:
                await self._gate_first_token()
            chunks.append(chunk)

        started = time.perf_counter()
        done = await proto.request(request_id, payload, on_token)
        ttft_ms = done.get("first_token_ms")
        if ttft_ms is None:
            ttft_ms = (time.perf_counter() - started) * 1000.0
        return self._make_result(req, ids, chunks, done, float(ttft_ms), steer_ack)

    async def _chat_vision(self, req: GenRequest) -> GenResult:
        """带图非流式：编码 → 合并 → 发车前 6 条断言 → `GENI`（与 `STEER` 同请求）。"""
        encoder = self._require_vision()
        request_id = self._request_id(req)
        proto = self._engine()
        chunks: list[TokenChunk] = []

        async def on_token(chunk: TokenChunk) -> None:
            if chunk.index == 0:
                await self._gate_first_token()
            chunks.append(chunk)

        # 编码与"写 GENI 行"必须同一临界区（并发会把在途请求永久卡在 reading the prompt）
        async with encoder.io_lock:
            encoded = await encoder.encode_many(req.images)
            encoder.check_handles(encoded)           # 过期判定只在发 GENI 之前
            ids = self._encode_prompt(req.messages, encoded)
            merged = await encoder.combined(encoded)
            handles = [item.handle for item in encoded]
            started = time.perf_counter()
            try:
                payload, stats = self._geni_payload(
                    req, encoded, ids, encoder.engine_path(merged)
                )
                payload["request_id"] = request_id   # T9a P0：GENI 与 GBIND 同轮配对
                steer_ack = await self._apply_steer(req.steer, request_id)
                encoder.mark_in_flight(handles)
                try:
                    done = await proto.request(request_id, payload, on_token)
                finally:
                    encoder.release_in_flight(handles)
            finally:
                encoder.release(merged)              # 合并文件每请求一份，请求结束即删
        ttft_ms = done.get("first_token_ms")
        if ttft_ms is None:
            ttft_ms = (time.perf_counter() - started) * 1000.0
        meta = encoder.vision_meta(
            encoded, image_tokens=int(stats["image_tokens"]), done=done
        )
        return self._make_result(
            req, ids, chunks, done, float(ttft_ms), steer_ack, vision_meta=meta
        )

    async def chat_stream(self, req: GenRequest) -> AsyncIterator[TokenChunk]:
        source = (
            self._chat_stream_vision(req) if req.images else self._chat_stream_plain(req)
        )
        async for chunk in source:
            yield chunk

    async def _chat_stream_plain(self, req: GenRequest) -> AsyncIterator[TokenChunk]:
        ids = self._encode_prompt(req.messages)
        request_id = self._request_id(req)
        payload = build_gen_payload(req, ids, request_id=request_id)
        proto = self._engine()
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=64)
        meta: dict[str, Any] = {}

        async def run() -> None:
            try:
                steer_ack = await self._apply_steer(req.steer, request_id)
                meta["steer_ack"] = steer_ack
                if steer_ack:
                    # 流首元数据：app._stream 会吸收它并并入 plan（含 degraded/reason），
                    # 不会作为空内容分片发给客户端。
                    await queue.put(TokenChunk(index=0, text="", steer_ack=steer_ack))

                async def on_token(chunk: TokenChunk) -> None:
                    if chunk.index == 0:
                        await self._gate_first_token()
                    await queue.put(chunk)

                started = time.perf_counter()
                done = await proto.request(request_id, payload, on_token)
                if done.get("first_token_ms") is None:
                    done["first_token_ms"] = (time.perf_counter() - started) * 1000.0
                meta["done"] = done
            finally:
                await queue.put(_SENTINEL)

        task = asyncio.create_task(run(), name=f"cx-serve-stream-{request_id}")
        try:
            while True:
                item = await queue.get()
                if item is _SENTINEL:
                    break
                yield item
            await task
        finally:
            if not task.done():
                task.cancel()

    async def _chat_stream_vision(self, req: GenRequest) -> AsyncIterator[TokenChunk]:
        """带图流式：编码/合并/发车在同一临界区；合并文件删除放在 `run()` 的 `finally`。

        不放在生成器的 `finally`：客户端提前断开会与 `DONE` 竞争（引擎仍在读 SVE）。
        """
        encoder = self._require_vision()
        request_id = self._request_id(req)
        proto = self._engine()
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=64)
        meta: dict[str, Any] = {}

        async def run() -> None:
            merged = None
            try:
                async with encoder.io_lock:
                    encoded = await encoder.encode_many(req.images)
                    encoder.check_handles(encoded)
                    ids = self._encode_prompt(req.messages, encoded)
                    merged = await encoder.combined(encoded)
                    payload, stats = self._geni_payload(
                        req, encoded, ids, encoder.engine_path(merged)
                    )
                    payload["request_id"] = request_id   # T9a P0：GENI 与 GBIND 同轮配对
                    steer_ack = await self._apply_steer(req.steer, request_id)
                    meta["steer_ack"] = steer_ack
                    if steer_ack:
                        await queue.put(TokenChunk(index=0, text="", steer_ack=steer_ack))

                    async def on_token(chunk: TokenChunk) -> None:
                        if chunk.index == 0:
                            await self._gate_first_token()
                        await queue.put(chunk)

                    handles = [item.handle for item in encoded]
                    started = time.perf_counter()
                    encoder.mark_in_flight(handles)
                    try:
                        done = await proto.request(request_id, payload, on_token)
                    finally:
                        encoder.release_in_flight(handles)
                    if done.get("first_token_ms") is None:
                        done["first_token_ms"] = (time.perf_counter() - started) * 1000.0
                    meta["done"] = done
                    meta["vision"] = encoder.vision_meta(
                        encoded, image_tokens=int(stats["image_tokens"]), done=done
                    )
            finally:
                if merged is not None:
                    encoder.release(merged)
                await queue.put(_SENTINEL)

        task = asyncio.create_task(run(), name=f"cx-serve-stream-{request_id}")
        try:
            while True:
                item = await queue.get()
                if item is _SENTINEL:
                    break
                yield item
            await task
        finally:
            if not task.done():
                task.cancel()

    def _make_result(
        self,
        req: GenRequest,
        ids: Sequence[int],
        chunks: Sequence[TokenChunk],
        done: dict[str, Any],
        ttft_ms: float,
        steer_ack: dict[str, Any],
        vision_meta: dict[str, Any] | None = None,
    ) -> GenResult:
        text = "".join(c.text for c in chunks)
        token_ids = [c.token_id for c in chunks if c.token_id is not None]
        if not text and token_ids:
            text = self._decode(token_ids)
        completion = done.get("made")
        completion_tokens = int(completion) if isinstance(completion, int) else len(chunks)
        prompt_tokens = done.get("prompt_tokens")
        prompt_tokens = int(prompt_tokens) if isinstance(prompt_tokens, int) else len(ids)
        decode_ms = done.get("decode_ms")
        if isinstance(decode_ms, (int, float)) and float(decode_ms) > 0 and completion_tokens > 1:
            self._decode_tps = round((completion_tokens - 1) / (float(decode_ms) / 1000.0), 2)
        self._requests += 1
        self._tokens += completion_tokens
        self._record_ttft(ttft_ms)
        audit: dict[str, Any] = {
            "request_id": done.get("request_id", req.request_id),
            "finish": done.get("finish"),
            "reused": done.get("reused", 0),
            "decode_ms": decode_ms,
            "prompt_ms": done.get("prompt_ms"),
            "degraded": bool(steer_ack.get("degraded", False)),
            "steer_units": len(req.steer.units) if req.steer is not None else 0,
        }
        if req.stop:
            audit["stop_ignored"] = list(req.stop)   # 引擎协议没有 stop 字符串
        return GenResult(
            text=text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            timings=Timings(engine_first_token_ms=round(float(ttft_ms), 3)),
            steer_ack=steer_ack,
            audit=audit,
            finish_reason=str(done.get("finish") or "stop"),
            vision=dict(vision_meta or {}),
        )

    def _record_ttft(self, value: float) -> None:
        self._ttft_ms.append(float(value))
        if len(self._ttft_ms) > self._max_samples:
            del self._ttft_ms[: len(self._ttft_ms) - self._max_samples]

    # ---- 注入 -----------------------------------------------------------
    async def steer(self, plan: SteerPlan, request_id: int) -> dict[str, Any]:
        hidden, n_streams = self._shape(plan)
        payload = build_steer_payload(plan, request_id, hidden=hidden, n_streams=n_streams)
        proto = self._engine()
        timeout = float(self.service.engine_timeout_s) if self.service is not None else None
        try:
            ack = await proto.steer(payload, request_id, timeout_s=timeout)
        except (EngineSteerError, EngineTimeout, EngineRequestError, EngineDied) as exc:
            raise SteerUnsupported(str(exc)) from exc
        if not isinstance(ack, dict):
            ack = {}
        return {
            "request_id": int(request_id),
            "enabled": bool(payload.get("enabled", False)),
            "units": int(ack.get("units", len(payload.get("units") or []))),
            "loaded_dirs": ack.get("loaded_dirs"),
            "engine": dict(ack),
        }

    def _shape(self, plan: SteerPlan) -> tuple[int, int]:
        n_streams = int(plan.n_streams or self.model.n_streams)
        return self._hidden_size(), n_streams

    def _hidden_size(self) -> int:
        try:
            return int(get_profile(self.model.tag).hidden_size)
        except KeyError as exc:
            raise BackendError(f"未知模型档案 {self.model.tag}：无法确定 hidden（STEER 需要）") from exc

    # ---- 指标 -----------------------------------------------------------
    async def metrics(self) -> dict[str, Any]:
        status = self.supervisor.status()
        samples = sorted(self._ttft_ms)
        return {
            "backend": self.name,
            "model": self.model.name,
            "tag": self.model.tag,
            "engine": {
                "ok": status.ok,
                "state": status.state,
                "pid": status.pid,
                "message": status.message,
                "max_context": int(status.extra.get("max_context", 0) or 0),
                "restarts": int(status.extra.get("restarts", 0) or 0),
                "log_path": status.extra.get("log_path", ""),
            },
            "requests": self._requests,
            "tokens": self._tokens,
            "ttft_ms": {
                "basis": "critical",
                "count": len(samples),
                "last": round(float(samples[-1]), 3) if samples else 0.0,
                "p50": _percentile(samples, 50),
                "p95": _percentile(samples, 95),
                "target": float(self.model.ttft_target_ms),
            },
            "decode_tps": self._decode_tps,
            "steer": {
                "applied": self._steer_applied,
                "degraded": self._steer_degraded,
                "last_error": self._last_steer_error,
            },
            "ready_info": dict(self._ready_info),
        }

    # ---- 辅助 -----------------------------------------------------------
    @property
    def model_name(self) -> str:
        return self.model.name

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"StrataBackend(model={self.model.name!r}, tag={self.model.tag!r})"


__all__ = [
    "BackendError",
    "SteerUnsupported",
    "StrataBackend",
    "build_gen_payload",
    "build_steer_payload",
    "build_unit_payload",
    "render_prompt",
]