# T3 事件存储设计草案（draft-v1）

| 项 | 值 |
|---|---|
| 产物定位 | `.trae/specs/implement-motivation-affect-engine/contracts/design/t3_event_store.md` + 同名 `.sql` |
| 状态 | **预研草案（DESIGN DRAFT）——未实现、未接入任何运行路径、未落 `public/`** |
| 上游依赖 | T2a 核心契约（`tasks.md` 中 `T2a` 仍为 `pending`，契约文件本身亦标注 `draft-v1`） |
| 覆盖 | spec FR-1 / FR-13 / FR-14、AC-1 / AC-10 / AC-17、NFR-3 |
| 禁改边界（本分支未触碰） | `contracts/core/*` schema、`contracts/fixtures/*`、`contracts/mock/*`、`public/*`、CX-O / CX-S 源码 |

## 三段交接

**(1) 工程过程**：按「读锚点 → 抽取冻结字段 → 写 DDL → 内存库实测约束 → 写设计说明」顺序完成。已读并逐条对齐：`contracts/core/motivation_v2.schema.json`（`definitions.event`、`deletionReceipt`）、`contracts/core/motivation_v2_ext.schema.json`（`deletionTombstonePayload`、`deletionCounts`、`appraisalCreatedPayload`）、`contracts/core/motivation_v2_config.schema.json`（`out_of_order_watermark_ms=2000` / `event_buffer_max=1000` / `event_retention_days=30`）、`contracts/core/canonicalization.md`、`contracts/core/errors.md`、`contracts/mock/scenarios/event.{duplicate,seq_conflict,gap}.json`、`spec.md` FR-1/FR-13/FR-14、AC-1/AC-10/AC-17、`tasks.md` Task 3。

**(2) 交接状态**：`未闭合`。本草案只回答「存储层应该长什么样、边界在哪里」，**不回答「已实现」**；DDL 已通过 `sqlite3 :memory:` 语法与 8 项约束实测（§10），但**没有任何生产代码、没有迁移脚本、没有接入 CX-O**。T2a 冻结前不得据此写实现分支。

**(3) 最终结果**：产物 2 个文件；4 张表 / 7 个显式索引；16 条测试向量；4 项待人类裁决的主未闭合项 + 6 项本草案自查发现的次级未闭合项。验证结论见 §10，全部为 `sqlite3 :memory:` 级的语法/约束证据，非端到端证据。

---

## 1. 依据与不可越界声明

1. **T2a 未冻结，本文所有缺省值都是「契约草案默认值」而非冻结值。** `motivation_v2_config.schema.json` 里 `out_of_order_watermark_ms` / `event_buffer_max` / `event_retention_days` 的 `default` 是夹具默认（D-22 已把前两键 const 化为 2000 / 1000，旧名 `event_watermark_ms` 仅作读入别名），`tasks.md` Task 2a「冻结事件 `seq/watermark=2000ms/max_buffer=1000`」仍为 `pending`。因此下文出现的 2000 / 1000 / 30 一律写作「配置驱动，当前草案默认」，**不得硬编码**。
2. **`event` 信封的 `required` 只有 9 项**：`schema_version / event_id / cxo_agent_id / session_id / seq / ts / type / privacy_class / payload`。`turn_id / generation_round / causation_id / state_version / evidence_refs` 全部可缺省，DDL 因此对这几列放宽为可空（仅 `generation_round` 出现时 `turn_id` 必填，对应 schema `allOf` 的第一支）。
3. **信封没有 `episode_id`。** 只有 `appraisalCreatedPayload.episode_id` 与 `evidence_refs[kind=episode]` 携带 episode 关联，这直接导致「按 episode 删除」覆盖不足（§4.5、D-6）。
4. 本分支只新建上述两个文件；`.sql` 是**可执行 DDL 草案**，不是迁移脚本，任何执行都必须显式指定目标文件路径，禁止指向已有状态库。

## 2. 表结构与契约字段映射

### 2.1 表清单（4 张）

| 表 | 职责 | 契约来源 |
|---|---|---|
| `events` | 事件信封落库、定序、幂等、脱敏标记 | `motivation_v2.schema.json#/definitions/event` |
| `deletions` | 删除请求 + 双仓回执 + `deletion_epoch` 分配 | `deletionReceipt` + `deletionTombstonePayload.scope` |
| `tombstones` | 删除审计：仅 `event_id` 哈希 + `seq` + 类型与时间 | FR-13「保留 `event_id` 哈希、`seq`、tombstone」 |
| `schema_meta` | DDL 版本、冻结参数镜像、**原子 checkpoint** | `tasks.md` Task 3「原子 checkpoint 和重启恢复」 |

### 2.2 `event` 信封 → 列

| 信封字段 | 列 | 处理 |
|---|---|---|
| `event_id` | `event_id` TEXT PK | 幂等键 |
| `cxo_agent_id` / `session_id` | 同名 TEXT NOT NULL | 与 `seq` 组成唯一三元组 |
| `seq` | `seq` INTEGER NOT NULL | `UNIQUE(cxo_agent_id,session_id,seq)` |
| `ts` | `ts` TEXT NOT NULL | **入库规范化**为 `YYYY-MM-DDTHH:MM:SS.sssZ`（UTC 定宽），使字典序 = 时间序（见 D-7） |
| `type` / `privacy_class` | 同名 TEXT NOT NULL | 8 值 / 4 值枚举 CHECK，取值逐字来自 schema `enum` |
| `turn_id` / `generation_round` | 同名，可空 | `CHECK (generation_round IS NULL OR turn_id IS NOT NULL)` |
| `causation_id` / `state_version` | 同名，可空 | `state_version` 缺省语义见 D-10 |
| `schema_version` | `schema_version` INTEGER | `CHECK (=1)`，导出时逐行还原 |
| `payload` | `payload_json` TEXT | 脱敏时置 NULL；`json_valid()` 强制 |
| `evidence_refs` | `evidence_refs_json` TEXT | 原样保存，供 AC-17 导出与证据链回溯 |
| （派生） | `payload_sha256` | 幂等比较不读 payload；口径复用 `canonicalization.md` §4.1–4.2（键排序、紧凑分隔符、UTF-8、`ensure_ascii=false`）后取 SHA-256 |
| （派生） | `deleted` / `deletion_epoch` | 脱敏标记；`0` = 未删除代次，`>=1` = 该次删除的 epoch |

`payload_sha256` 只复用 `canonicalization.md` 的 §4.1–4.2 两条**序列化**规则，**刻意不复用** §4.3 的 float32 规则——该规则是为 `candidate_execution_hash` 定的，套到事件 payload 会把 `probabilities` 之类的数值改写，反而制造新的跨仓指纹分歧（D-8）。

### 2.3 `deletionReceipt` → `deletions`

字段逐一对应（`status / cxo_delete_ok / cx_s_delete_ok / cxo_deleted / cx_s_deleted / all_old_refs_unreadable / failures / next_retry_at / deletion_epoch`），并把 schema 的两条 `allOf` **下沉为表级 CHECK**：

- `status='deleted'` ⇒ 两仓 `*_ok=1`、`all_old_refs_unreadable=1`、`failures` 为空（对应 `deletionReceipt.allOf[0]`）；
- `status in ('failed','pending_retry')` ⇒ `next_retry_at` 非空且 `failures` 非空（对应 `allOf[1]`）。

这样「未真正删净却写 deleted」在存储层直接写不进去，是 AC-10「不得宣称 deleted」的可自动化判据之一。

`scope` 四值（`agent/session/episode/export`）来自 `deletionTombstonePayload.scope`，`deletionReceipt` 本身没有作用域字段，故作用域是**请求侧**记录，两者不混用。

## 3. 写入、定序与恢复

### 3.1 幂等写入（唯一入口 `record_event`）

判定顺序固定，前一步命中即返回，不进入下一步：

```
① event_id 已存在？
   同 payload_sha256 且同 (agent,session,seq)  → duplicate_ignored, 200, 落库 0 行
   否则（内容/位置不同）                       → event_sequence_conflict, 409, 不覆盖
② (agent,session,seq) 已被别的 event_id 占用 → event_sequence_conflict, 409
③ seq <= 已应用连续前缀                        → event_too_late, 409, 不改状态
④ seq == 前缀+1                               → 应用，并排空缓冲
⑤ seq >  前缀+1                               → 进入缺口状态机（§3.2）
```

落库 SQL（参数化，**事件行与 checkpoint 同一事务**）：

```sql
-- ① 幂等点查
SELECT session_id, seq, payload_sha256, deleted
  FROM events WHERE event_id = :event_id;

-- ② seq 占用点查
SELECT event_id, payload_sha256
  FROM events
 WHERE cxo_agent_id = :agent AND session_id = :session AND seq = :seq;

-- ④ 单事务写：事件行 + 全局 state_version + 会话前缀，三者同生共死
BEGIN IMMEDIATE;

INSERT INTO events (
  event_id, cxo_agent_id, session_id, turn_id, generation_round, seq, ts,
  type, privacy_class, causation_id, state_version, schema_version,
  payload_json, payload_sha256, evidence_refs_json
) VALUES (
  :event_id, :agent, :session, :turn_id, :generation_round, :seq, :ts_norm,
  :type, :privacy_class, :causation_id, :state_version, 1,
  :payload_json, :payload_sha256, :evidence_refs_json
)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id;

-- RETURNING 空行 ⇒ 并发下另一连接已写入，回 ① 做 duplicate/conflict 判定，不得继续推进 checkpoint

UPDATE schema_meta SET meta_value = :state_version, updated_at = :now
 WHERE meta_key = 'checkpoint.state_version';

UPDATE schema_meta SET meta_value = :seq, updated_at = :now
 WHERE meta_key = 'checkpoint.applied.' || :agent || '.' || :session;

COMMIT;
```

- `ON CONFLICT (event_id)` **只**兜住幂等键；`UNIQUE(agent,session,seq)` 冲突会抛 `IntegrityError`，映射为 `event_sequence_conflict`。②的预查是**优化，不是正确性来源**——并发下仍必须捕获该异常。
- `BEGIN IMMEDIATE` 而非 `BEGIN`：写事务一开始就取锁，避免「先读后写」的升级死锁。
- 任何一步不满足即 `COMMIT` 前回滚，`schema_meta` 与 `events` 不可能出现「一端已推进」的撕裂状态（NFR-3）。

### 3.2 缺口状态机：水位 2000ms / 缓冲 1000

`event.gap.json` 固化的行为：`seq=1` 应用、`seq=3` 到达而 `seq=2` 缺失时，**水印内**返回 200 且 `pending_seqs=[2]`、`state_version` 只推进到 7；**超水位**返回 409 `event_gap_closed`（`retry=after_repair`、`gap_must_be_filled_explicitly=true`），状态同样停在 7。

定义：

- `applied = schema_meta['checkpoint.applied.<agent>.<session>']`（连续已应用前缀，初始 `-1`）；
- `expected = applied + 1`；
- 缺口计时基准取**本地单调时钟**（首次观测到该缺口的时刻），不采信发送方 `ts` 差值——跨进程时钟偏差会让「迟到」变成可被对端操纵的量（D-7 关联）。`ts` 只用于回放排序与 TTL。
- 缓冲上限取 `event_buffer_max`（草案默认 1000），**全局**计数、按 `(agent,session)` 分桶。

处置：

| 条件 | 动作 | 返回 |
|---|---|---|
| `expected` 缺口被打开，计时 `< watermark_ms` 且缓冲未满 | 事件**只进内存缓冲**，不落 `events` | 200，`pending_seqs` = 缺失区间 |
| 计时 `>= watermark_ms` | 关闭缺口：登记缺失区间到 `schema_meta` 审计键与日志 | 409 `event_gap_closed` |
| 缓冲已达 `buffer_max` | 立即关闭缺口（**不驱逐**已缓冲项，避免静默丢事件） | 409 `event_gap_closed` |
| 缺口被显式补齐（缺失 `seq` 依次到达） | 依次应用并排空缓冲，`applied` 连续推进 | 200 |
| 缺口关闭后仍收到 `seq > applied` | 仍视为未补齐，继续 409（不得跳过并假装完整） | 409 `event_gap_closed` |

**关键风险（D-5）**：水位内的 200 是「已接收但未落盘」。进程崩溃会丢失这批事件，只能依赖 CX-O 重投（`event_id` 幂等可承受重投，但 CX-O 是否有重投义务尚未在契约中冻结）。

### 3.3 同 `ts` 的定序

`AC-1`「同 ts 由 seq 决定顺序」。因此**任何顺序相关操作只用 `(seq, event_id)`，绝不用 `ts`**：

```sql
SELECT * FROM events
 WHERE cxo_agent_id = :agent AND session_id = :session
 ORDER BY seq ASC, event_id ASC;
```

`idx_events_agent_session_ts` 只服务「按时间窗展示/清理」，不参与定序判定。

### 3.4 原子 checkpoint

一条 checkpoint 由三个键组成，**必须与事件插入同事务提交**：`checkpoint.state_version`（全局）、`checkpoint.applied.<agent>.<session>`（会话前缀）、`checkpoint.epoch`（写进程启动序号）。不做周期性快照——`events` 本身就是真相源，checkpoint 只是免去每次重启全表重算的缓存。若将来引入快照，必须遵守 `cx_steer._atomic.replace_with_retry` 的原子写约定（`AGENTS.md` §三-2），不得裸写。

### 3.5 重启恢复

```
启动
 └─ 读 schema_meta：schema_version / checkpoint.* 
     ├─ schema_version 不匹配 → motivation_state_corrupt（隔离原库，人工处理，禁止静默重建）
     ├─ checkpoint 缺失（首启）→ applied=-1，state_version=0
     └─ 校验一致性：
          MAX(seq) over events(deleted=0) 与 checkpoint.applied.* 是否自洽
          events 中出现连续前缀缺口（缺 seq 但更大 seq 已存在）→ 视为损坏
          checkpoint.epoch 与本次启动 epoch 冲突（旧进程迟到写）→ 拒绝本次写，报 motivation_state_corrupt
     ├─ 一致 → 用 events 重算 state_version 并与 checkpoint 比对，不等则以 events 为准并记录偏差
     └─ 恢复后清空内存缓冲：水位内未落盘事件不存在，等对端重投（D-5）
```

## 4. 删除、tombstone、`deletion_epoch` 与 redacted 回放

### 4.1 两阶段与状态机

沿用 `errors.md` 与 FR-13：`accepted → propagating → deleted / failed / pending_retry`，`pending_retry` 可再次进入 `propagating`。60s 是「对端在线」的 SLO，不是可放宽的超时；超时必须显示 `pending_retry` 并持续重试，不得进入 `deleted`。

### 4.2 本地脱敏（单事务，幂等可重放）

```sql
BEGIN IMMEDIATE;

-- 1) 分配 epoch 并登记请求（epoch 单调，由 schema_meta.last_deletion_epoch 递增）
UPDATE schema_meta SET meta_value = CAST(CAST(meta_value AS INTEGER) + 1 AS TEXT), updated_at = :now
 WHERE meta_key = 'last_deletion_epoch';
INSERT INTO deletions (deletion_id, scope, scope_agent_id, scope_session_id, scope_episode_id,
                       status, deletion_epoch, requested_at, updated_at)
VALUES (:deletion_id, :scope, :agent, :session, :episode, 'propagating',
        (SELECT CAST(meta_value AS INTEGER) FROM schema_meta WHERE meta_key = 'last_deletion_epoch'), :now, :now);

-- 2) 就地脱敏：payload 与指纹一起清空（DELETE 会带走 seq 与 redacted 回放标记，故不删行）
UPDATE events
   SET payload_json = NULL, payload_sha256 = NULL, deleted = 1, deletion_epoch = :epoch
 WHERE deleted = 0
   AND cxo_agent_id = :agent
   AND (:scope <> 'session' OR session_id = :session)
   AND (:scope <> 'episode' OR json_extract(payload_json, '$.episode_id') = :episode
        OR EXISTS (SELECT 1 FROM json_each(events.evidence_refs_json) r
                    WHERE json_extract(r.value, '$.kind') = 'episode'
                      AND json_extract(r.value, '$.ref') = :episode))
   AND (:scope <> 'export'  OR event_id IN (SELECT event_id FROM export_members WHERE export_id = :export_id));

-- 3) 写审计 tombstone（无原文，仅哈希 + seq）
INSERT INTO tombstones (event_id_sha256, cxo_agent_id, session_id, seq, type, ts,
                        deletion_id, deletion_epoch, deleted_at)
SELECT lower(hex(sha256(event_id))), cxo_agent_id, session_id, seq, type, ts,
       :deletion_id, :deletion_epoch, :now
  FROM events
 WHERE ... -- 与 2) 完全相同的选择条件（用变更行集对账）

-- 4) 回执推进（只有真的全清空才写 deleted，CHECK 会兜住）
UPDATE deletions SET status = 'deleted', cxo_delete_ok = 1, cx_s_delete_ok = 1,
                     all_old_refs_unreadable = 1, cxo_deleted = :n, cx_s_deleted = :m,
                     updated_at = :now
 WHERE deletion_id = :deletion_id;

COMMIT;
```

说明与缺陷（均为草案级，不隐藏）：

- `sha256()` / `hex()` **不是** SQLite 标准函数，§4.2 第 3 步必须由应用层逐行计算哈希后插入，或在加载扩展后启用。此处写出仅为表达「选择条件与审计行必须同集」，落地时必须改写。
- 第 2 步的 `json_extract` 依赖 JSON1（本机 `sqlite3 3.50.4` 实测可用）。
- `export_members` 表**不在本草案 4 表内**：`export` 作用域应有的成员表属于 T14 导出模块，本草案只留占位语义。
- tombstone 的插入与脱敏必须同事务；若分两次提交，中途崩溃会留下「已脱敏但无审计」的行，重启校验（§3.5）无法发现，故列为实现期硬要求。

### 4.3 `deletion_epoch` 语义

- `events.deletion_epoch = 0` 表示该行从未被删除；`>=1` 表示它属于第 N 次删除代次。
- 每次删除请求分配一个**全局单调** epoch（`deletions.deletion_epoch UNIQUE`），同一行若被二次删除，epoch 取**最新**值（当前实现取向），历史代次只留在 `tombstones` 与 `deletions` 审计里。
- epoch 存在的意义是让回放能区分「原本就没有」与「曾经有但被删」：前者没有行，后者有 `deleted=1` 的行且带 epoch。

### 4.4 redacted 回放

回放哈希输入（**草案口径，待 T2a 冻结**）：按 `(seq, event_id)` 升序，逐行取

```
[seq, event_id, ts, type, privacy_class, state_version, payload_sha256, deleted, deletion_epoch]
```

做 canonical JSON（键排序 + 紧凑分隔符）后整体 SHA-256。

后果：未删除数据集两次回放哈希一致（AC-1/TR-3.2）；删除后 `payload_sha256` 变 NULL、`deleted` 变 1、`deletion_epoch` 变 N，**哈希必然改变**，回放产物必须显式标注 `redacted=true` 并列出被脱敏的 `(seq, deletion_epoch)` 集合，不得声称仍可重建原状态（FR-13、AC-17）。

### 4.5 episode 作用域的真实覆盖（覆盖不足，D-6）

| 事件类型 | 是否可被 episode 作用域命中 |
|---|---|
| `appraisal.created`（payload 带 `episode_id`） | 是 |
| 任意类型，但 `evidence_refs` 含 `kind=episode` | 是 |
| `observation.text/asr/visual`、`action.result`、`calibration.manual`、`lifecycle` 且无 episode 引用 | **否** |

也就是说：按 episode 删除会**漏掉**绝大多数观测事件，而 `AC-10` 要求在 60s 内「按 agent/session/episode 删除」。这是信封契约的缺口，不是本草案的疏漏，必须在 T2a 裁决（见 D-6），本草案不擅自新增 `episode_id` 列。

## 5. 30 天 TTL 清理

```sql
-- 过期删除（retention_days 由 schema_meta.retention_days 读入，草案默认 30）
DELETE FROM events
 WHERE deleted = 0
   AND ts < :cutoff;          -- :cutoff = (now - retention_days) 的规范化 UTC 串

-- 审计与回执不随事件过期：deletions / tombstones 保留，供 AC-10 与导出对账
UPDATE schema_meta SET meta_value = :now, updated_at = :now WHERE meta_key = 'last_cleanup_at';
```

- 用字符串比较的前提是 `ts` 已按 §2.2 规范化到定宽 UTC（否则 `12:00:00Z` 与 `12:00:00.500Z` 的字典序会错位）。
- 清理必须**分批 + 事务提交**（每批 ≤ 若干千行），不得单事务删全库；清理后执行 `PRAGMA wal_checkpoint(TRUNCATE)` 回收 WAL。
- 已脱敏行（`deleted=1`）是否同样按 TTL 清除，属于隐私与审计的取舍：草案选择保留（`tombstones` 只留哈希，行本身无内容），列入 D-3 一并裁决。

## 6. 状态机（ASCII）

### 6.1 写入 / 定序

```
                      ┌──────────────────────────────┐
   收到事件 ──▶ ①幂等点查 │ event_id 已存在？             │
                      └───────┬──────────────┬───────┘
                       同内容 │              │ 不同内容
                              ▼              ▼
                     duplicate_ignored   event_sequence_conflict
                     200 / 落库 0 行       409 / 不得覆盖
                              │
              ┌───────────────┴────────────────┐
              ▼                                ▼
      ② seq 已被占用 ──▶ event_sequence_conflict (409)
              │ 否
              ▼
      ③ seq <= applied ──▶ S3 TOO_LATE (409 event_too_late，不改状态)
              │ 否
              ▼
      ④ seq == applied+1 ──▶ 应用 + 排空缓冲 ──▶ 回到 ④
              │ 否（seq > applied+1）
              ▼
      ┌───────────────────────────────┐
      │ S1 GAP_OPEN                   │  内存缓冲（≤ buffer_max=1000）
      │ 计时基准＝本地单调时钟         │  不落 events
      └───┬───────────────────────┬───┘
   <2000ms│               ≥2000ms 或 缓冲满
          ▼                       ▼
     200 暂存（pending_seqs）  ┌────────────────────────────┐
                              │ S2 GAP_CLOSED              │
                              │ 409 event_gap_closed       │
                              │ retry=after_repair         │
                              │ 登记缺失区间，状态不推进    │
                              └──────────┬─────────────────┘
                                         │ 缺失 seq 显式补齐
                                         ▼
                                  S0 IN_ORDER（缓冲排空后）

  并发写冲突（UNIQUE seq / RETURNING 空行）──▶ 回 ① 重新判定，禁止覆盖
  持久化失败（磁盘/锁超时）      ──▶ 503 motivation_persist_error，同一 request id 至多一次
```

### 6.2 删除 / 回执

```
 accepted ──▶ propagating ──┬──▶ deleted        （两仓 ok 且旧 ref 不可读，CHECK 强制）
                            ├──▶ failed         （failures 非空 + next_retry_at 非空）
                            └──▶ pending_retry ──▶ propagating（重试）
 deleted 后：events 行 deleted=1 / payload=NULL / deletion_epoch=N
             tombstones 追加审计行；回放标注 redacted；旧 ref 查询不可读
 对端不可达只能停在 pending_retry/failed → 当前不可判定，禁止宣称跨仓完成（AC-10）
```

## 7. 错误码映射（引用 `contracts/core/errors.md`）

| 触发条件 | `code` | HTTP | `retry` | 存储动作 |
|---|---|---|---|---|
| 载荷非法 / 枚举越界 / `privacy_class` 非 4 值 | `motivation_event_invalid` | 422 | `no` | 不落库（DDL CHECK 兜底） |
| 同 `seq` 不同 `event_id`，或同 `event_id` 不同内容 | `event_sequence_conflict` | 409 | `no` | 不落库，保留旧行 |
| 缺口超水位 / 缓冲满 / 缺口未补齐 | `event_gap_closed` | 409 | `after_repair` | 登记缺失区间，`applied` 不推进 |
| `seq <= applied`（该 seq 无行，如已 redacted 或历史洞） | `event_too_late` | 409 | `no` | 不改状态，写延迟审计日志 |
| checkpoint 与 `events` 不一致 / DDL 版本不匹配 | `motivation_state_corrupt` | 409 或启动错误 | `no` | 隔离原库，人工处理，禁止静默重建 |
| 事务提交失败（磁盘/`SQLITE_BUSY` 超时） | `motivation_persist_error` | 503 | `same_request_limited` | 回滚；同 request id 至多一次重试 |
| 删除期间旧 ref 被读取 | `deletion_in_progress` | 409 | `poll` | 拒绝读取，按 `deletion_id` 轮询 |
| 删除未达两仓终态 | `deletion_failed` | 503 | `poll` | 保持 `failed/pending_retry`，禁止写 `deleted` |
| 未授权采集/导出却收到敏感事件 | `privacy_authorization_required` | 403 | `no` | 不落库，停止对应采集 |

未新增任何错误码；上表 9 个码全部是 `errors.md` §1 已冻结项，`retry` 取值逐字取自 §2 六值枚举。

## 8. 测试向量（16 条）

约定：`A=agent-default, S=session-1`；`watermark=2000ms`、`buffer_max=1000`、`retention=30d` 均来自配置草案默认值；"状态"指 `checkpoint.state_version`。

| ID | 类别 | 输入 | 预期 |
|---|---|---|---|
| TV-01 | 重复 `event_id` | 同 `event_id`、同 `seq=5`、同 payload 投递两次（`event.duplicate.json`） | 200；落库 1 行；第二次 `duplicate_ignored`；状态增量 0；`state_version=7` |
| TV-02 | 重复 `event_id` 但内容不同 | 同 `event_id`、`seq=5`，payload 文本不同 | 409 `event_sequence_conflict`；`retry=no`；旧行不被覆盖；状态不变 |
| TV-03 | 同 `seq` 冲突 | 已存 `evt-A(seq=5)`，来 `evt-B(seq=5)`（`event.seq_conflict.json`） | 409 `event_sequence_conflict`；`stored_event_overwritten=false`；`state_version=7` 不变 |
| TV-04 | 缺口（水印内） | 先 `seq=1`，再 `seq=3`，距缺口打开 `<2000ms`（`event.gap.json` within） | 200；`pending_seqs=[2]`；仅 `seq=1` 落库；状态推进到 7；`seq=3` 不在 `events` |
| TV-05 | 缺口（超水位） | 同 TV-04，但缺口打开 `>=2000ms` | 409 `event_gap_closed`；`retry=after_repair`；`gap_must_be_filled_explicitly=true`；状态仍 7；缺失区间已登记 |
| TV-06 | 缺口补齐 | TV-05 之后投递 `seq=2`、再投递 `seq=3` | 两条均 200；`seq=2,3` 依次落库；`applied` 连续到 3；`pending_seqs` 清空；无 409 |
| TV-07 | 迟到 | `applied=5` 后投递 `seq=3`（不同 `event_id`，该 seq 已被 redacted 清除） | 409 `event_too_late`；`retry=no`；不落库；状态不变；写延迟审计 |
| TV-08 | 缓冲上限 | 同会话一次性投递 `applied+2 .. applied+1002`（1001 条） | 第 1001 条触发 `buffer_max` 上限 → 409 `event_gap_closed`；内存缓冲**恒 ≤1000**；无事件被静默丢弃（缓冲区内容与 `pending_seqs` 对账一致） |
| TV-09 | 同 `ts` 不同 `seq` | 3 条事件 `ts` 全相同、`seq=7,8,9`，乱序投递 | 200；回放顺序恒为 `seq` 升序；两次回放哈希一致；与投递顺序无关 |
| TV-10 | 原子 checkpoint | 在 `COMMIT` 前后各注入一次进程强杀（模拟） | 强杀前：无该行、checkpoint 未推进；强杀后：行与 checkpoint 同时可见；不存在「行在、checkpoint 未推进」或反向 |
| TV-11 | 重启恢复（一致） | 提交 `seq=1..5` 后重启 | `applied=5` 由 `schema_meta` 读出；重投 `seq=5` 同 `event_id` → TV-01 行为；无需全表重算 |
| TV-12 | 重启恢复（损坏） | 手工把 `checkpoint.applied.A.S` 改成大于 `MAX(seq)` | 启动即 `motivation_state_corrupt`；原库被隔离（只读+改名），不被静默覆盖、不被重建 |
| TV-13 | 按 session 删除 | 对 `(A,S)` 发起 `deletion_id=D1` | 该 session 全部行 `deleted=1`、`payload_json/payload_sha256=NULL`、`deletion_epoch=1`；`tombstones` 行数 = 被删行数；旧 ref 读不到 payload；`deletions.status` 仅在两仓 ok 时为 `deleted` |
| TV-14 | 按 episode 删除 | 对 `episode=E1` 发起删除，数据集含 2 条 `appraisal.created(episode_id=E1)` + 5 条无 episode 关联的观测事件 | 仅 2 条被命中并脱敏；5 条不变——**该覆盖不足是 D-6 的记录用证据，不是通过判据** |
| TV-15 | 部分失败 | 对端不可达 | `status` 停在 `pending_retry`（或 `failed`）；`next_retry_at` 非空；`failures` 非空；`deletionReceipt` 不得为 `deleted`；旧 ref 读取返回 `deletion_in_progress`/`deletion_failed` |
| TV-16 | 回放（未删除 vs 已删除） | ①同一事件流回放两次；②删除后重放（`AC-17`） | ①两次哈希一致、零网络；②哈希**不同**且响应标注 `redacted=true` 并列出 `(seq, deletion_epoch)`；不返回任何原 payload |

补充：§10 已实测的 8 项 DDL 约束拒绝行为（`UNIQUE seq`、脱敏 CHECK ×2、`privacy_class` 枚举、`generation_round→turn_id`、`json_valid`、`status=deleted` 前置条件、`pending_retry` 前置条件、tombstone 外键）可直接作为 TV-01/02/03/15 的存储层断言。

## 9. 未闭合项

### 9.1 待人类裁决（D-1 ~ D-4）

| ID | 事项 | 当前草案取向 | 影响 / 需裁决的问题 |
|---|---|---|---|
| D-1 | **SQLite vs JSONL 最终选型** | 单 SQLite（4 表） | `tasks.md` Task 3 明确「JSONL+SQLite 或单 SQLite 在 T2 固定，不能执行中随意换」，而 T2a 仍 `pending`。需裁决：单库（本草案）／JSONL 主存 + SQLite 索引？若选后者，`events` 的唯一约束与原子 checkpoint 语义要整体重写。 |
| D-2 | **payload 大小上限** | 未设上限，仅 `json_valid` | `observationTextPayload.text` 上限 100000 字符，图像/ASR 可能更大。需裁决：单事件 payload 上限、超限是拒绝（新错误码？`errors.md` 无对应码）还是外置 blob 引用；SQLite 行内大文本会拖慢 WAL 与回放。 |
| D-3 | **加密需求** | 不加密（明文 SQLite + WAL 旁路文件） | `sensitive_content` 类事件明文落盘，WAL/`-shm` 与磁盘残留同样含明文。需裁决：是否需要静态加密（SQLCipher / 应用层字段加密）、以及已脱敏行（`deleted=1`）是否也按 30 天 TTL 清除。加密会推翻 `ORDER BY seq` 与唯一约束的可用性，属架构分叉。 |
| D-4 | **跨进程写锁** | 单写进程 + `BEGIN IMMEDIATE` + `busy_timeout=5000` | 若 CX-O 多进程（服务 / 后台任务 / 标定器）同时写，SQLite 只有库级写锁；需裁决：单写者代理进程（推荐）／每进程独立库+合并／依赖 `busy_timeout` 硬扛。此项不定，`motivation_persist_error` 的触发频率无法预估。 |

### 9.2 本草案自查发现（D-5 ~ D-10，需随 D-1 一并裁决）

| ID | 事项 | 说明 |
|---|---|---|
| D-5 | 水位内暂存不落盘 | 200 只是「已接收未落盘」，崩溃即丢；契约未规定 CX-O 重投义务。备选：新增暂存表（本草案刻意未建，避免草案越界）。 |
| D-6 | episode 作用域覆盖不足 | 信封无 `episode_id`，仅 `appraisal.created` 与 `evidence_refs` 可命中（§4.5），与 AC-10 的「按 episode 删除」不完备。需 T2a 决定：加可选 `episode_id`（MINOR）／入库时由 reducer 写派生关联表／接受覆盖不足并在回执 `failures` 显式登记。 |
| D-7 | `ts` 规范化 vs 原串保真 | DDL 只存规范化定宽串以换取字典序与 TTL 正确；若导出要求信封逐字往返，需新增 `ts_raw` 列。 |
| D-8 | payload 数值序列化口径 | `payload_sha256` 复用 `canonicalization.md` §4.1–4.2 但**不**复用 float32 规则；跨仓（Python/JS）重现性未验证。 |
| D-9 | `event_id` 明文是否保留 | `events` 保留 `event_id` 明文（AC-1 回放与幂等需要），`tombstones` 只存哈希（FR-13 口径）。两者是否冲突属隐私解释问题。 |
| D-10 | `state_version` 可空语义 | schema 未将其列入 `required`；NULL 时回放不得当作 0，当前草案按「原样存 NULL，应用层决定」处理，未定义回退规则。 |

## 10. 本次实测证据（可复现，非声称）

环境：`Python 3.14.4`、`sqlite3 3.50.4`、JSON1 可用（同一条命令内实测）。

1. `t3_event_store.sql` 在 `sqlite3 :memory:` 上 `executescript` **通过**，产出 4 表 + 7 个显式索引（`idx_events_agent_session_ts`、`idx_events_ts`、`idx_events_live_seq`、`idx_deletions_status`、`idx_deletions_scope`、`idx_tombstones_deletion`、`idx_tombstones_agent_session`），`PRAGMA foreign_keys` 回报 `1`。
2. 8 项约束拒绝行为实测：`UNIQUE(cxo_agent_id,session_id,seq)` 冲突、`deleted=1` 仍带 payload、`deleted=0` 却带 epoch、非法 `privacy_class`、`generation_round` 无 `turn_id`、非法 `payload_json`、`status='deleted'` 缺两仓 ok、`pending_retry` 缺 `next_retry_at`、孤儿 tombstone 外键——全部抛出预期错误。
3. **未验证**：WAL 模式下多进/多线程真实并发、掉电语义、10 万级事件回放性能、真实 CX-O 写入路径。上述任一项都要求 T2a 冻结后由实现分支补测；本文不据此声明 AC-1/AC-10 通过。

> 审查提醒（rules-0 §四-8 降级第 0 条）：本产物由 subagent 分支产出，无法自行拉起 GN-004。请主线程在合流前对本草案执行 GN-004 独立审查或人工替代审查，并在 `current-note.md` 登记结论；未审查前不得据此进入实现分支。
