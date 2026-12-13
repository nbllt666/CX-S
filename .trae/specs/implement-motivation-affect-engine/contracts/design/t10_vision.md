# T10 视觉接入设计草案（预研 · 未实现 · 未冻结）

> **状态**：`draft-preview`。本文件是**设计草案**，不是契约、不是实现记录、不是验收依据。
> 文中所有 `def` / 类 / 字段均为**拟议接口**，仓库中**尚不存在**（`cx_serve/vision.py` 至今不存在，`cx_serve` 对 `vision|image|mmproj` 零命中）。
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`、非三件套、不具契约效力）。
> **上游输入**：`contracts/runtime/vision_protocol.md`（draft-v2）、`contracts/runtime/visual_handle.schema.json`、`contracts/runtime/engine_timing.schema.json`、`contracts/core/errors.md`（§1 码表 / §5 主视觉链码组）、《视觉接入参考分析》（下称「参考分析」）与《T2b 真机事实》（下称「T2b 事实」）及其机器可读产物 `data/reports/motivation_v2/t2b_runtime_facts.json`（下称 facts JSON）。
> **未做的事**：不写生产代码、不改 schema、不改 `public/`、不改 `vendor/`、不跑真实引擎。

---

## 1. 目标与非目标

### 1.1 目标（T10 首版必须交付的能力）

1. `/v1/chat/completions` 接受 OpenAI content parts（`text` + `image_url` data URL），旧字符串 `content` **逐字节等价**保持。
2. 图片 → 归一化字节 → sha256 身份 → `strata-vision` `ENC` → SVE → `GENI` 全链路跑通。
3. 同一图多轮只编码一次（`vision_encode_calls == 1`），并给出可审计的计数与证据。
4. 带图请求与 STEER 同请求可用（真机已证），失败按 `core/errors.md` 的主视觉链码组返回。
5. 编码器**常驻 + 预热**，且 `encode_ms` 与进程启动耗时**分开计**。

### 1.2 非目标（首版显式不做）

| 不做 | 理由 |
|---|---|
| `BGENI` 批形态 | 现役 `n_streams=1`、单请求串行，`GENI` 足够（参考分析 §4.2） |
| 引擎内置 ViT tap（block_00-26 / pooler） | `own/` 无导出点（`vit_geometry.cpp:118` 拒 deepstack）；属架构分叉，需人类裁决，另立任务 |
| 引擎侧新增原语（请求级 bind ack / `t1` 标记） | 需改 `vendor/`（s0601 + 人类授权）；请求级 ack 归 `t9_bind_ack.md`（`GBIND`/`BIND_OK`），`t1` 首版用 `PP` 代理点（`vision_protocol.md §6.1`） |
| GPU 编码器构建 | 未构建、未测（U1）；首版只接 CPU ELF，接口预留 `--gpu` 开关 |
| `http(s)` / 本地路径图片 | SSRF 与任意文件读取面（`vision_protocol.md §1.2`），只收 `data:` |
| 多图 > 4 张 / 总 image token > 1024 | 仍是待冻结容量假设（U5） |

---

## 2. 必须遵守的真机事实（设计约束）

| 事实 | 数值 / 结论 | 对设计的硬约束 |
|---|---|---|
| 编码耗时（F1） | 240 行 1.75–1.85 s、260 行 1.86–1.89 s、1024 行 13.35–13.72 s | `encode_ms` **只**取 `OK` 第 5 字段 |
| 进程启动（F1） | spawn→`READY` 14.6–16.3 s（0.9 GB mmproj） | 必须常驻 + 启动预热；冷启动等待单列，不进 `encode_ms`/`t0～t6` |
| 冷启动总等待（F1） | 240 行 16.4–18.0 s、1024 行 28.2–28.6 s | 首个带图请求必须等**同一**进程就绪，不得另起第二个 |
| `GENI` + `STEER`（F2） | `units=2`、`injected_layers=7`、`identity_ok=true`、`inject_failures=0` | 带图请求不禁止同时注入；但**不得**等待 `STEER_OK` 才发 `GENI` |
| 生成中补发 STEER（F2） | `STEER_OK` 与 `DONE` 同毫秒、`DONE` 在前 | `t4` 取"写 `STEER` 行"时刻；ack 时间只进审计（`steer_ack_lag_ms`） |
| 模板 pad（F3） | 每图恒 1 个 `image_pad`（1 图 23 ids、2 图 28 ids） | 服务侧必须把 1 个 pad 展开成 `n_rows` 个 |
| `DONE.reused`（F4） | `[0,0,289,0]`：原样重发不复用、严格延伸才复用、换图归零 | 不得把"复用"当作编码去重的验证手段；审计并列记录两个事实 |
| `--vision`×`--fixed-experts`（F5） | 可同时启动、单请求等价 | 配置层允许二者并存；长生成等价未测（首版不据以优化） |
| `n_rows` 漂移（D1） | shapes 原图 **260** 行（20×13），240 只对 640×384 成立 | 禁止硬编码 `n_rows`；断言只用 `OK` 返回值 |
| 旧 ids（D2） | `image_prompt.json` 尾部 `[…248068,271,248069,271]` 属旧渲染 | 测试基准用当前模板渲染（尾部 `[…248068,198]`） |
| 无 `t1` 标记（D3） | serve 模式无 `N picture(s), M rows` | `t1` = 首个 `PP` 到达的代理点，审计标 `t1_source="pp_proxy"` |

---

## 3. `cx_serve/vision.py`（新建）接口设计

> 定位：**唯一**编码器适配层。`backends/` 不直接 spawn 进程，`app.py` 不碰 SVE 字节。
> 分两块：**纯函数**（可单测、无 I/O）与 **`ImageEncoder`**（持进程与缓存）。

### 3.1 纯函数（无 I/O，可直接单测）

```python
def normalize_image(raw: bytes, mime: str) -> tuple[bytes, str]: ...
def content_identity(normalized: bytes) -> tuple[str, str, str]: ...   # (content_sha256, vision_handle, engine_img_key)
def expand_image_pads(ids: Sequence[int], n_rows: Sequence[int]) -> list[int]: ...
def build_geni_payload(req, ids: Sequence[int], *, sve_path: str, img_keys: Sequence[str]) -> dict[str, Any]: ...
def merge_sve(parts: Sequence[Path], out: Path) -> int: ...           # 返回总字节数
```

| 函数 | 约定 |
|---|---|
| `normalize_image` | PNG/BMP/GIF 字节直通；JPEG `Orientation==1` 直通、否则摆正转 PNG；WebP/TIFF/AVIF 转 PNG；输出必须 strip metadata 且**确定性**（同输入两次不同进程 sha256 相同）。U3 未闭合：与 vendor 的"JPEG 摆正后仍存 JPEG"**未对拍**，差异只影响跨实现比对，不影响本仓自洽 |
| `content_identity` | `content_sha256 = sha256(normalized).hexdigest()`；`vision_handle = sha[:32]`；`engine_img_key = handle[:16]`。**禁止**用 embedding 浮点求 hash（引擎退化路径 `q36_engine.cu:5066`） |
| `expand_image_pads` | 只展开"紧跟 `248053`（vision_start）之后的那 1 个 `248056`"；散落 pad 原样保留为字面量（`server.py:6142,6151-6152`）；**展开数必须等于 `n_rows[i]`，数量不符抛 `VisionProtocolError`（→ `main_visual_unavailable`），不做"尽力而为"**。多图按出现顺序消费 `n_rows` 列表 |
| `build_geni_payload` | 返回 `{"max_new", "ids", "sampling", "emb": sve_path, "img_keys": [...]}`；`img_keys` 是**顶层**字段，`sampling` 里只放 `temperature/top_p`（`GEN_SAMPLING_KEYS` 白名单不含 `img_keys`，`line_protocol.py:300-304`） |
| `merge_sve` | 按 parts 顺序**原样拼接**各图 SVE（每条自带 5-int32 头）；返回总字节数用于审计 |

### 3.2 `ImageEncoder`（常驻/按需双模）

```python
class Encoded(TypedDict):
    handle: str            # vision_handle（32 hex）
    content_sha256: str    # 64 hex
    sve_path: Path         # 单图 SVE（WSL 可见路径）
    n_rows: int
    nx: int
    ny: int
    encode_ms: float       # 只含编码
    startup_ms: float | None   # 仅本次 spawn 时有值
    encoder_state: str     # "warm" | "cold"

class ImageEncoder:
    def __init__(self, cfg: VisionConfig) -> None: ...
    async def start(self) -> None: ...                  # 预热：spawn + 等 READY，不发 ENC
    async def stop(self) -> None: ...                   # 发 QUIT，等退出；幂等
    def is_warm(self) -> bool: ...
    async def encode_one(self, source: ImageSource) -> Encoded: ...
    async def encode_many(self, sources: Sequence[ImageSource]) -> list[Encoded]: ...
    def all_cached(self, sources: Sequence[ImageSource]) -> bool: ...   # 不 spawn、不唤醒
    async def combined(self, items: Sequence[Encoded]) -> Path: ...     # 每请求一份合并文件
    def release(self, combined_path: Path) -> None: ...                 # finally 删除合并文件
    @property
    def counters(self) -> dict[str, int]: ...
```

**spawn 策略（常驻优先 / 按需兜底）**

| 状态 | 触发 | 行为 |
|---|---|---|
| 预热 | 服务 `start()` | 后台 `spawn` → 等 `READY <n_embd> own`；**不发 `ENC`**；失败只记日志，不阻塞启动 |
| warm | `READY` 已到且进程存活 | 直接 `ENC`，`vision_wakeups` 不自增 |
| cold | 预热失败或进程已退出 | 首个带图请求按需 `spawn` 一次并等 `READY`（`vision_wakeups += 1`）；同进程内后续请求复用 |
| 崩溃 | 读到 EOF / 非零退出 | 当前请求 → `main_visual_unavailable`；**不得静默重启后重试同一请求**（可能违反 `t6` 分界线），重启只在 `DONE` 之后的下一个请求前发生 |

**缓存键与落盘（四闸的前三闸）**

- 键：`vision_handle`（= `content_sha256[:32]`）；缓存值 `(sve_path, n_rows, nx, ny, encode_ms, created_at)`。
- 键冲突检测：同一 `engine_img_key`（16 hex）出现不同 `content_sha256` → 视为致命错误，拒绝复用该键并报审计（`vision_protocol.md §3`）。
- 落盘：单图 `<vision_handle>.sve` 于 `cfg.cache_dir`，路径**不得含空格**（`^\S+$`）。
- TTL：默认 1 h（对齐 `motivation_v2_config.temporary_file_ttl_h`）；LRU 上限 64 条；**先到先删**。
- `in_flight` 保护：已进入某次 `GENI` 但尚未 `DONE` 的 SVE 禁止被 TTL/LRU 淘汰（`vision_protocol.md §4.2`）。
- 合并文件：每请求一份、`finally` 删除（对齐 `server.py:6204-6213`）。
- 过期判定：只在**发 GENI 之前**；命中过期 handle → `vision_handle_expired`（409）。

**并发与串行**

- 编码与 `GENI` 共用**同一把 asyncio 锁**（`server.py:6125-6128`：并发会把在途请求永久卡在 reading the prompt）；`n_streams=1` 不构成豁免。
- 锁粒度：`encode_one` / `combined` / `request(emb=...)` 的"写 GENI 行"必须在同一临界区内串接，避免编码完成到发车之间被别的请求插入。
- 编码器进程内命令必须**一问一答**（`ENC` 与 `OK/ERR` 严格配对），不得流水线并发写多行。

**错误映射**（统一抛 `VisionError(cause, code)`，由 `app.py` 转 `ContractError`）

| 现象 | `details.cause` | 码 |
|---|---|---|
| base64 / 解码 / MIME 失败 | — | `image_invalid` / `image_unsupported_type` |
| 超 32 MiB / base64 超 44,739,244 字符 | — | `image_too_large` |
| `ERR cannot load the vision encoder …` | `encoder_load_failed` | `main_visual_unavailable` |
| `ERR cannot read the image …` | `image_read_failed` | `main_visual_unavailable`（一次强制转码重试后再判） |
| `ERR … over the limit of N` | `over_token_limit` | `main_visual_unavailable`（**优先服务侧预判 400**） |
| 进程 EOF / 超时 | `encoder_died` / `encoder_timeout` | `main_visual_unavailable` |
| pad 展开数 ≠ `n_rows` | `pad_row_mismatch` | `main_visual_unavailable`（本地断言，不发车） |

---

## 4. `cx_serve/types.py` 的 content parts 结构

> 原则：**只扩数据类，不扩 `EngineBackend` 协议**（改协议会破契约，参考分析 §1.6）。

```python
# 拟议：结构化 parts（TypedDict 而非运行时类，避免与 JSON 形态分叉）
class TextPart(TypedDict):        type: Literal["text"];      text: str
class ImageUrlPart(TypedDict):    type: Literal["image_url"]; image_url: ImageUrl
class ImageUrl(TypedDict):        url: str            # 只接受 data:<mime>;base64,<payload>

ContentPart = TextPart | ImageUrlPart          # 其它 type → 400 images_unsupported

@dataclass
class ChatMessage:
    role: str
    content: str | list[ContentPart]           # 旧 str 形态必须逐一等价（回归项）
    # 派生字段（由 app 解析后填入，不来自客户端）
    images: list["ImageSource"] = field(default_factory=list)

@dataclass
class ImageSource:
    data: bytes                # 归一化后字节
    mime: str
    content_sha256: str        # 归一化字节的 sha256（64 hex）
    detail: str | None = None  # 允许出现但忽略

@dataclass
class VisionOptions:           # 每请求覆盖项（默认取 VisionConfig）
    max_image_tokens: int = 300
    images_per_request_max: int = 4

@dataclass
class GenRequest:
    ...                        # 现有字段不变
    images: list[ImageSource] = field(default_factory=list)
    vision: VisionOptions | None = None

@dataclass
class GenResult:
    ...                        # 现有字段不变
    vision: dict[str, Any] = field(default_factory=dict)
    # vision = {"images":[{handle,content_sha256,n_rows,nx,ny,sve_bytes,encode_ms,encoder_state}],
    #           "encode_calls": int, "cache_hits": int, "image_tokens": int,
    #           "t1_source": "pp_proxy", "encoder_startup_ms": float|None,
    #           "steer_ack_lag_ms": float|None, "done_reused": int}
```

约束：

1. `ChatMessage.role` 与 `GenResult` 现有字段**一个不改名**；新增字段全部有默认值（向后兼容）。
2. `EngineBackend` 协议（`chat` / `chat_stream` / `steer` / `metrics` …）签名**不动**。
3. `GenResult.vision` 不得为空对象与"有图但没元数据"并存：有图请求若 `vision == {}`，属实现缺陷。

---

## 5. `cx_serve/app.py` 校验

### 5.1 `_check_messages` 扩展（现位于 `app.py:1442-1457`）

| 检查 | 规则 | 失败码 |
|---|---|---|
| `content` 类型 | `str`（旧形态，逐字节等价）或非空 `list` | `messages[i].content 必须是字符串或 parts 数组`（400，无专用码） |
| parts 元素 | 必须是 object 且 `type ∈ {text, image_url}` | `images_unsupported` |
| `text` part | `text` 必须是 `str`（可空串） | 400（无专用码） |
| `image_url.url` | 必须匹配 `^data:[-\w.+]+/[-\w.+]+;base64,[A-Za-z0-9+/=]+$` | `image_invalid` |
| 图数 | `≤ images_per_request_max`（草案 4，U5 待冻结） | `images_unsupported` |
| 全空 | 空数组 / 全空 text 且无图 | `image_invalid` |

### 5.2 新增 `_check_images(body) -> list[ImageSource]`

顺序固定为"**先按长度预判，再解码**"（禁止"先 200 后 ERR"）：

1. `base64` 长度 > 44,739,244 → `image_too_large`（未解码即拒）。
2. `base64.b64decode(validate=True)` 失败 → `image_invalid`。
3. 原始字节 > 32 MiB（33,554,432 B）→ `image_too_large`。
4. MIME 白名单（直通 png/jpeg/bmp/gif；转码 webp/tiff/avif）之外 → `image_unsupported_type`。
5. `normalize_image` 失败 → `image_invalid`。
6. 预算预检：`len(ids) + Σ n_rows + max_new ≤ context_length`（当前 2048）→ 超限 400，**禁止截断**。注意 `n_rows` 只有编码后已知，故本步在编码后、发车前做一次硬校验（§6）。

### 5.3 `chat_completions` 串联（`app.py:260-296`）

保持现有顺序 `_check_model → _check_messages → extract_steer → orch.prepare → _apply_steer → GenRequest`，仅在 `_check_messages` 内解析 parts 并产出 `ImageSource`；`GenRequest.images` 透传。流式/非流式两条路径（`app.py:299-312`、`L314-327`）都必须覆盖——`chat_stream` 的 `finally` 必须删除合并文件。

### 5.4 无图路径的强约束

`images == []` 时，`_encode_prompt` 的输入、`GEN` 行文本、`DONE` 解析**必须与改动前逐字节相同**；任何差异视为回归失败（这是唯一能证明"没把非视觉链路改坏"的判据）。

---

## 6. `cx_serve/backends/strata.py` 分支

| 位置 | 现状 | 拟议改动 |
|---|---|---|
| `build_gen_payload`（`strata.py:69-78`） | 只产 `max_new/ids/sampling` | **不动**；有图走 `vision.build_geni_payload` |
| `_encode_prompt`（`strata.py:255-274`） | `[{role, content(str)}]` → `apply_chat_template` | 新增可选参 `images: Sequence[Encoded]`；`content` 传 parts 数组（`{"type":"text"}` / `{"type":"image_url","image_url":{"url":data_url}}`）；模板返回后用 `expand_image_pads(ids, [e.n_rows ...])` 展开；**兜底 `render_prompt` 不允许出现在带图路径**（它不产 vision 标记 → 必然 `ERR`），带图时模板失败直接 `main_visual_unavailable` |
| `chat`（`strata.py:324-340`） | 只发 `GEN` | 有图：`async with vision_lock:` → `encode_many` → `combined` → `proto.request(..., payload=geni_payload)` → `finally release(combined)`；无图路径字节不变 |
| `chat_stream`（`strata.py:342-380`） | 队列 + 后台 task | 同上；合并文件删除放进 `run()` 的 `finally`（不放进生成器 `finally`，否则客户端提前断开会与 `DONE` 竞争） |
| `_make_result`（`strata.py:382+`） | 汇总 timings/usage | 增填 `vision` 元数据；`done_reused = done.get("reused", 0)`；`prompt_tokens` 必须用 `DONE` 的实测值（展开后比模板 ids 大得多） |
| `_apply_steer`（`strata.py:307-322`） | GEN 前发 `STEER` 并等 ack | **不动**；带图请求沿用"GEN 前完成 bind"，因此不会触发 F2 的"ack 晚于 DONE" 竞态。若后续要做"生成中改 bind"，必须走 U8 |

发车前硬校验（本地断言，失败即不发 `GENI`）：

1. `Σ n_rows == 展开后 pad 数`；
2. `len(img_keys) == len(record 数)`；
3. `img_keys` 全为 16 位小写 hex；
4. `sve_path` 无空格且在引擎可见路径下；
5. 提示**不以图结尾**（`q36_engine.cu:5082`）；
6. `len(ids) + max_new ≤ context_length`。

---

## 7. `cx_serve/engine/line_protocol.py` 的 `encode_geni`

```python
def encode_geni(payload: Mapping[str, Any]) -> str:
    """payload → `GENI <max_new> [k=v ...] img_keys=hex16,... <sve_path> id,id,...`"""
```

| 规则 | 说明 |
|---|---|
| 与 `encode_gen` 的差异 | 多两个顶层成分：`img_keys=<hex16>[,…]` 与 `sve_path`（单 token，空格为界）；其余采样词表**复用** `_sampling_words` |
| `img_keys` 位置 | 顶层，**禁止**进 `sampling`（`GEN_SAMPLING_KEYS` 白名单，`line_protocol.py:300-304`） |
| 空值 | 无 `emb` → 直接抛 `ValueError`（不许静默退回 `GEN`，否则图被丢掉却返回 200） |
| 校验 | `img_keys` 每项 `^[0-9a-f]{16}$`；`sve_path` 非空且 `\s` 不出现；`ids` 非空 |
| `request()` 扩展 | `async def request(self, req_id, payload, on_token=None, timeout_s=None)` 内部按 `payload.get("emb")` 分派 `encode_geni` / `encode_gen`；**签名不变**（不新增参数，避免破坏调用方） |
| 入站解析 | 不改：`GENI` 的失败走既有 `ERR`，成功走既有 `T/PP/DONE`；`DONE.reused` 已由 `parse` 取到（`line_protocol.py:174-178` 的 `f[7]`） |
| `BGENI` | 首版不实现；保留 `encode_bgeni` 的扩展位，不加代码 |

---

## 8. `configs/` 的 `--vision` 与 `vision:` 段

`configs/models/qwen36_wsl.yaml`（`args` 当前无 `--vision`）：

```yaml
args:
  ...                     # 现有内容不变
  - --serve
  - --vision              # 新增：否则任何 GENI 被拒（q36_engine.cu:5476-5480）
vision:
  encoder_exe: /mnt/c/CX-S/build/motivation_v2/vision-cpu/bin/strata-vision
  mmproj: /mnt/c/CX-S/data/models/motivation_v2/mmproj-F16.gguf
  workdir: /mnt/c/CX-S/data/vision_cache        # 不得含空格
  threads: 16
  max_tokens: 300                               # CPU 档；GPU 档 1024（U1）
  use_gpu: false                                # 预留；CPU ELF 必须显式 false
  cache_ttl_s: 3600
  cache_lru_max: 64
  warmup_on_start: true
  images_per_request_max: 4                     # 草案值（U5）
  total_image_tokens_max: 1024                  # 草案值（U5）
```

- `--vision` 只是开关，不加载编码器、不读 mmproj（`q36_engine.cu:5793`），因此**不会**增加引擎启动显存。
- `--fixed-experts` 可与 `--vision` 并存（F5），但**默认不加入**推理档：它只对确定性 probe 有意义（AGENTS.md §三-5）。
- 需要同步读取：`cx_serve/config.py` 须能解析新 `vision:` 段；缺段时按默认值自动补全（rules-0 §三 `auto_init`），**不得**让缺失 `vision:` 直接崩服务。

---

## 9. 测试计划（单测 → E2E → Mock 回归，顺序固定）

### 9.1 单测（无引擎、无 GPU、无真实编码器）

| # | 用例 | 断言 |
|---|---|---|
| T10-U1 | 旧字符串 content | `_encode_prompt` 产出的 ids 与改动前 baseline 逐元素相同（快照） |
| T10-U2 | parts 解析 | 1 图 + 1 文 → 23 ids、`ids.count(248056)==1`；2 图 → 28 ids、pad 数 2；顺序与 parts 一致 |
| T10-U3 | pad 展开 | `[n_rows] = [240]` → 展开后 pad 数 240、总长 `23-1+240`；`n_rows=[240,350]` → 两段各按位展开，顺序正确 |
| T10-U4 | 散落 pad | 用户文本含 `<\|image_pad\|>`（无前置 `<\|vision_start\|>`）→ 仍为 1 个字面 token，不被展开 |
| T10-U5 | 数量不符 | `Σ n_rows` 与模板 pad 数矛盾（模拟）→ 抛错且**不产生** `GENI` 行 |
| T10-U6 | `encode_geni` | 行首 `GENI `、含 `img_keys=`,16hex、`sve_path` 单 token、`sampling` 内**无** `img_keys`；非法 hex / 含空格路径 → `ValueError` |
| T10-U7 | 身份派生 | `handle == sha[:32]`、`key == handle[:16]`、64/32/16 hex 正则；同输入两次 `content_identity` 相同 |
| T10-U8 | 归一化确定性 | 同 `(bytes, mime)` 两次不同进程（subprocess）→ sha256 相同；JPEG 带 `Orientation=6` → 输出 PNG 且尺寸摆正 |
| T10-U9 | base64 预判 | 长度 44,739,245 的 payload → `image_too_large` 且**未进入解码**（用 monkeypatch 断言 `b64decode` 未被调用） |
| T10-U10 | `t1` 代理 | 给定 `GENI` 写出与首个 `PP` 的伪时序 → `t1 == t_PP`、`t1_source="pp_proxy"`、`t0 ≤ t1 ≤ t2` |
| T10-U11 | 计数口径 | 20 次同一图调用（fake encoder）→ `vision_encode_calls==1`、`cache_hits==19`、`encode_ms` 每次同值 |
| T10-U12 | `encode_ms` 不混启动 | fake `OK` 行给 `ms=1786`、`startup=15000` → `encode_ms==1786.0`、`encoder_startup_ms==15000`、且 `t0～t6` 不含两者 |

### 9.2 E2E（真实引擎 + 真实 `strata-vision`，需显式开关）

| # | 用例 | 断言 | 证据 |
|---|---|---|---|
| T10-E1 | 1 图（640×384）| `GENI` 被接受；`DONE` 正常；`prompt_tokens == len(ids)-1+n_rows`；审计有 `PP` | `DONE` 原文 + 审计行 |
| T10-E2 | 坏图 | 非图片字节 → 400 `image_invalid`，**无** `ENC`、**无** `GENI`；`vision_encode_calls==0` | 响应 + 计数器 |
| T10-E3 | 超大图 | 构造 32 MiB+ payload → 400 `image_too_large`，未 spawn 编码器 | 响应 + `vision_wakeups==0` |
| T10-E4 | 多图（2 张） | 合并 SVE 两条 record；`img_keys` 两个；`Σ n_rows` 与 pad 数一致；输出 token 合法 | SVE 头（`struct.unpack("<5i")`）+ `DONE` |
| T10-E5 | 旧字符串回归 | 同一 prompt 无图 → 输出 token 序列与改动前完全一致 | 前后 `DONE`/token 对比 |
| T10-E6 | 带图 + STEER | `STEER` 在 `GENI` 前发出 → 审计 `units=2`、`injected_layers>0`、`inject_failures=0`（对齐 F2） | 审计行 |
| T10-E7 | 一次编码计数（20 轮） | 同一图连续 20 轮 → `vision_encode_calls==1`、`cache_hits==19`、`wakeups<=1`；`DONE.reused` 按形态记录（**不得**要求 `reused>0`，见 F4） | 计数器 + 逐轮 `DONE` |
| T10-E8 | 预热 | 服务 `start()` 后立刻查 `is_warm()` → 就绪；首个带图请求 `encoder_state=="warm"`、`encoder_startup_ms is None` | 日志 + `GenResult.vision` |

### 9.3 Mock 回归（无引擎）

- `contracts/mock/scenarios/vision.*.json` 三个场景（`vision.calibrated` / `vision.missing` / `vision.shadow`）与 `contracts/mock/provider.py` 的既有路径必须仍通过；新增 parts 形态只走 `provider.py` 的假后端，不触真实进程。
- 本层的 `runtime_fixtures/validate_runtime_fixtures.py` 在 T10 期间必须保持 `failures=0`（改动 `visual_handle`/`engine_timing` 语义时同步更新）。

### 9.4 三个"不得声称通过"的口径

1. T10 通过 ≠ GPU 性能通过（U1 未构建）。
2. T10 通过 ≠ `t1` 精确（只有 `PP` 代理，U8）。
3. T10 通过 ≠ 长生成等价（F5 只覆盖 8 token）。

---

## 10. T10 实施顺序（每步可独立回退）

> 原则：**先纯函数后进程、先无图后有图、先单图后多图、先手工探针后服务化**。每步结束必须有可回退的检查点。

| 步 | 内容 | 产物 / 检查点 | 回退点 |
|---|---|---|---|
| S1 | `line_protocol.encode_geni` + 单测（T10-U6） | 行字符串快照 | 删除新函数即可，`request()` 未接线 |
| S2 | `vision.py` 纯函数：`normalize_image` / `content_identity` / `expand_image_pads` / `merge_sve` + 单测（U2/U3/U4/U7/U8） | 单测全绿 | 新文件可整体丢弃 |
| S3 | `ImageEncoder`：spawn/READY/ENC/OK/ERR、常驻 + 预热、计数器 + 单测（U11/U12，fake 子进程） | `vision_encode_calls` 口径成立 | 退回 S2（纯函数仍可用） |
| S4 | `types.py` 扩展 + `app.py` 校验（U1/U9） | 旧字符串回归单测绿 | 数据类字段有默认值，可回退为不填 |
| S5 | `backends/strata.py` 带图分支（无引擎，用 fake protocol） | `GENI` 行 + 合并文件生命周期单测绿 | 走 `images=[]` 即等价旧路径 |
| S6 | `configs` 加 `--vision` + `vision:` 段；`cx_serve/config.py` 自动补全 | 服务能起、无图请求全绿（**先不接真图**） | 移除 `vision:` 段即回旧档 |
| S7 | E1 单图真机（手工脚本先行，再落 pytest） | `DONE` + 审计行落盘 | 回退 S6（服务仍可无图运行） |
| S8 | E2/E3 坏图与超大图 | 400 + 零编码计数 | 同上 |
| S9 | E4 多图（合并 + 2 keys） | SVE 头断言 | 关闭多图入口（`images_per_request_max=1`） |
| S10 | E7 20 轮一次编码 + E8 预热 | 计数器证据 | 同上 |
| S11 | E6 带图 + STEER | 审计 `injected_layers>0` | 关闭"同请求注入"，退回串行两请求 |
| S12 | 交付前：`pytest -q`、`validate_runtime_fixtures.py`、`check_public_contracts.py`、GN-004 | 报告落 `.trae/documents/` | — |

依赖关系：S1 ∥ S2 → S3 → S4 → S5 → S6 → {S7 → S8 → S9 → S10 → S11} → S12。
`[P]` 并行候选：S1 与 S2 可并行（不同文件、无共享状态）；其余严格串行（S5 依赖 S4 的类型，S7+ 依赖 S6 的配置）。

---

## 11. 未闭合与风险（不得在 T10 中静默闭合）

| ID | 项 | 现状 | 影响 T10 的方式 |
|---|---|---|---|
| U1 | GPU 编码器构建 | 未构建、未测 | `max_tokens=1024` 档与显存未验证；`use_gpu` 只能 false |
| U3 | 归一化与 vendor 逐字节对齐 | 未对拍 | `content_sha256` 只本仓自洽，不能与 vendor 缓存互认 |
| U5 | 图数 4 / 总 image token 1024 | 草案值 | 只能作为软限制，不得写进用户文档当容量承诺 |
| U8 | `t1` 埋点 / 请求级 bind ack | 无引擎标记 | `t1` 是代理；`t4<t5` 不可保证 |
| U9 | 120 s 级长生成等价 | 未测 | 不得据 F5 声称长生成也无分叉 |
| U10 | 编码/生成并发卡死 | 未复现未证伪 | 只能靠串行锁规避，不等于已证明安全 |
| R-多图顺序 | 多图 `GENI` 未跑 | 未测 | S9 之前不得对外宣称多图可用 |
| R-1024 行进引擎 | 只测了编码器侧耗时 | 未测 | `--max-context 2048` 下 1046+8 token 的可行性未知 |

---

## 12. 三段交接

### (1) 工程过程

1. 读 `contracts/runtime/vision_protocol.md`（draft-v2）与两份 schema，确认本设计只能引用其既有约束，不新增契约字段。
2. 读 `T2b 真机事实.md` + `t2b_runtime_facts.json`，把 F1～F5 与 D1～D3 转成 §2 的 10 条设计约束。
3. 读 `cx_serve` 现有代码定位改造点：`types.py:11-13/41-50/75-83/95-107`、`app.py:260-296/1442-1457`、`backends/strata.py:69-78/255-274/324-380/382+`、`engine/line_protocol.py:300-304/354-374/620-651`、`configs/models/qwen36_wsl.yaml:19-42`。
4. 按"纯函数 → 进程 → 类型 → 后端 → 配置 → E2E"排出 §10 的 12 步顺序，并给出每步回退点。
5. 按 s0402 三重闸门口径拆出 §9 的单测 / E2E / Mock 回归三层，并显式写出"不得声称通过"的三条口径。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| 本设计文档 | `已闭合` | 12 节齐备，每个接口都指向现有文件位置或真机事实 |
| T10 实现 | `未开始` | 本文不含任何生产代码；`cx_serve/vision.py` 仍不存在 |
| 依赖的契约 | `未冻结` | `runtime/` 为 draft-v2，未进 `public/` |
| 需人类裁决 | `未闭合` | ①引擎内置 ViT tap 的路径（架构分叉）；②是否构建 GPU 编码器；③U5 容量值冻结 |
| GN-004 审查 | `未发起` | 当前为 subagent 上下文，**无法拉起 GN-004**；请主线程对本文件执行 GN-004 独立审查或人工替代审查并落盘降级记录 |

### (3) 最终结果

- 产出物：本文件（`c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t10_vision.md`）。
- 验证结论：不涉及可执行产物；事实依据全部可回链到 `T2b 真机事实.md` / facts JSON / 参考分析的行号，接口设计全部落在既有文件的具体位置。
- 未改动：`public/`、`vendor/`、`cx_serve/`、`cx_calib/`、`cx_steer/`、`configs/`、`tools/`、`public/schema`、任何二进制与模型文件。
