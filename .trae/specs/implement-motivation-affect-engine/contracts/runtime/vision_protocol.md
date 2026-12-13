# 视觉/判定时序运行时协议（draft-v2 · T2b 草案，未冻结）

> 🚨 本文件是 `.trae/specs/implement-motivation-affect-engine/contracts/runtime/` 下的**工作草案**，不是 `public/`，不具有正式契约效力。
> 写入 `public/` 前必须完成 GN-004 契约审查、HUMAN-CONTRACT-FREEZE `[V]`、s0601 影响面与 s0401 写前登记。
> 事实基础：`c:\CX-S\.trae\documents\20261212_模块0_动机v2_视觉接入参考分析.md`（下称「参考分析」，所有 `文件:行号` 均指该文档已核实的位置）、T1 探针结论，以及 **T2b 真机实测**：`c:\CX-S\.trae\documents\20261212_模块0_动机v2_T2b真机事实.md`（下称「T2b 事实」）与其机器可读产物 `c:\CX-S\data\reports\motivation_v2\t2b_runtime_facts.json`（下称「facts JSON」）。
> 版本：**draft-v2**。相对 draft-v1 的实质变更一律来自真机实测（F1～F5）与三处偏差勘误（D1～D3），逐条列在 §10，正文对应位置已就地改写；未实测项一律保留"未测"标记，不填默认值。
> 约定：本文所有时间均为**同一单调时钟毫秒整数**（起点任意）；所有 JSON 数值必须有限（禁止 NaN/Infinity）；时间戳字段一律 RFC3339 UTC。

---

## 1. OpenAI content parts 结构

### 1.1 入站形态

`messages[i].content` 允许两种形态（旧字符串形态必须保持逐字节等价，属回归项）：

```json
{"role": "user", "content": "只有文本"}
```

```json
{"role": "user", "content": [
  {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo..."}},
  {"type": "text", "text": "这是什么？"}
]}
```

| 约束 | 规则 | 依据 |
|---|---|---|
| parts 数组元素 `type` | 仅允许 `text` / `image_url`；其它（`input_image`、`audio`、`file` …）→ 400 `images_unsupported` | 本草案；参考分析 §4.1-7 |
| `text` part | `text` 必须为字符串，可为空串；空 text 不产生 token | 本草案 |
| `content` 整体 | 空数组、或全为空 text 且无图 → 400 `image_invalid` | 本草案 |
| `image_url.detail` | 允许出现但**忽略**（不参与预处理与编码），不得据此改变 token 数 | 本草案（保留 OpenAI 兼容，不引入第二套缩放策略） |
| 图与文本顺序 | 数组顺序即提示顺序；图的顺序决定 SVE record 顺序与 `img_keys` 顺序 | `q36_engine.cu:5057-5081` |
| 模板字面量 | 文本里出现的 `<\|vision_start\|>` / `<\|image_pad\|>` / `<\|vision_end\|>` 必须替换为私用区字符，不得让文本"吃掉"图位 | `frontend.py:377-378`（#554） |

### 1.2 `image_url.url` 只接受 data URL

`data:<mime>;base64,<payload>`，`<mime>` 必填、`<payload>` 为标准 base64（不允许多余换行）。

**本草案相对 vendor 收窄**：vendor 服务端还接受 `http(s)` 与本地路径（`server.py:3648-3668`），本草案**只接受 `data:`**。理由：`http(s)` 引入 SSRF 面，本地路径引入任意文件读取面，且二者都会让"内容身份"依赖外部可变资源。放开任一形态必须走 s0601 并由人类显式授权。

### 1.3 上限（服务侧必须在解码前按长度预判，不得"先 200 后 ERR"）

| 项 | 上限 | 依据 / 状态 |
|---|---|---|
| 单图原始字节 | 32 MiB（33,554,432 B） | vendor `IMAGE_URL_MAX = 32 << 20`（`server.py:3305`） |
| 单图 base64 长度 | 44,739,244 字符 | 由上一行推导（`ceil(33554432/3)*4`），用于解码前拒绝 |
| MIME 白名单（直通） | `image/png`、`image/jpeg`、`image/bmp`、`image/gif` | `server.py:3699-3729` |
| MIME 白名单（转 PNG） | `image/webp`、`image/tiff`、`image/avif` | 同上 |
| 每请求图数 | **4**（草案值，待冻结） | 本草案；由 token 预算反推：4×240 ≈ 960 ≤ 1024 |
| 单图 image token | `max_tokens`（CPU 默认 300 / GPU 默认 1024） | `server.py:3381`；编码器在 `max_tokens + max_tokens/8` 才 `ERR`（`own_reader.cpp:136-141`），服务侧必须按 `max_tokens` 提前 400 |
| 请求总 image token | **1024**（草案值，待冻结），且必须满足 `len(ids) + Σ n_rows + max_new ≤ max_context`（当前档 2048） | 本草案 + `configs/models/qwen36_wsl.yaml:32-33`；超限 400，**禁止截断** |

### 1.4 模板渲染与 pad 展开（真机实测，替代 draft-v1 的推断）

本仓 tokenizer（`data/models/tokenizer_qwen36`）+ `apply_chat_template(..., add_generation_prompt=True)` 吃 OpenAI parts 的实测返回（T2b 事实 §3.3，facts JSON `F3_apply_chat_template_parts`）：

| 输入形态 | ids 长度 | `248053` vision_start | `248056` image_pad | `248054` vision_end |
|---|---|---|---|---|
| `content: "只有文本"`（旧字符串） | 20 | 0 | 0 | 0 |
| 1×`image_url` + 1×`text` | 23 | 1 | **1** | 1 |
| 2×`image_url` + 2×`text` | 28 | 2 | **2** | 2 |

单图渲染文本：`<|im_start|>user\n<|vision_start|><|image_pad|><|vision_end|>这张图里有什么形状？<|im_end|>\n<|im_start|>assistant\n<think>\n`。

由此三条**强制**规则：

1. **模板只给每张图 1 个 pad**：`image_pad 数 == 图数`，与 `n_rows`（实测 240/260/350/1024）**从不相等**。服务侧必须在发 `GENI` 前把"紧跟 `<|vision_start|>` 的那 1 个 pad"展开为 `n_rows` 个（口径与 vendor `server.py:6139-6157` 一致），否则引擎报 `image k has n rows but fewer <|image_pad|> tokens`（`q36_engine.cu:5057-5080`）。
2. **多图按 parts 顺序一一对应**：展开顺序 = parts 顺序 = SVE record 顺序 = `img_keys` 顺序；三者任一错位都会得到"数量对但内容错"的静默错误。
3. **散落的 pad 保持字面量**：只有紧跟 `<|vision_start|>` 的 pad 才是图位；用户文本里的 `<|image_pad|>` 必须以 `parse_special=False` 编码为普通文本（`server.py:6142,6151-6152`），不得计入展开数。

> ⚠️ **D2（draft-v1 未察觉的偏差）**：`data/reports/motivation_v2/image_prompt.json` 的 ids 尾部为 `[…248068, 271, 248069, 271]`（`<think>\n\n</think>\n\n`），而当前模板渲染尾部为 `[…248068, 198]`（只有 `<think>\n`）。**该文件的 ids 属旧渲染，不得作为"本仓当前模板"的证据**；本层所有样例以本节实测 ids 为准。

---

## 2. 预处理与归一化字节定义

```
normalize(raw_bytes, mime) -> (normalized_bytes, normalized_mime)
```

| 输入 MIME | 处理 | 输出 MIME |
|---|---|---|
| `image/png` / `image/bmp` / `image/gif` | 字节**原样直通** | 不变 |
| `image/jpeg` 且 EXIF Orientation == 1（或缺失） | 字节原样直通 | `image/jpeg` |
| `image/jpeg` 且 EXIF Orientation != 1 | 按 Orientation 摆正后重编码为 PNG | `image/png` |
| `image/webp` / `image/tiff` / `image/avif` | 解码后重编码为 PNG | `image/png` |
| 其它 / 解码失败 | 拒绝 | — |

对齐 vendor 的"直通优先、必要时 Pillow 兜底"（`server.py:3699-3729`）。

### 2.1 归一化必须确定性

1. 转码输出统一 `PNG / RGB8 / 无 ICC、无 EXIF、无时间戳、无软件版本`（必须 strip metadata）。
2. 同一 `(raw_bytes, mime)` 在任意进程、任意次数必须得到**逐字节相同**的输出；单测必须在两个独立进程中各跑一次并比对 sha256。
3. 归一化**只做一次**，在编码前完成；缓存键基于归一化字节，不基于原始上传字节。
4. 归一化失败 → 400 `image_invalid`，不产生 `vision_handle`，不落 SVE。

> 未验证项：本草案的"JPEG 摆正后转 PNG"相对 vendor 的"摆正后仍存 JPEG"可能改变 ViT 输入字节，从而改变 SVE 数值。是否与 vendor 逐字节对齐**未实测**，冻结前需一次对拍。

### 2.2 原始字节不进契约

`content_sha256` 只覆盖**归一化后**字节。原始上传字节的 sha256 仅可写入审计行（不进 `visual_handle`，不参与身份判定）。

---

## 3. 身份派生规则与长度

```text
content_sha256 = sha256(normalized_bytes).hexdigest()   # 64 位小写 hex，唯一身份
vision_handle  = content_sha256[0:32]                   # 32 位小写 hex，SVE 文件名 stem / 服务侧缓存键
engine_img_key = vision_handle[0:16]                    # 16 位小写 hex = 64 bit，GENI 顶层 img_keys
```

| 字段 | 长度 | 承载位置 | 正则 |
|---|---|---|---|
| `content_sha256` | 64 hex | 审计、manifest、事件 `evidence_refs[].sha256` | `^[0-9a-f]{64}$` |
| `vision_handle` | 32 hex | SVE 文件名 stem、服务侧缓存键、`GenResult.vision` | `^[0-9a-f]{32}$` |
| `engine_img_key` | 16 hex | `GENI`/`BGENI` 的 `img_keys=` | `^[0-9a-f]{16}$` |

**为什么必须这样切**（不可改）：

- 引擎用 `strtoull(..., 16)` 把每个 key 读成 `uint64_t`（`q36_engine.cu:5454`），vendor 取的是 `Path(p).stem[:16]`（`server.py:6212`）。两边切法必须一致，同一张图才会在引擎会话缓存里被认成同一张（`q36_engine.cu:5062-5067`），跨轮才能只 prefill 增量。
- **严禁**用 embedding 浮点求 hash 做身份：那是引擎在 `img_keys` 缺失时的退化路径（`q36_engine.cu:5066`），重编码后浮点可能变化 → 缓存永久失效。
- 16 hex = 64 bit：不同 `content_sha256` 撞同一 `engine_img_key` 的概率可忽略，但**必须可检测**——服务侧缓存表以 `engine_img_key` 为索引时必须同时存 `content_sha256`，发现同键异 sha 即视为致命错误并拒绝启动该 key 的复用。

派生关系的机器校验见 `runtime_fixtures/validate_runtime_fixtures.py::check_visual_handle`（draft-07 无法表达前缀等式）。

---

## 4. SVE 文件格式与生命周期

### 4.1 字节布局

```text
偏移 0   : int32[5] 小端  { 0x31455653, n_rows, nx, ny, n_embd }
偏移 20  : float32[n_rows][n_embd] 小端
文件长度 : 20 + 4 * n_rows * n_embd
```

- magic `0x31455653`（"SVE1"）。
- 行 `i` 对应几何网格 `(x = i % nx, y = i / nx)`；引擎据此算 interleaved M-RoPE `(t,h,w) = (p, p+y, p+x)`（`q36_engine.cu:5074-5075`）。
- 引擎校验 `hdr[2]*hdr[3] == hdr[1]` 且 `hdr[4] == n_embd`，失败报 `bad embeddings file (expected strata-vision records of width N)`（`q36_engine.cu:5035-5038`）。
- **实测基准（draft-v2 修正，T2b 事实 §3.1）**：

| 输入 | n_rows / 网格 | SVE 字节 | 说明 |
|---|---|---|---|
| `shapes.png` 缩放到 640×384 | 240 / 20×12 | 1,966,100 B | draft-v1 的 240 行基准只对**该缩放输入**成立 |
| `shapes.png` 原图（640×400） | **260 / 20×13** | 2,129,940 B | 当前 CPU 编码器（`own/image_resize.cpp:146-147` 的 `std::round(400/32)=13`）的实际输出 |
| `big1024.png`（1024×1024） | 1024 / 32×32 | 8,388,628 B | 受 `--max-tokens 1024` 一档约束 |

  同一输入重复编码三次，SVE **逐字节相同**（sha256 一致）；不同构建之间 `n_rows` 可能变化。
- **D1（禁止硬编码 n_rows）**：`n_rows` 依赖**编码器构建**，不是图片的固有常量。draft-v1 与 `visual_handle.ok.json` 的 240 必须理解为"640×384 那一档"，任何断言/样例只允许使用**编码器 `OK` 行返回的实测值**（或在测试中输入固定的 640×384 副本），不得写死 240/260。
- **多图 = 多条 record 顺序拼接**，每条自带自己的 5-int32 头（`server_parts/base.py:65-71`）。合并文件按提示中 pad 出现顺序拼接。

### 4.2 生命周期（违者直接导致 `cannot open` / `short embeddings file`）

| 阶段 | 规则 |
|---|---|
| 生成 | 编码器以 `ENC <img 相对名> <out 相对名>` 写入其工作目录（`own_reader.cpp:24-33`，在最后一个空格处切分） |
| 落盘命名 | 单图 SVE = `<vision_handle>.sve`，与 `visual_handle.sve_path_ref` 一致 |
| 使用 | **引擎在请求内同步读取**（发 GENI 时 `build_images`，`q36_engine.cu:5491`） |
| 保留 | **`DONE`（或 `ERR`）之前不得删除**任何本请求引用的 SVE；`in_flight` 集合内的文件禁止被 LRU/TTL 淘汰 |
| 回收（单图） | TTL = 1 小时（对齐 `motivation_v2_config` 的 `temporary_file_ttl_h = 1`）或 LRU 上限 64 条（vendor 口径 `server.py:3731-3735`），二者先到先删 |
| 回收（合并文件） | 每请求一份，请求结束 `finally` 删除（`server.py:6204-6213`） |
| 过期判定 | 仅在**发 GENI 之前**按 `expires_at` 判定；一旦 GENI 已写出，不得中途判过期，也不得删除 |
| 过期后复用 | 禁止。命中过期 handle → 409 `vision_handle_expired`，必须重新编码 |

### 4.3 路径约束

- 路径**不得含空格**（引擎按空格切分 SVE 路径与 ids，vendor issue #480 / `server.py:3325-3343`）；`schema` 已用 `pattern: ^\S+$` 强制。
- 必须是引擎进程可见的路径。引擎经 WSL 启动（`configs/models/qwen36_wsl.yaml:18-25`），因此 `sve_path_ref` 必须是 WSL 路径（`/mnt/c/...`），不得写 Windows 反斜杠路径。
- 编码器与引擎必须能访问同一目录；跨 OS 边界时以 WSL 路径为唯一真值。

---

## 5. GENI / BGENI 行格式与 `--vision` 启动要求

### 5.1 行格式

```text
GENI  <max_new> [k=v ...] [img_keys=hex16,hex16,...] <sve_path> <id,id,id,...>
BGENI <slot> <max_new> [k=v ...] [img_keys=hex16,...] <sve_path> <id,id,...>
```

| 规则 | 说明 | 依据 |
|---|---|---|
| `img_keys` 是**顶层** key | 绝不能放进 `sampling{}`（`GEN_SAMPLING_KEYS` 白名单不含 `img_keys`，`line_protocol.py:300-304`） | `q36_engine.cu:5449-5460` |
| `img_keys` 与 record 一一对应 | 数量不符时引擎退化为对 embedding 浮点求 hash（`q36_engine.cu:5062-5067`）→ 禁止依赖该退化 | 同上 |
| `sve_path` 单 token | 只能一个路径，空格为界（故路径不得含空格） | `q36_engine.cu:5462-5469` |
| 提示不得以图结尾 | 违者 `the prompt cannot end in an image` | `q36_engine.cu:5082` |
| pad 展开一致 | 提示中 `Σ n_rows` 必须等于展开后的 `<\|image_pad\|>` 数，否则 `image k has n rows but fewer <\|image_pad\|> tokens`。**模板只给 1 个 pad（§1.4 实测），展开由服务侧完成** | `q36_engine.cu:5057-5080` + facts JSON `F3` |
| 首版不必实现 BGENI | 当前 `n_streams=1`、单请求串行，`GENI` 足够 | 参考分析 §4.2 |

### 5.2 启动要求

1. 引擎必须带 `--vision` 启动（`configs/models/qwen36_wsl.yaml` 的 `args` 必须含该项），否则任何 `GENI` 直接 `ERR this engine was started without --vision`（`q36_engine.cu:5476-5480`）。`--vision` 只是开关，不加载编码器、不读 mmproj（`q36_engine.cu:5793`）。
2. mmproj **只**传给独立进程 `strata-vision`（`server.py:3403-3415`），引擎不需要 mmproj；`--model` 参数被读入即丢弃（`strata_vision.cpp:68`）。
3. **编码与生成必须串行**：编码器与引擎同时跑 GPU 会把在途请求永久卡在 reading the prompt（已复现，`server.py:6125-6128`）。本仓必须显式持同一把锁（`n_streams=1` 不构成豁免）。
4. 保持 `--mtp 0`：`--mtp 2` 时 steer 在 verify 窗口不注入（`q36_engine.cu:3382-3386`）。
5. **`GENI` + `STEER` 同请求：已实测可行且注入真实生效（draft-v2 闭合 U2）**。证据（T2b 事实 §3.2 / facts JSON `F2`）：GEN 之前发 `STEER 9001`（2 units：layer 31 / dir_slot 3 与 7）→ `STEER_OK {"units":2,"loaded_dirs":2}`；随后 `GENI 8 img_keys=<16hex> <sve(260 行)> <282 ids>` → `PP 282 282 1626 173.5`，审计行 `INFO steer_audit {"units":2,"injected_layers":7,"tokens":7,"samples":14,"identity_ok":true,"inject_failures":0}`，`DONE 8 282 1625.7 284.7 length`。
   - **但"请求级 bind ack"仍不存在**：在生成中（首个 `T` 之后）补发 `STEER 9002`，其 `STEER_OK` 与在途请求的 `DONE` **同一毫秒**写出，且 stdout 顺序为 `DONE` 在前、`STEER_OK` 在后。只有"GEN 之前"发 STEER 才可能拿到先于生成的 ack。
   - 因此 `t4 < t5` **不可由现有引擎原语保证**：`t4` 只能取"服务侧写出 `STEER` 行"的时刻，ack 到达时刻只进审计；要求"注入被确认后才允许首 token 可见"属引擎侧新增原语（T9 设计中的 `GBIND` + `BIND_OK`，见 `../design/t9_bind_ack.md`），登记为待补能力（§6.1、README U8），不得用现有 `STEER_OK` 冒充。
6. **`--vision` × `--fixed-experts` 可同时启动，且单请求等价（draft-v2 实测）**：两档都正常 `READY 2048 stop`；同一 `GENI`（260 行图、2 units、贪心 8 token）的 prompt 长度 282、输出 token 序列、`injected_layers=7` 完全一致，`--fixed-experts` 只多一行 stderr。**未覆盖**：长生成（>8 token）下两种专家路由的输出分叉（README U9）。

### 5.3 编码器交互（`ENC` 协议，只读复用，不复制实现）

```text
启动:  strata-vision --mmproj <mmproj.gguf> [--gpu] [--threads N] [--max-tokens N] [--min-tokens N]
就绪:  READY <n_embd> own            # 第三个词是 reader 名
请求:  ENC <image-rel> <out-rel>     # 相对 cwd；在最后一个空格处切分
应答:  OK <n_tokens> <nx> <ny> <ms>
错误:  ERR <message>
退出:  QUIT
```

`OK` 的四个数直接填 `visual_handle` 的 `n_rows / nx / ny` 与 `encode_ms`；**`encode_ms` 只含编码本身，不含进程启动**（见 §5.4）。

### 5.4 编码器启动耗时与预热/常驻策略（draft-v2 新增，实测）

`OK` 里的 `ms` **只含编码本身**；进程启动（加载 0.9 GB mmproj 直到 `READY`）是**另一笔开销**，实测比编码本身还大（T2b 事实 §3.1 / facts JSON `F1`，16 线程 CPU 档，各 3 次）：

| 档 | `encode_ms`（`OK` 第 5 字段） | `startup_ms`（spawn→READY） | 冷启动总等待（spawn→OK） |
|---|---|---|---|
| 240 行（640×384） | 1746 / 1848 / 1786 → **1.75–1.85 s** | 16248 / 14651 / 14575 → **14.6–16.2 s** | **16.4–18.0 s** |
| 260 行（shapes 原图） | 1861 / 1883 / 1891 → **1.86–1.89 s** | 15034 / 14718 / 14849 → 14.7–15.0 s | 16.6–16.9 s |
| 1024 行 | 13352 / 13720 / 13523 → **13.35–13.72 s** | 14922 / 14862 / 14911 → **14.86–14.92 s** | **28.2–28.6 s** |

强制策略（实现必须满足，测试须断言）：

1. **两个数分开计**：`visual_handle.encode_ms` **只允许**取 `OK` 第 5 字段；`startup_ms` 不得混入 `encode_ms`，也不得混入 `t0～t6`。混计等于虚报编码性能（差一个数量级）。
2. **常驻优先**：编码器按**服务生命周期常驻**（启动后保留，不随请求结束退出），空闲不主动 `QUIT`；只有显式 `close()`、进程崩溃或资源回收策略才允许退出。
3. **启动即预热**：服务 `start()` 时后台 spawn 并等 `READY`（**不发 `ENC`**，预热不做真实编码）；首个带图请求到达时若 `READY` 尚未到达，必须**等待同一进程就绪**，不得另起第二个进程。
4. **预热失败可降级**：预热失败（`ERR cannot load the vision encoder …`）不阻塞服务启动；首个带图请求按"按需 spawn"处理并计入 `vision_wakeups`；仍失败则按 §7 返回 `main_visual_unavailable`。
5. **冷启动必须可观测**：审计行须带 `encoder_state ∈ {warm, cold}` 与 `encoder_startup_ms`（仅在本次 spawn 时有值）。冷启动用户等待 = `startup_ms + encode_ms`（240 行约 16.4–18.0 s，1024 行约 28.2–28.6 s），必须与热态区分，**不得在 UI 上表现为"模型卡死"**。
6. **健康检查不得触发编码**：连通性检查只做 `strata-vision --version` 与 `READY` 握手（rules-0 §三：健康检查禁止耗时生成）。

---

## 6. t0～t6 事件定义

> 全部取同一单调时钟（毫秒整数）。**非递减**；未发生填 `null`。**编码耗时不在 t0～t6 内**——编码必须在 `t0`（prefill 派发）之前完成，其耗时为 `visual_handle.encode_ms`。

| 标记 | 事件 | 语义与可观测来源 | 可为 null |
|---|---|---|---|
| `t0` | prefill 派发 | 服务侧把 `GENI`（或 `GEN`）行写入引擎 stdin 的时刻 | 仅"未进入生成"（预检失败）时 |
| `t1` | 视觉 embedding 就绪 | **引擎侧**完成 `build_images`：SVE 已读入、`n_embd` 已校验、`n_rows` 行已布到 image pad 位、M-RoPE 已定。**不等于编码完成**（编码早于 t0）。**serve 模式下引擎不打该标记**（D3），当前只能取代理点，见下方"t1 取值口径" | 无图请求 |
| `t2` | prefill 完成 | prompt 全部前向结束（引擎 stderr 的 `prompt N tokens in X ms` 对应此点） | 无 |
| `t3` | 判定就绪 | JEV/判定侧给出可用结论（含 degraded 结论） | 本轮无判定 |
| `t4` | bind 提交 | 把 binding（方向 / units）提交给引擎 | 无 binding |
| `t5` | 首次 decode | 引擎产出第一个新 token | 无 |
| `t6` | 首 token 对外可见 | 服务侧已把首个增量写出到客户端 | 尚未可见 |

**t6 是流的分界线**：`t6` 一旦存在（`stream_started = true`），此后任何失败都只能是"流已开始后的中断"，**禁止整轮重试**。该规则在 `engine_timing.schema.json` 中以 `allOf` 强制（`stream_started=true ⇒ t6 为整数`；`bind_status=rejected_after_first_token ⇒ stream_started=true`），并由 fixtures 的负向对照证明。

派生口径（实现时必须一致，供后续指标复用）：

- TTFT 口径 = `t6 - t0`（不含编码）；"用户感知等待" = `encode_ms + (t6 - t0)`；冷启动轮还需另加 `encoder_startup_ms`（§5.4）。
- 视觉额外开销 = `t2 - t0` 与同 prompt 无图基线的差（当前无基线，**未测**）。

### 6.1 `t1` 取值口径（D3：serve 模式无可观测标记）

实测（T2b 事实 §4 / facts JSON `D3`）：4 次 `GENI` 的 stdout/stderr 内**没有** `N picture(s), M rows` 之类标记——该文案只出现在非 serve 的 `--tokens/--emb` 路径（`q36_engine.cu:6120-6123`）。因此 draft-v2 规定：

1. **首版取代理点**：`t1` = 服务侧收到该请求**第一行 `PP`** 的时刻。理由：`build_images` 在 prefill 派发之前同步完成（`q36_engine.cu:5491`），`PP` 出现即说明图已读入且已布行，故 `t1 ≤ t_PP`；代理点给出的是**上界**，不得对外宣称"精确 build_images 完成时刻"。
2. **审计必须标注来源**：审计行写 `t1_source="pp_proxy"`；将来若引擎新增就绪标记，改为 `t1_source="engine_marker"`，并按 rules-3 §六做 MINOR 变更。
3. **不得伪造**：`t1` 之外另设"编码完成"时刻属 `visual_handle` 粒度（`created_at` / `encode_ms`），不得塞进 `t0～t6`。
4. **引擎侧埋点登记为待补能力**（README U8）：需要改 `vendor/`，属 s0601 + 人类显式授权范围，**不在 T10 首版范围**。

---

## 7. 主视觉失败 vs 判定视觉失败

两者是**不同类别**，不得互相替代，也不得用同一错误码表达。

| 维度 | 主视觉失败（main visual） | 判定视觉失败（appraisal visual） |
|---|---|---|
| 含义 | 本轮**生成**所依赖的图不可用（归一化、编码、SVE、引擎接收任一环节失败） | 本轮**判定/评估**所依赖的视觉证据不可用（tap、判定器、证据过期） |
| 影响 | 该轮**不得生成**；禁止静默降级为纯文本 | 主聊天**继续**，本轮不做视觉判定注入（null 降级） |
| 发生时点 | t0 之前（编码/校验）或 t1（引擎拒收） | t0～t3 之间（判定侧） |
| 错误码 | `main_visual_unavailable`（生成前 4xx/5xx，`retry=after_repair`）、`vision_handle_expired`（409，`retry=after_repair`） | `visual_tap_unsupported`（409/能力字段，`retry=no`）、`jev_unavailable`（503，`retry=same_request_limited`） |
| 调用方动作 | 必须由用户显式确认"无图前提"后重新预检；不得原样重发 | 记录原因，本轮无判定；不得把自由文本当概率 |
| 已有契约 | `core/errors.md` 第 1 节 | 同上 |

包含关系：主视觉失败**必然**导致判定视觉失败（没有图就没有视觉判定），反之不成立。

### 7.1 详细触发 → 码映射

| 触发点 | 主/判定 | 码 | 承载 |
|---|---|---|---|
| parts 结构非法 / base64 解不开 / 图像解码失败 | 主 | 候选 `image_invalid` | 400 生成前 |
| 原始字节 > 32 MiB / base64 > 44,739,244 | 主 | 候选 `image_too_large` | 400 生成前 |
| MIME 不在白名单 | 主 | 候选 `image_unsupported_type` | 400 生成前 |
| parts 里出现非 `text`/`image_url`，或图数 > 4 | 主 | 候选 `images_unsupported` | 400 生成前 |
| 编码器进不去 / `ERR cannot load the vision encoder` / `ERR cannot read the image` | 主 | `main_visual_unavailable`（`details.cause` 带原始 `ERR` 文本） | 4xx/5xx 生成前 |
| 单图 token 超 `max_tokens` | 主 | `main_visual_unavailable`（`details.cause=over_token_limit`） | 400 生成前 |
| handle 已过 `expires_at` | 主 | `vision_handle_expired` | 409 |
| 引擎无 `--vision` / pad 数与 record 数不符 / `n_embd` 不符 / 提示以图结尾 | 主 | `main_visual_unavailable`（`details.cause` 带引擎 `ERR` 原文） | 生成前 5xx |
| 判定侧 tap/证据不可用 | 判定 | `visual_tap_unsupported` | 409 / 能力字段 |
| 判定器超时或不可用 | 判定 | `jev_unavailable` | 503 / 降级事件 |
| bind 在首 token 之后被拒 | 判定（时序） | `decision_stream_started` | 流错误（**禁止整轮重试**） |
| bind 在首 token 之前被拒 | 判定（时序） | `decision_binding_rejected`（`retry=safe_restart_once`） | 生成前错误 |

> **候选码说明（已冻结）**：`image_invalid` / `image_too_large` / `image_unsupported_type` / `images_unsupported` 已并入 `core/errors.md`（第 1 节，共 38 码；第 5 节"主视觉链失败码组"），取 `retry=no`——换图/压缩/改 MIME/改 parts 都属**新请求**，不构成本码重试；与父码的关系为"细分码 + `parent_code=main_visual_unavailable`"，编码器/引擎侧无法细分的失败仍只输出父码（`retry=after_repair`）。旧 direct API 不输出本组（`core/errors.md` §5.1）。

---

## 8. 缓存复用四闸与计数口径

### 8.1 四道闸（缺一即产生二次编码）

| # | 闸 | 位置 | 失效症状 |
|---|---|---|---|
| 1 | 进程内缓存 | `cache[vision_handle] -> (sve_path, n_rows, encode_ms)`；命中直接返回 | 同一请求重复 `ENC` |
| 2 | 跳过唤醒 | 请求前 `all_cached(sources)` 为真 → **不 spawn、不唤醒**编码器（`server.py:3626-3634`） | 无谓拉起进程、占显存 |
| 3 | 落盘保留 | 单图 SVE 按 TTL/LRU 保留（§4.2），**不得一请求一删** | 引擎读不到 → `cannot open` |
| 4 | 引擎侧去重 | `img_keys` 让会话缓存按"内容"匹配，**仅在"对话继续"形态下**命中前缀只 prefill 增量（`q36_engine.cu:5062-5067`） | 每轮全量 prefill，`DONE.reused` 恒 0 |

**闸 4 的实测边界（draft-v2 修正，T2b 事实 §3.4 / facts JSON `F4`）**：`n_streams=1` + `--max-context 2048` 下单会话多轮图的 `DONE.reused` 序列为 **`[0, 0, 289, 0]`**：

| 轮 | 形态 | prompt | `DONE.reused` / fresh |
|---|---|---|---|
| R1 | 图 A（260 行）首问 | 282 | **0 / 282** |
| R2 | **完全相同**的 282 ids 再发一次 | 282 | **0 / 282** |
| R3 | 真实第二轮（R2 的 282 + 8 个输出 + 新用户轮 18） | 308 | **289 / 19** |
| R4 | 同会话换图 B（350 行） | 372 | **0 / 372** |

- 只有把会话已持有的整段前缀**严格往前接**才复用（R3 的 289 = 282 + 已持有 7 个输出 token；最后 1 个输出 token 未进 `ss.live`）。
- **"原样重发同一请求"不复用**；**换图必归零**（图片行变化即前缀变化）。因此不得把闸 4 写成"同一图第二轮只 prefill 增量"的无条件结论，也不得靠"重发同一请求"来制造复用。
- 该档没有任何 GDN checkpoint（引擎 stderr：`GDN checkpoints: 4 per session ... every 4096 tokens`，而会话仅 282～372 token），故不能以 checkpoint 复用替代前缀复用。

### 8.2 计数口径（`vision_encode_calls`）

| 计数器 | 定义 | 计数点 | 期望 |
|---|---|---|---|
| `vision_encode_calls` | **真正向 `strata-vision` 下发了 `ENC` 行**的次数（无论 `OK`/`ERR`） | 写 stdin 处自增 | 同一图 20 轮 → **1** |
| `vision_encode_ok` | 收到 `OK` 的次数 | 解析 `OK` 行处自增 | ≤ `vision_encode_calls` |
| `vision_encode_errors` | 收到 `ERR` 的次数 | 解析 `ERR` 行处自增 | `calls = ok + errors` |
| `vision_cache_hits` | 闸 1 命中次数 | 命中分支自增 | 20 轮同一图 → **19** |
| `vision_wakeups` | 实际启动/唤醒编码器的次数 | `_start` 之后自增 | 20 轮同一图 → **≤1** |
| `vision_image_tokens` | 本轮 `Σ n_rows` | 发 GENI 前 | 与 pad 数一致 |

强制口径（TR-10.2 证据）：

- `vision_encode_calls` **只统计下发 `ENC`**；缓存命中不得计数，也不得为了计数而"假唤醒"。
- 断言：同一图连续 20 轮 → `vision_encode_calls == 1` 且 `vision_cache_hits == 19`。
- 交叉印证：引擎侧 `DONE.reused`（`line_protocol.py:174-178` 的 `f[7]`）> 0 表示前缀被复用；该值只作旁证，**不得**替代 `vision_encode_calls`。
- **旁证不可反向推断（F4）**：`DONE.reused == 0` **不代表服务侧重复编码**（原样重发、换图、无 checkpoint 都会给 0）；反过来 `DONE.reused > 0` 也只说明前缀被复用。二者是两个独立事实，审计中必须并列记录，不得互相代填。
- `encode_ms` 只在 `vision_encode_calls` 自增的那一次有值；命中复用时沿用原值，不得写 0。

---

## 9. 与其他草案的关系

- `visual_handle.schema.json`：§3 的三元身份 + §4.1 的几何与路径约束的机器可读形态。
- `engine_timing.schema.json`：§6 的 t0～t6 + t6 分界线规则的机器可读形态（`t1` 的**语义**不变，仅观测点改为代理点，见 §6.1；schema 未改字段）。
- `runtime_fixtures/`：3 个正向样例 + 校验脚本 `validate_runtime_fixtures.py`（含 7 条负向对照）。
- `README.md`：本草案状态、验证命令与实测结果、**尚未覆盖项**（GPU 编码器需新构建、t1 引擎埋点、120 s 级长生成等价等）。
- `../design/t10_vision.md`：本协议的**实现侧设计草案**（`cx_serve/vision.py` 等接口、测试计划、T10 实施顺序），未实现。
- 上游：`core/errors.md`（错误码，只引用不改）、`core/motivation_v2_config.schema.json`（TTL 与留存量）。

---

## 10. 实测勘误与回填清单（draft-v1 → draft-v2）

| ID | draft-v1 的说法 | 实测 | 本文件处理 |
|---|---|---|---|
| **D1** | `shapes.png` → 240 行 / 20×12 / 1,966,100 B | 同一文件当前编码器给 **260 行 / 20×13 / 2,129,940 B**（`own/image_resize.cpp:146-147` 的 `std::round`）；240 行只在 640×384 缩放输入上成立 | §4.1 改写为三档实测表，并加"禁止硬编码 `n_rows`"约束 |
| **D2** | 引用 `image_prompt.json` 的 ids 作模板样例 | 该文件尾部 `[…248068,271,248069,271]` 属**旧渲染**；当前模板尾部 `[…248068,198]` | §1.4 以实测 ids 为准并显式标注该文件不可作证据 |
| **D3** | `t1` 直接从引擎标记读取 | serve 模式**无** `N picture(s), M rows` 标记（该文案只在非 serve 的 `--tokens/--emb` 路径） | §6.1 定义 `t1` = 首个 `PP` 到达的代理点 + 审计 `t1_source="pp_proxy"`；引擎埋点登记为待补（README U8） |
| F1 | CPU 编码耗时未测；`encode_ms` fixture 为合成值 | 240 行 1.75–1.85 s、260 行 1.86–1.89 s、1024 行 13.35–13.72 s；进程启动 14.6–16.3 s（另有冷启动总等待 16.4–18.0 / 28.2–28.6 s） | 新增 §5.4（分计 + 常驻/预热策略），并更新 fixture 的 `encode_ms` 为实测值 |
| F2 | 同请求 `GENI + STEER` 未实测；STEER ack 是否晚于 DONE 未知 | 可跑通且真注入（`units=2`、`injected_layers=7`、`identity_ok=true`、`inject_failures=0`）；生成中补发 STEER 的 ack 仍晚于 `DONE`，**请求级 bind ack 不存在** | §5.2-5 改写；`t4 < t5` 登记为引擎侧待补（README U8） |
| F3 | 模板是否认 `image_url` 未验证 | 认，但**每图恒 1 个 pad**（1 图 23 ids、2 图 28 ids） | 新增 §1.4（服务侧必须展开 1 → `n_rows`） |
| F4 | "同一图第二轮只 prefill 增量" | `DONE.reused = [0,0,289,0]`：原样重发不复用、严格延伸才复用、换图归零 | §8.1 增"闸 4 的实测边界"表；§8.2 增"旁证不可反向推断" |
| F5 | `--vision` × `--fixed-experts` 是否等价未测 | 可同时启动，单请求（贪心 8 token / 260 行 / 2 units）行为等价；长生成未测 | §5.2-6 新增；长生成等价保留为 README U9 |

---

## 11. 变更记录

| 版本 | 日期 | 变更内容 | 变更原因 | 影响范围 |
|---|---|---|---|---|
| draft-v1 | 2026-12-12 | 首版（content parts、归一化、身份、SVE、GENI、t0～t6、失败分类、四闸） | T1 只读调查结论 | README / 两份 schema / 3 个 fixtures |
| draft-v2 | 2026-12-12 | §1.4 新增；§4.1 基准改三档；§5.2-5/6 改写；§5.4 新增；§6 t1 加代理口径 + §6.1；§8.1 增闸 4 边界；§8.2 增旁证约束；§10 勘误表 | T2b 真机实测（F1～F5）与偏差（D1～D3） | 同上；`visual_handle.ok.json` 的 `encode_ms` 改为实测值（240 行档） |
