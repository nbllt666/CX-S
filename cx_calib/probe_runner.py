"""probe 子进程执行器：样本 → 聊天模板 token → 独立引擎进程（残差 dump / 全量 logits）。

口径（与 `tools/make_probe_prompts.py` / `cx_serve` 的引擎参数一致）：
- 编码一律复用 `data/models/tokenizer_qwen36` 的聊天模板：`system` 固定
  `"You are a helpful assistant."`，`user` 为样本文本，`add_generation_prompt=True`；
  单条超长按「头部 + 尾部 `TAIL_TOKENS`」截断到 `MAX_TOKENS` 以内（尾部是
  `<|im_start|>assistant` 框架，必须保留，否则 probe 语义漂移）；
- probe 与 logits 都跑**独立子进程**（`asyncio.create_subprocess_exec`），与在线推理
  服务（`cx_serve` + `configs/models/*.yaml`）不共享端口、不共享进程；
- 子进程输出落 `data/reports/calib_job_<id>.log`（调用方传 `log_path`），
  失败信息带 stderr 尾部 `STDERR_TAIL_CHARS` 字，便于排障；
- 协程取消（`asyncio.CancelledError`）时先 `kill` 子进程再上抛，不留孤儿进程。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

#: 聊天模板的 system 提示（与 `tools/make_probe_prompts.py` 的 ASSISTANT_SYS 同义）
SYSTEM_PROMPT = "You are a helpful assistant."

#: 单条样本的 token 上限（超出按「头 + 尾」截断）
MAX_TOKENS = 256

#: 截断时保留的尾部 token 数（`<|im_start|>assistant` 框架）
TAIL_TOKENS = 16

#: 失败信息里保留的 stderr 尾部字数
STDERR_TAIL_CHARS = 300

#: 引擎 stdout 的 probe 汇总行：`residual_dumps 124 ok, 0 failed -> <dir>`
RESIDUAL_PATTERN = re.compile(r"residual_dumps\s+(\d+)\s+ok,\s*(\d+)\s+failed")

#: 标定 probe 固定专家槽位（MoE 确定性 dump）：不做运行期换槽，同一序列逐 bit 可复现。
#: 对应引擎 `--fixed-experts`（= `STRATA_Q36_FIXED_SLOTS`，vender 文档里原本是测试开关）。
DETERMINISTIC_EXPERTS_FLAG = "--fixed-experts"

#: tokenizer 缓存（同一目录只装载一次；transformers 装载在 1s 量级）
_TOKENIZERS: dict[str, Any] = {}
_TOKENIZER_LOCK = threading.Lock()


class ProbeError(RuntimeError):
    """probe / logits 子进程失败（超时、非零退出、dump 数量不符、可执行文件缺失）。

    Attributes:
        message: 中文失败说明（可直接进 `job.json.error.message`）。
        stderr_tail: 子进程 stderr 尾部（最多 `STDERR_TAIL_CHARS` 字）。
    """

    def __init__(self, message: str, stderr_tail: str = "") -> None:
        super().__init__(message if not stderr_tail else f"{message}；stderr 尾部：{stderr_tail}")
        self.message = message
        self.stderr_tail = stderr_tail


# --------------------------------------------------------------------------
# 日志
# --------------------------------------------------------------------------
def _stamp() -> str:
    """本地时间戳（`YYYY-MM-DDTHH:MM:SS`，与终端输出规范一致）。"""
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def log_line(log_path: str | Path | None, level: str, message: str, *, elapsed: float | None = None) -> None:
    """向作业日志追加一行 `时间戳 [级别] 内容 (elapsed ...)`；`log_path=None` 时静默。"""
    if log_path is None:
        return
    text = f"{_stamp()} [{level}] {message}"
    if elapsed is not None:
        text += f" (elapsed {elapsed:.2f}s)"
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(text + "\n")


# --------------------------------------------------------------------------
# 编码
# --------------------------------------------------------------------------
def load_tokenizer(tokenizer_dir: str | Path) -> Any:
    """装载（并缓存）tokenizer；目录不存在时抛 `ProbeError`。"""
    key = str(Path(tokenizer_dir).resolve())
    with _TOKENIZER_LOCK:
        cached = _TOKENIZERS.get(key)
        if cached is not None:
            return cached
        if not Path(key).is_dir():
            raise ProbeError(f"tokenizer 目录不存在: {key}")
        try:
            from transformers import AutoTokenizer
        except ImportError as exc:  # pragma: no cover - 环境缺依赖
            raise ProbeError(f"未安装 transformers，无法编码样本: {exc}") from exc
        try:
            tokenizer = AutoTokenizer.from_pretrained(key, trust_remote_code=True)
        except Exception as exc:  # noqa: BLE001 - 装载失败统一转 ProbeError
            raise ProbeError(f"tokenizer 装载失败（{key}）：{type(exc).__name__}: {exc}") from exc
        _TOKENIZERS[key] = tokenizer
        return tokenizer


def truncate_ids(ids: Sequence[int], max_tokens: int = MAX_TOKENS, tail: int = TAIL_TOKENS) -> list[int]:
    """超长时保留「头部 + 尾部框架 token」（与 `make_probe_prompts._truncate_ids` 同口径）。"""
    values = [int(i) for i in ids]
    if len(values) <= max_tokens:
        return values
    keep_tail = max(1, min(int(tail), max_tokens))
    head = max(1, max_tokens - keep_tail)
    return values[:head] + values[-keep_tail:]


def _encode_one(tokenizer: Any, text: str) -> list[int]:
    """单条样本文本 → chat 模板渲染 → token ids（已截断）。"""
    rendered = tokenizer.apply_chat_template(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        tokenize=False,
        add_generation_prompt=True,
    )
    ids = tokenizer(rendered, add_special_tokens=False)["input_ids"]
    return truncate_ids(ids)


def encode_samples(pos: list[str], neg: list[str], tokenizer_dir: str | Path) -> list[tuple[str, list[int]]]:
    """把正/负样本编码成 `[(name, ids), ...]`，命名 `pos_00` / `neg_00`（顺序即列表顺序）。

    Args:
        pos: 正极样本文本（已由调用方去重/去空白）。
        neg: 负极样本文本。
        tokenizer_dir: tokenizer 目录（`data/models/tokenizer_qwen36`）。

    Raises:
        ProbeError: tokenizer 缺失/装载失败，或某条样本编码为空。
    """
    tokenizer = load_tokenizer(tokenizer_dir)
    out: list[tuple[str, list[int]]] = []
    for prefix, texts in (("pos", pos), ("neg", neg)):
        for index, text in enumerate(texts):
            ids = _encode_one(tokenizer, text)
            if not ids:
                raise ProbeError(f"{prefix} 第 {index} 条样本编码为空（文本可能只有空白）")
            out.append((f"{prefix}_{index:02d}", ids))
    return out


def chat_template_sha256(tokenizer_dir: str | Path) -> str:
    """聊天模板指纹（`chat_template.jinja` 优先，缺失时取 `tokenizer_config.json` 的模板串）。

    Raises:
        ProbeError: 两种来源都取不到模板（不允许用占位零串进 `compat.json`）。
    """
    root = Path(tokenizer_dir)
    jinja = root / "chat_template.jinja"
    if jinja.is_file():
        return hashlib.sha256(jinja.read_bytes()).hexdigest()
    config_path = root / "tokenizer_config.json"
    if config_path.is_file():
        try:
            doc = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProbeError(f"tokenizer_config.json 解析失败: {exc}") from exc
        template = doc.get("chat_template")
        if isinstance(template, str) and template.strip():
            return hashlib.sha256(template.encode("utf-8")).hexdigest()
    raise ProbeError(f"找不到聊天模板（{root} 下既无 chat_template.jinja 也无 tokenizer_config.chat_template）")


# --------------------------------------------------------------------------
# probe 输入产物
# --------------------------------------------------------------------------
def write_probe_tsv(path: str | Path, samples: Sequence[tuple[str, list[int]]]) -> Path:
    """写引擎 `--probe-file` 的 TSV：`<name>\\t<id,id,...>\\n`（无表头）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as fh:
        for name, ids in samples:
            fh.write(name + "\t" + ",".join(str(int(i)) for i in ids) + "\n")
    return target


def build_probe_manifest(
    samples: Sequence[tuple[str, list[int]]],
    *,
    tokenizer_dir: str | Path,
    model_key: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """probe 输入的溯源清单（`calibrate_from_residuals` 要求 `chat_template_sha256` 64 位）。"""
    tokenizer_json = Path(tokenizer_dir) / "tokenizer.json"
    counts = {"pos": 0, "neg": 0}
    for name, _ in samples:
        group = name.rsplit("_", 1)[0]
        counts[group] = counts.get(group, 0) + 1
    tokens = [len(ids) for _, ids in samples]
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model_key": model_key,
        "tokenizer": str(tokenizer_dir),
        "tokenizer_sha256": (
            hashlib.sha256(tokenizer_json.read_bytes()).hexdigest() if tokenizer_json.is_file() else ""
        ),
        "chat_template_sha256": chat_template_sha256(tokenizer_dir),
        "system_prompt": SYSTEM_PROMPT,
        "max_tokens": MAX_TOKENS,
        "truncation": f"head(max_tokens-{TAIL_TOKENS}) + tail({TAIL_TOKENS})",
        "probe_count": len(samples),
        "groups": dict(sorted(counts.items())),
        "tokens_min": min(tokens) if tokens else 0,
        "tokens_max": max(tokens) if tokens else 0,
        "tokens_total": sum(tokens),
        "probe_sha256": {name: hashlib.sha256(",".join(str(int(i)) for i in ids).encode("ascii")).hexdigest()
                         for name, ids in samples},
    }
    if extra:
        manifest.update(extra)
    return manifest


# --------------------------------------------------------------------------
# 子进程
# --------------------------------------------------------------------------
def _tail(text: str, limit: int = STDERR_TAIL_CHARS) -> str:
    """取文本尾部（去掉首尾空白），用于错误信息。"""
    stripped = text.strip()
    return stripped[-limit:] if len(stripped) > limit else stripped


def _is_wsl_launcher(engine_exe: str | Path) -> bool:
    """是否通过 `wsl.exe` 启动引擎（本机联调档）；是则路径要转成 `/mnt/<drive>/...`。"""
    return "wsl" in Path(str(engine_exe)).name.lower()


def to_engine_path(value: str | Path, *, wsl: bool) -> str:
    """把宿主机路径转成引擎能读的路径：WSL 启动器下 `C:\\a\\b` → `/mnt/c/a/b`。"""
    text = str(value)
    if not wsl:
        return text
    match = re.match(r"^([A-Za-z]):[\\/](.*)$", text)
    if match is None:
        return text
    return f"/mnt/{match.group(1).lower()}/" + match.group(2).replace("\\", "/")


async def _exec(
    argv: Sequence[str],
    *,
    timeout_s: float,
    log_path: str | Path | None,
    what: str,
) -> tuple[int, str, str]:
    """跑一个子进程并收齐 stdout/stderr（超时与取消都先 kill 再上抛）。"""
    command = [str(part) for part in argv]
    started = time.monotonic()
    log_line(log_path, "INFO", f"{what} 启动：{command[0]}（{len(command)} 个参数）")
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except (OSError, ValueError) as exc:
        log_line(log_path, "ERROR", f"{what} 启动失败：{exc}", elapsed=time.monotonic() - started)
        raise ProbeError(f"{what} 子进程启动失败（{command[0]}）：{exc}") from exc

    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=float(timeout_s))
    except asyncio.TimeoutError as exc:
        # 超时：先杀进程再上抛，避免一个卡住的引擎继续占着 GPU
        try:
            proc.kill()
        except ProcessLookupError:  # pragma: no cover - 进程已自行退出
            pass
        await proc.wait()
        elapsed = time.monotonic() - started
        log_line(log_path, "ERROR", f"{what} 超时（{timeout_s}s）已终止", elapsed=elapsed)
        raise ProbeError(f"{what} 超时（{timeout_s}s）已终止，可调大 probe_timeout_s") from exc
    except asyncio.CancelledError:
        try:
            proc.kill()
        except ProcessLookupError:  # pragma: no cover - 进程已自行退出
            pass
        await proc.wait()
        log_line(log_path, "ERROR", f"{what} 被取消，子进程已终止",
                 elapsed=time.monotonic() - started)
        raise

    elapsed = time.monotonic() - started
    stdout = stdout_b.decode("utf-8", errors="replace")
    stderr = stderr_b.decode("utf-8", errors="replace")
    log_line(log_path, "INFO", f"{what} 结束，returncode={proc.returncode}", elapsed=elapsed)
    if stdout.strip():
        log_line(log_path, "INFO", f"{what} stdout 尾部：{_tail(stdout)}")
    if stderr.strip():
        log_line(log_path, "INFO", f"{what} stderr 尾部：{_tail(stderr)}")
    return int(proc.returncode or 0), stdout, stderr


async def run_probe(
    engine_exe: str | Path,
    engine_args: Sequence[str],
    tsv_path: str | Path,
    dump_dir: str | Path,
    timeout_s: float,
    *,
    log_path: str | Path | None = None,
) -> dict[str, Any]:
    """跑独立引擎进程导出逐条 probe 的逐层残差。

    命令形状：`<engine_exe> <engine_args...> --probe-file <tsv> --dump-residuals-dir <dump>`。

    Args:
        engine_exe: 引擎可执行文件路径（`build/engine/strata-q36`）。
        engine_args: 引擎参数（配置 `engine_args`，不含 `--serve`）。
        tsv_path: `write_probe_tsv` 产出的 TSV。
        dump_dir: 残差 dump 目录（不存在会自动创建）。
        timeout_s: 等待上限（秒）。
        log_path: 作业日志路径（可选）。

    Returns:
        `{"ok": int, "failed": int, "dump_dir": str, "elapsed_s": float, "stdout_tail": str}`。

    Raises:
        ProbeError: 超时 / 非零返回 / 未出现汇总行 / ok 数量与 TSV 行数不符。
    """
    tsv = Path(tsv_path)
    dump = Path(dump_dir)
    expected = sum(1 for line in tsv.read_text(encoding="utf-8").splitlines() if line.strip())
    if expected <= 0:
        raise ProbeError(f"probe TSV 为空: {tsv}")
    dump.mkdir(parents=True, exist_ok=True)

    argv = [
        str(engine_exe),
        *[str(arg) for arg in engine_args],
        # MoE 确定性 dump：固定专家槽位，避免换槽改变逐专家累加顺序
        *([] if DETERMINISTIC_EXPERTS_FLAG in engine_args else [DETERMINISTIC_EXPERTS_FLAG]),
        "--probe-file",
        to_engine_path(tsv, wsl=_is_wsl_launcher(engine_exe)),
        "--dump-residuals-dir",
        to_engine_path(dump, wsl=_is_wsl_launcher(engine_exe)),
    ]
    started = time.monotonic()
    code, stdout, stderr = await _exec(argv, timeout_s=timeout_s, log_path=log_path, what="probe")
    if code != 0:
        raise ProbeError(f"probe 子进程返回码 {code}（期望 0）", _tail(stderr))

    match = RESIDUAL_PATTERN.search(stdout)
    if match is None:
        raise ProbeError("probe stdout 未出现 `residual_dumps N ok, M failed` 汇总行", _tail(stderr))
    ok, failed = int(match.group(1)), int(match.group(2))
    if failed or ok != expected:
        raise ProbeError(
            f"probe dump 数量不符：期望 {expected} 条全部成功，实得 ok={ok} failed={failed}",
            _tail(stderr),
        )
    return {
        "ok": ok,
        "failed": failed,
        "dump_dir": str(dump),
        "elapsed_s": round(time.monotonic() - started, 3),
        "stdout_tail": _tail(stdout),
    }


async def run_logits(
    engine_exe: str | Path,
    engine_args: Sequence[str],
    ids: Sequence[int],
    n: int,
    out_path: str | Path,
    steer_line: str | Path | None = None,
    *,
    timeout_s: float = 300.0,
    log_path: str | Path | None = None,
) -> bytes:
    """跑一次 `--tokens ... --n N --dump-full-logits`，返回 logits dump 的原始字节。

    `steer_line` 非空时追加 `--steer-vectors <line 所在目录>/steer_vectors.json
    --steer-json <line 文件>`（一次性 STEER 注入，用于注入前后 KL 对拍）。

    Args:
        engine_exe: 引擎可执行文件路径。
        engine_args: 引擎参数（不含 `--serve`）。
        ids: prompt token ids。
        n: 生成的 decode 步数（logits dump 行数 ≈ `n`）。
        out_path: logits dump 落盘路径（f32 `[steps][vocab]`）。
        steer_line: 单行 `STEER {...}` 文件路径；`None` = 恒等基线。
        timeout_s: 等待上限（秒）。
        log_path: 作业日志路径（可选）。

    Returns:
        落盘文件的原始字节。

    Raises:
        ProbeError: 超时 / 非零返回 / 文件缺失或为空。
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wsl = _is_wsl_launcher(engine_exe)
    argv = [
        str(engine_exe),
        *[str(arg) for arg in engine_args],
        "--tokens",
        ",".join(str(int(i)) for i in ids),
        "--n",
        str(int(n)),
        "--dump-full-logits",
        to_engine_path(out.resolve(), wsl=wsl),
    ]
    if steer_line is not None:
        # 相对路径先解析成绝对路径，否则 WSL 启动器下反斜杠会被当转义符吃掉
        line_path = Path(steer_line).resolve()
        argv += [
            "--steer-vectors",
            to_engine_path(line_path.parent / "steer_vectors.json", wsl=wsl),
            "--steer-json",
            to_engine_path(line_path, wsl=wsl),
        ]
    started = time.monotonic()
    code, _stdout, stderr = await _exec(
        argv, timeout_s=timeout_s, log_path=log_path, what="logits"
    )
    if code != 0:
        raise ProbeError(f"logits 子进程返回码 {code}（期望 0）", _tail(stderr))
    if not out.is_file():
        raise ProbeError(f"logits dump 文件未生成: {out}", _tail(stderr))
    payload = out.read_bytes()
    if not payload:
        raise ProbeError(f"logits dump 文件为空: {out}", _tail(stderr))
    log_line(log_path, "INFO", f"logits dump {len(payload)} B -> {out}",
             elapsed=time.monotonic() - started)
    return payload


__all__ = [
    "MAX_TOKENS",
    "ProbeError",
    "RESIDUAL_PATTERN",
    "STDERR_TAIL_CHARS",
    "SYSTEM_PROMPT",
    "TAIL_TOKENS",
    "build_probe_manifest",
    "chat_template_sha256",
    "encode_samples",
    "load_tokenizer",
    "log_line",
    "run_logits",
    "run_probe",
    "truncate_ids",
    "write_probe_tsv",
]
