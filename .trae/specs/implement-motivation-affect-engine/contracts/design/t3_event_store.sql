-- ============================================================================
-- t3_event_store.sql — T3 事件存储 DDL 草案（draft-v1）
--
-- 状态：预研草案（DESIGN DRAFT）。**未实现、未注册进任何运行路径、未落 public/**。
-- 依赖：T2a 核心契约冻结（tasks.md 中 T2a 仍为 pending，故本文所有取舍均为待裁决草案）。
-- 依据（只读引用，未修改）：
--   contracts/core/motivation_v2.schema.json        definitions.event / deletionReceipt
--   contracts/core/motivation_v2_ext.schema.json    deletionTombstonePayload / deletionCounts / appraisalCreatedPayload
--   contracts/core/motivation_v2_config.schema.json out_of_order_watermark_ms=2000（const，旧名 event_watermark_ms 仅读入别名） / event_buffer_max=1000（const） / event_retention_days=30
--   contracts/core/canonicalization.md              §4.1-4.2（键排序 + 紧凑分隔符 + UTF-8），复用为 payload 指纹口径
--   contracts/core/errors.md                        §1 错误码表 / §2 重试枚举
--   contracts/mock/scenarios/event.{duplicate,seq_conflict,gap}.json
--   spec.md FR-1 / FR-13 / FR-14、AC-1 / AC-10 / AC-17、NFR-3
--
-- 环境实测（本次执行所得，非声明）：Python 3.14.4 + sqlite3 3.50.4，JSON1 可用。
-- 表数：4（events / deletions / tombstones / schema_meta）。
-- 本文件不含任何业务数据、不含加密实现、不含迁移脚本；AC-1/AC-10 的通过判定不因本文件存在而成立。
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 0. 连接级 PRAGMA 说明
-- ---------------------------------------------------------------------------
-- journal_mode = WAL：**持久化到数据库文件**，只需设置一次；后续连接沿用。
--   允许「读回放 / 写入库」并发，避免长期持有写锁；代价是需要额外 -wal/-shm 两个旁路文件。
-- synchronous = FULL：与 NFR-3「原子写」一致。WAL 下默认 NORMAL 会在掉电时丢失最近若干已 COMMIT
--   事务（仅保证进程崩溃安全，不保证掉电安全），本域事件是状态重建唯一真相源，故取 FULL。
-- foreign_keys = ON：**每连接必须重设**，SQLite 默认关闭。本文的 tombstones.deletion_id ->
--   deletions.deletion_id 外键只在开启时生效；应用层必须显式开启，不得依赖默认值。
-- busy_timeout：跨进程写竞争时等待而不是立刻 SQLITE_BUSY（跨进程写锁仍是未闭合项 D-4）。
PRAGMA journal_mode = WAL;
PRAGMA synchronous  = FULL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

-- ---------------------------------------------------------------------------
-- 1. schema_meta —— 元数据与原子 checkpoint
-- ---------------------------------------------------------------------------
-- 约定键（值一律以 TEXT 存放，读取侧显式转型）：
--   schema_version            事件库 DDL 版本
--   watermark_ms              冻结水印，与 config.out_of_order_watermark_ms 同步（const 2000）
--   buffer_max                冻结缓冲上限，与 config.event_buffer_max 同步（const 1000）
--   retention_days            与 config.event_retention_days 同步（默认 30）
--   checkpoint.state_version  已应用的全局 state_version（与 events 同事务推进）
--   checkpoint.applied.<agent>.<session>  该会话连续已应用前缀 last_applied_seq
--   checkpoint.epoch          写进程启动 epoch，用于识别「旧进程迟到写入」
--   last_deletion_epoch       deletion_epoch 分配计数器（单调递增，>=1）
--   last_cleanup_at           上一次 TTL 清理时间（仅审计）
CREATE TABLE IF NOT EXISTS schema_meta (
  meta_key   TEXT PRIMARY KEY CHECK (length(meta_key) BETWEEN 1 AND 256),
  meta_value TEXT NOT NULL,
  updated_at TEXT NOT NULL          -- 规范化 UTC，YYYY-MM-DDTHH:MM:SS.sssZ
);

-- ---------------------------------------------------------------------------
-- 2. events —— 事件信封落库表
-- ---------------------------------------------------------------------------
-- 字段来源全部来自 motivation_v2.schema.json#/definitions/event（信封 required 集之外的字段
-- 在契约里均可缺省，故此处对应列为可空）。三处非信封列及其理由：
--   payload_sha256    幂等判定需要在「不读 payload」的前提下比较载荷；口径复用
--                     canonicalization.md §4.1-4.2（键排序 + 紧凑分隔符 + UTF-8）后取 SHA-256。
--   evidence_refs_json 信封 evidence_refs 原样保存，供 AC-17 导出/回放与证据链回溯。
--   schema_version    信封必填常量，导出时必须逐行还原。
-- ts 存规范化串（UTC + 毫秒 + 固定宽度），使 (ts) 字典序等于时间序；原串保真问题见未闭合项 D-6。
CREATE TABLE IF NOT EXISTS events (
  event_id           TEXT    PRIMARY KEY,                     -- 信封 event_id（幂等键）
  cxo_agent_id       TEXT    NOT NULL CHECK (length(cxo_agent_id) BETWEEN 1 AND 128),
  session_id         TEXT    NOT NULL CHECK (length(session_id) BETWEEN 1 AND 128),
  turn_id            TEXT,
  generation_round   INTEGER CHECK (generation_round IS NULL OR generation_round >= 1),
  seq                INTEGER NOT NULL CHECK (seq >= 0),        -- 每 (agent,session) 单调
  ts                 TEXT    NOT NULL,                         -- 规范化 UTC：YYYY-MM-DDTHH:MM:SS.sssZ
  type               TEXT    NOT NULL CHECK (type IN (
                       'observation.text', 'observation.asr', 'observation.visual',
                       'action.result', 'appraisal.created', 'calibration.manual',
                       'lifecycle', 'deletion.tombstone')),
  privacy_class      TEXT    NOT NULL CHECK (privacy_class IN (
                       'ephemeral', 'local_metadata', 'sensitive_content', 'research_authorized')),
  causation_id       TEXT,
  state_version      INTEGER CHECK (state_version IS NULL OR state_version >= 0),
  schema_version     INTEGER NOT NULL CHECK (schema_version = 1),
  payload_json       TEXT,                                     -- 删改后置 NULL（就地脱敏）
  payload_sha256     TEXT    CHECK (payload_sha256 IS NULL
                                    OR (length(payload_sha256) = 64
                                        AND payload_sha256 GLOB '[0-9a-f]*')),
  evidence_refs_json TEXT    NOT NULL DEFAULT '[]' CHECK (json_valid(evidence_refs_json)),
  deleted            INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1)),
  deletion_epoch     INTEGER NOT NULL DEFAULT 0 CHECK (deletion_epoch >= 0),

  -- 信封 allOf：出现 generation_round 时 turn_id 必填
  CHECK (generation_round IS NULL OR turn_id IS NOT NULL),
  -- 载荷必须合法 JSON（deleted=1 时允许为 NULL）
  CHECK (payload_json IS NULL OR json_valid(payload_json)),
  -- 脱敏完整性：活行三件套齐备且 epoch=0；脱敏行 payload/hash 必须清空且 epoch>=1。
  -- 该约束使「删除后仍可读到原文」在存储层直接不可能，是 AC-10 的可自动化判据。
  CHECK ((deleted = 0 AND payload_json IS NOT NULL AND payload_sha256 IS NOT NULL
          AND deletion_epoch = 0)
      OR (deleted = 1 AND payload_json IS NULL AND payload_sha256 IS NULL
          AND deletion_epoch >= 1)),
  -- AC-1：同 (cxo_agent_id, session_id, seq) 唯一；冲突不得覆盖
  UNIQUE (cxo_agent_id, session_id, seq)
);

-- 回放主路径：按 agent/session 时间序读取（同 ts 由 seq 决定，见 t3_event_store.md §3.3）
CREATE INDEX IF NOT EXISTS idx_events_agent_session_ts
  ON events (cxo_agent_id, session_id, ts);
-- TTL 清理：按 ts 扫描过期行（retention_days 默认 30）
CREATE INDEX IF NOT EXISTS idx_events_ts ON events (ts);
-- 缺口/迟到判定只需活行的连续前缀，脱敏行不参与定序
CREATE INDEX IF NOT EXISTS idx_events_live_seq
  ON events (cxo_agent_id, session_id, seq) WHERE deleted = 0;

-- ---------------------------------------------------------------------------
-- 3. deletions —— 删除请求与双仓回执
-- ---------------------------------------------------------------------------
-- 对齐 motivation_v2.schema.json#/definitions/deletionReceipt 的字段与 allOf，
-- 另加信封 deletionTombstonePayload.scope 的四值作用域。注意：deletionReceipt 本身没有
-- scope 字段，作用域只在 tombstone payload 里定义，故 scope 在此表是「请求侧」记录。
CREATE TABLE IF NOT EXISTS deletions (
  deletion_id              TEXT    PRIMARY KEY CHECK (length(deletion_id) BETWEEN 1 AND 128),
  scope                    TEXT    NOT NULL CHECK (scope IN ('agent', 'session', 'episode', 'export')),
  scope_agent_id           TEXT,
  scope_session_id         TEXT,
  scope_episode_id         TEXT,
  scope_export_id          TEXT,
  status                   TEXT    NOT NULL CHECK (status IN (
                             'accepted', 'propagating', 'deleted', 'failed', 'pending_retry')),
  deletion_epoch           INTEGER NOT NULL UNIQUE CHECK (deletion_epoch >= 1),
  cxo_delete_ok            INTEGER NOT NULL DEFAULT 0 CHECK (cxo_delete_ok IN (0, 1)),
  cx_s_delete_ok           INTEGER NOT NULL DEFAULT 0 CHECK (cx_s_delete_ok IN (0, 1)),
  cxo_deleted              INTEGER NOT NULL DEFAULT 0 CHECK (cxo_deleted >= 0),
  cx_s_deleted             INTEGER NOT NULL DEFAULT 0 CHECK (cx_s_deleted >= 0),
  all_old_refs_unreadable  INTEGER NOT NULL DEFAULT 0 CHECK (all_old_refs_unreadable IN (0, 1)),
  failures_json            TEXT    NOT NULL DEFAULT '[]' CHECK (json_valid(failures_json)),
  next_retry_at            TEXT,
  requested_at             TEXT    NOT NULL,
  updated_at               TEXT    NOT NULL,

  -- 作用域必填项
  CHECK (scope <> 'agent'   OR scope_agent_id IS NOT NULL),
  CHECK (scope <> 'session' OR (scope_agent_id IS NOT NULL AND scope_session_id IS NOT NULL)),
  CHECK (scope <> 'episode' OR (scope_agent_id IS NOT NULL AND scope_episode_id IS NOT NULL)),
  CHECK (scope <> 'export'  OR scope_export_id IS NOT NULL),
  -- deletionReceipt allOf #1：status=deleted 必须两仓都成功、旧 ref 不可读、failures 为空
  CHECK (status <> 'deleted'
         OR (cxo_delete_ok = 1 AND cx_s_delete_ok = 1
             AND all_old_refs_unreadable = 1 AND failures_json = '[]')),
  -- deletionReceipt allOf #2：failed / pending_retry 必须给出失败项与下一次重试时间
  CHECK (status NOT IN ('failed', 'pending_retry')
         OR (next_retry_at IS NOT NULL AND failures_json <> '[]'))
);

CREATE INDEX IF NOT EXISTS idx_deletions_status ON deletions (status, next_retry_at);
CREATE INDEX IF NOT EXISTS idx_deletions_scope
  ON deletions (scope, scope_agent_id, scope_session_id, scope_episode_id);

-- ---------------------------------------------------------------------------
-- 4. tombstones —— 删除审计（保留 event_id 哈希与 seq，不留原文）
-- ---------------------------------------------------------------------------
-- FR-13：「删除后保留 event_id 哈希、seq、deletion tombstone 和新的 deletion_epoch」。
-- 故此处只存 event_id_sha256（SHA-256(UTF-8(event_id))），不存 event_id 明文；
-- events 行本身保留 event_id 与 seq 以便 redacted 回放仍能标注「此处曾有事件」。
CREATE TABLE IF NOT EXISTS tombstones (
  event_id_sha256  TEXT    PRIMARY KEY CHECK (length(event_id_sha256) = 64
                                              AND event_id_sha256 GLOB '[0-9a-f]*'),
  cxo_agent_id     TEXT    NOT NULL,
  session_id       TEXT    NOT NULL,
  seq              INTEGER NOT NULL CHECK (seq >= 0),
  type             TEXT    NOT NULL,                          -- 仅统计用枚举名，不含内容
  ts               TEXT    NOT NULL,
  deletion_id      TEXT    NOT NULL,
  deletion_epoch   INTEGER NOT NULL CHECK (deletion_epoch >= 1),
  deleted_at       TEXT    NOT NULL,
  FOREIGN KEY (deletion_id) REFERENCES deletions (deletion_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_tombstones_deletion ON tombstones (deletion_id);
CREATE INDEX IF NOT EXISTS idx_tombstones_agent_session
  ON tombstones (cxo_agent_id, session_id, seq);

-- ============================================================================
-- 未包含项（刻意不做，避免草案越界）：
--   * 无 events 暂存表：水印内乱序事件只驻内存缓冲（见 md §3.2 与未闭合项 D-5）。
--   * 无 episode -> event 派生表：episode 作用域删除依赖 payload_json/appraisal.created
--     的 episode_id 与 evidence_refs，覆盖不足登记为未闭合项 D-2。
--   * 无触发器、无 UPSERT：任何覆盖既有行的写法都被本 DDL 的 UNIQUE 约束拒绝。
--   * 无加密（未闭合项 D-3）、无跨进程写锁协议（D-4）、无迁移脚本。
-- ============================================================================
