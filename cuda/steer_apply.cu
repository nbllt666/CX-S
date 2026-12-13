// CX-S 动机注入 · Step 1–9 kernel（一个 block 处理一个 token）。
//
// 契约来源：上游文档 v3.18 §5.2（堆叠口径）/ §5.4.1（apply 执行契约，Step 1–9）/
// §4.1（延迟预算：Step 8 每 (layer,token) 1 次必做 atomicMin + 至多 1 次条件 atomicAdd）/
// §10.5（字段命名）。
//
// 纠偏（spec D1/D2）：流数 / hidden / 层数全部运行时传入，模板只带 MAX_STREAMS /
// MAX_UNITS / BLOCK 三个容量上界；不含任何旧基线架构数字。
//
// 顺序写死（§5.4.1）：Step 3 投影 → Step 4 输入安全边界 → Step 5/6 逐 unit
// `compose_step()`（**禁止内联 Δp / p_pre / clamp() 公式**）→ Step 7 逐流累加进
// 堆叠矩阵 ΔH_pre[S][D] → Step 8（首次 ε 缩放 → 单一全局轴 capping → 收尾 ε 投影，
// s/δ/λ 为共享标量）→ Step 9 写回。禁止把 ΔH_pre 折成单向量、禁止逐流 Projε。
#include <cassert>
#include <cstddef>
#include <cstring>
#include <type_traits>

#include <cuda_runtime.h>

#include "cx_steer/scalar_step.hpp"
#include "cx_steer/steer_types.hpp"

namespace cx_steer {

// ---------------------------------------------------------------------------
// Step 6 审计槽：每 token 每 unit 8B（§4.1 / §5.4.1 Step 6）
// ---------------------------------------------------------------------------

/// `1×float(p_pre) + 2×bool`，对齐 8B。**不存 p_dev**；`p_tgt` 由 post-write 用
/// `clamp_step(p_pre, clamp_lo, clamp_hi)` 重算，不另占槽（缓冲不扩 8B→12B）。
struct AuditSlot {
  float p_pre;
  unsigned char hit_lo;
  unsigned char hit_hi;
  unsigned char pad[2];
};

static_assert(sizeof(AuditSlot) == 8, "AuditSlot 必须是 8B（每 token 每 unit 一槽，A14 账本）");
static_assert(std::is_trivially_copyable_v<AuditSlot>, "AuditSlot 必须是 trivially copyable");

// ---------------------------------------------------------------------------
// block 级归约（单 block 处理一个 token，故只需 block 归约）
// ---------------------------------------------------------------------------

/// 块内求和：返回值仅在 `threadIdx.x == 0` 上有效（含内部 __syncthreads）。
template <int BLOCK>
__device__ __forceinline__ float block_sum(float value, float* scratch) {
  scratch[threadIdx.x] = value;
  __syncthreads();
  for (int stride = BLOCK / 2; stride > 0; stride >>= 1) {
    if (static_cast<int>(threadIdx.x) < stride) {
      scratch[threadIdx.x] += scratch[threadIdx.x + stride];
    }
    __syncthreads();
  }
  return scratch[0];
}

/// `min(1, x)`：纯比较实现（不用 fminf，保持与标量核同一数值风格）。
/// NaN 落入 else 分支 → 返回 1.0（未缩放），保证 s ∈ (0,1]。
__device__ __forceinline__ float min_one(float x) { return (x < 1.0f) ? x : 1.0f; }

// ---------------------------------------------------------------------------
// steer_apply_kernel：Step 1–9
// ---------------------------------------------------------------------------

/// @param R             残差流堆叠 `[T][n_streams][hidden]`（就地写回 h' = h + λ·Y_s）
/// @param T             token 数（blockIdx.x 遍历）
/// @param n_streams     运行时流数（≤ MAX_STREAMS；qwen3.6=1 / qwen4=4）
/// @param hidden        运行时 hidden（profile.hidden_size）
/// @param gates         路径 A 的逐元素 read gate `[T][n_streams][hidden]`
///                      （引擎 fused read 的替代输入；路径 B 不使用）
/// @param layer         全局 layer 索引（三张表已由 launcher 按 [layer] 解析，
///                      **无 layer_local 偏移**；此参数供审计/断言留痕）
/// @param units         本层 unit 数组（同层子集）
/// @param n_units       本层 unit 数（≤ MAX_UNITS）
/// @param assistant_axis 本层全局 Assistant Axis `â_ℓ`（[hidden]，‖â_ℓ‖=1）
/// @param omega_layer   本层层级 write gate `ω̃_s`（[n_streams]，Σ_s ω̃_s ≡ 1）
/// @param tau           本层 capping 阈值 `τ = tau_layer[l]`（≥ 0 且有限，τ=0 合法）
/// @param epsilon       `epsilon[group_resolved]`
/// @param dir_table     方向表基地址 `[max_dirs][dir_stride]`（dir_slot → v̂_j）
/// @param dir_stride    方向表行距（≥ hidden）
/// @param audit_buf     Step 6 审计缓冲 `[T][MAX_UNITS]` AuditSlot（可空）
/// @param eps_min_bits  Step 8 归约标量（COLD 期固定地址，每卡一份；可空）
/// @param eps_trigger_count Step 8 归约标量（同上）
template <int MAX_STREAMS, int MAX_UNITS, int BLOCK>
__global__ void steer_apply_kernel(float* R,
                                   long long T,
                                   int n_streams,
                                   int hidden,
                                   const float* gates,
                                   int layer,
                                   const InjectUnitPOD<MAX_STREAMS>* units,
                                   int n_units,
                                   const float* assistant_axis,
                                   const float* omega_layer,
                                   float tau,
                                   float epsilon,
                                   const float* dir_table,
                                   int dir_stride,
                                   float* audit_buf,
                                   unsigned int* eps_min_bits,
                                   unsigned int* eps_trigger_count) {
  // ---- Step 1：一个 block 一个 token；enabled 短路由 launcher 在启动前完成 ----
  const long long t = static_cast<long long>(blockIdx.x);
  if (t >= T) {
    return;
  }
  const int tid = static_cast<int>(threadIdx.x);
  const int S = n_streams;
  const int D = hidden;
  if (S < 1 || S > MAX_STREAMS || D < 1 || n_units < 0 || n_units > MAX_UNITS) {
    return;  // 契约防护：容量上界由模板固定，越界不启动
  }
  (void)layer;  // 三张表已按全局 layer 由 launcher 解析（无 layer_local 偏移）

  // 动态 shared：ΔH_pre[X][Y][hidden] + h_agg[hidden] + Δp_eff[MAX_UNITS] + 标量槽 + 归约槽
  extern __shared__ float smem[];
  float* s_pre = smem;                            // [S][D]：ΔH_pre → X → Y
  float* s_hagg = s_pre + static_cast<size_t>(S) * D;  // [D]：路径 A 的 h_agg
  float* s_dp = s_hagg + D;                       // [MAX_UNITS]：逐 unit Δp_eff
  float* s_scal = s_dp + MAX_UNITS;               // [4]：s / ‖H‖_F / δ / λ
  float* s_red = s_scal + 4;                      // [BLOCK]：归约暂存

  const float* h_base = R + t * static_cast<long long>(S) * D;

  // ---- Step 2/3：标量投影（逐 unit 各得一个标量 p_j）----
  // 路径 A：逐元素 gate 聚合一次（所有 unit 共用 h_agg），再逐 unit 点积；
  // 路径 B（flags bit1=1）：不使用 gates，ω_s := write_weight[s] 标量加权。
  bool need_hagg = false;
  for (int j = 0; j < n_units; ++j) {
    if ((units[j].flags & kFlagPathB) == 0u) {
      need_hagg = true;
      break;
    }
  }
  if (need_hagg) {
    if (gates == nullptr) {
      return;  // 路径 A 必须有逐元素 read gate 输入（fused read 替代）
    }
    for (int d = tid; d < D; d += BLOCK) {
      float acc = 0.0f;
      float wsum = 0.0f;
      for (int s = 0; s < S; ++s) {
        const float w = gates[(static_cast<size_t>(t) * S + s) * D + d];
        wsum += w;
        acc += w * h_base[static_cast<size_t>(s) * D + d];
      }
      s_hagg[d] = acc / (wsum + kPathBGuardDelta);
    }
  }
  __syncthreads();

  // ---- Step 3（投影）→ Step 4（输入安全边界）→ Step 5/6（compose_step）----
  for (int j = 0; j < n_units; ++j) {
    const InjectUnitPOD<MAX_STREAMS>& u = units[j];
    const float* v = dir_table + static_cast<size_t>(u.dir_slot) * static_cast<size_t>(dir_stride);

    float p_j = 0.0f;
    if ((u.flags & kFlagPathB) != 0u) {
      // 路径 B 降级：p_j = Σ_s ω_s ⟨h_s, v̂_j⟩ / (1 + δ)，ω_s = write_weight[s]
      float acc = 0.0f;
      for (int s = 0; s < S; ++s) {
        float dot = 0.0f;
        for (int d = tid; d < D; d += BLOCK) {
          dot += h_base[static_cast<size_t>(s) * D + d] * v[d];
        }
        const float ds = block_sum<BLOCK>(dot, s_red);
        acc += u.write_weight[s] * ds;
      }
      p_j = acc / (1.0f + kPathBGuardDelta);
    } else {
      // 路径 A：p_j = ⟨h_agg, v̂_j⟩
      float dot = 0.0f;
      for (int d = tid; d < D; d += BLOCK) {
        dot += s_hagg[d] * v[d];
      }
      p_j = block_sum<BLOCK>(dot, s_red);
    }

    if (tid == 0) {
      // Step 4：恒双侧恒有限安全边界，钳**输入**绝对投影（与 compose_step 内部同口径、
      // 此处幂等重算一次；复用唯一 clamp 实现 clamp_step，不写内联分叉公式）
      const float three_over = 3.0f / u.inv_sigma;
      const float lo_safe = u.p_bar - three_over;
      const float hi_safe = u.p_bar + three_over;
      float p_dev = p_j;
      bool safe_lo = false;
      bool safe_hi = false;
      clamp_step(p_j, lo_safe, hi_safe, &p_dev, &safe_lo, &safe_hi);
      (void)safe_lo;
      (void)safe_hi;

      // Step 5/6：**逐 unit 调一次 compose_step()**（7 参不变，实参全部取自 InjectUnit[j]）
      // —— kernel 侧唯一落点，禁止另写 Δp / p_pre / clamp() 内联公式（A19 ②）。
      float p_pre = 0.0f;
      float p_tgt = 0.0f;
      float dp_eff = 0.0f;
      bool hit_lo = false;
      bool hit_hi = false;
      compose_step(p_dev, u.p_bar, u.inv_sigma, u.alpha_abs, u.g, u.clamp_lo, u.clamp_hi,
                   &p_pre, &p_tgt, &dp_eff, &hit_lo, &hit_hi);

      s_dp[j] = dp_eff;

      // Step 6 审计采集点：每 token 每 unit 只写 1×float(p_pre) + 2×bool（对齐 8B）
      if (audit_buf != nullptr) {
        AuditSlot* slots = reinterpret_cast<AuditSlot*>(audit_buf);
        AuditSlot& slot = slots[static_cast<size_t>(t) * MAX_UNITS + j];
        slot.p_pre = p_pre;
        slot.hit_lo = hit_lo ? static_cast<unsigned char>(1) : static_cast<unsigned char>(0);
        slot.hit_hi = hit_hi ? static_cast<unsigned char>(1) : static_cast<unsigned char>(0);
        slot.pad[0] = 0;
        slot.pad[1] = 0;
      }
    }
    __syncthreads();
  }

  // ---- Step 7：Δh_pre_{j,s} = ω̃_{j,s}·Δp_eff_j·v̂_j，按 unit 累加进第 s 行 ----
  // 【堆叠矩阵 ΔH_pre ∈ ℝ^{S×D}：只按 unit 累加进第 s 行，不对各流求和】
  for (int s = 0; s < S; ++s) {
    for (int d = tid; d < D; d += BLOCK) {
      s_pre[static_cast<size_t>(s) * D + d] = 0.0f;
    }
  }
  __syncthreads();
  for (int j = 0; j < n_units; ++j) {
    const InjectUnitPOD<MAX_STREAMS>& u = units[j];
    const float dpe = s_dp[j];
    if (dpe == 0.0f) {
      continue;  // 零注入（κ→0 整体恒等基线）
    }
    const float* v = dir_table + static_cast<size_t>(u.dir_slot) * static_cast<size_t>(dir_stride);
    for (int s = 0; s < S; ++s) {
      const float coef = u.write_weight[s] * dpe;
      for (int d = tid; d < D; d += BLOCK) {
        s_pre[static_cast<size_t>(s) * D + d] += coef * v[d];
      }
    }
  }
  __syncthreads();

  // ---- Step 8（一）：‖H‖_F / ‖ΔH_pre‖_F（堆叠口径，逐流平方和后开方）----
  float h2 = 0.0f;
  float pre2 = 0.0f;
  for (int s = 0; s < S; ++s) {
    for (int d = tid; d < D; d += BLOCK) {
      const float h = h_base[static_cast<size_t>(s) * D + d];
      const float p = s_pre[static_cast<size_t>(s) * D + d];
      h2 += h * h;
      pre2 += p * p;
    }
  }
  const float sum_h2 = block_sum<BLOCK>(h2, s_red);
  const float sum_pre2 = block_sum<BLOCK>(pre2, s_red);

  if (tid == 0) {
    const float norm_h = __fsqrt_rn(sum_h2);
    const float norm_pre = __fsqrt_rn(sum_pre2);
    // s = min(1, ε‖H‖_F / ‖ΔH_pre‖_F) ∈ (0,1]；‖ΔH_pre‖_F = 0 → s = 1（未缩放）
    float s_scale = 1.0f;
    if (norm_pre > 0.0f && norm_h > 0.0f) {
      s_scale = min_one((epsilon * norm_h) / norm_pre);
    }
    // s ∈ (0,1] 是 uint 位序 atomicMin 的前提（s=0 / NaN / 负 直接违约）
    assert(s_scale > 0.0f && s_scale <= 1.0f);

    s_scal[0] = s_scale;
    s_scal[1] = norm_h;

    // §4.1 / §5.4.1 Step 8：每 (layer,token) **1 次必做 atomicMin**
    // + **仅 s<1 时 1 次条件 atomicAdd**（只计首次 ε 缩放比 s，不含收尾 λ）
    if (eps_min_bits != nullptr) {
      atomicMin(eps_min_bits, __float_as_uint(s_scale));
    }
    if (s_scale < 1.0f && eps_trigger_count != nullptr) {
      atomicAdd(eps_trigger_count, 1u);
    }
  }
  __syncthreads();
  const float s_scale = s_scal[0];
  const float norm_h = s_scal[1];

  // ---- Step 8（二）：X = s·ΔH_pre，⟨X,A⟩_F 逐流求和 → δ = max(⟨X,A⟩_F − τ, 0) ----
  float xa = 0.0f;
  for (int s = 0; s < S; ++s) {
    for (int d = tid; d < D; d += BLOCK) {
      const size_t i = static_cast<size_t>(s) * D + d;
      const float x = s_scale * s_pre[i];
      s_pre[i] = x;
      xa += x * assistant_axis[d];  // ⟨X_s, â_ℓ⟩
    }
  }
  const float proj = block_sum<BLOCK>(xa, s_red);  // ⟨X,A⟩_F = Σ_s ⟨X_s, â_ℓ⟩
  if (tid == 0) {
    const float q = proj - tau;
    s_scal[2] = (q > 0.0f) ? q : 0.0f;  // 单一全局轴总投影 capping（τ=0 时正 q 仍触发）
  }
  __syncthreads();
  const float delta = s_scal[2];

  // ---- Step 8（三）：Y_s = X_s − δ·ω̃_s·â_ℓ，‖Y‖_F → λ = min(1, ε‖H‖_F/‖Y‖_F) ----
  float y2 = 0.0f;
  for (int s = 0; s < S; ++s) {
    const float w_s = omega_layer[s];  // 层级 ω̃_s（CPU 编译期算好，kernel 只读）
    for (int d = tid; d < D; d += BLOCK) {
      const size_t i = static_cast<size_t>(s) * D + d;
      const float y = s_pre[i] - (delta * w_s) * assistant_axis[d];
      s_pre[i] = y;
      y2 += y * y;
    }
  }
  const float sum_y2 = block_sum<BLOCK>(y2, s_red);
  if (tid == 0) {
    const float norm_y = __fsqrt_rn(sum_y2);
    float lam = 1.0f;
    if (norm_y > 0.0f && norm_h > 0.0f) {
      lam = min_one((epsilon * norm_h) / norm_y);
    }
    s_scal[3] = lam;  // 收尾 ε 投影：无条件兜底 A10（‖ΔH_final‖_F = λ‖Y‖_F ≤ ε‖H‖_F）
  }
  __syncthreads();
  const float lam = s_scal[3];

  // ---- Step 9：h' = h + λ·Y_s 逐流写回 ----
  for (int s = 0; s < S; ++s) {
    const size_t base = static_cast<size_t>(s) * D;
    for (int d = tid; d < D; d += BLOCK) {
      R[(t * static_cast<long long>(S) + s) * static_cast<long long>(D) + d] +=
          lam * s_pre[base + d];
    }
  }
}

// ---------------------------------------------------------------------------
// host 侧包装：cudaMalloc / H2D / 启动 / D2H / 回收
// ---------------------------------------------------------------------------

/// 单层单次 `apply()` 的 host 包装（对应 §5.4 `SteerTable::apply` 的一次调用）。
///
/// @param R_host              `[T][n_streams][hidden]` 残差流堆叠（就地更新，回写 host）
/// @param gates_host          路径 A 的 read gate `[T][n_streams][hidden]`（可空：全 path B 层）
/// @param dir_table_host      方向表 `[max_dirs][dir_stride]`（dir_slot → v̂_j）
/// @param audit_host          [out] `[T][MAX_UNITS]` AuditSlot（可空）
/// @param eps_min_bits_io     [in/out] 归约标量起始值（每轮 set_spec 重置为
///                            `kEpsMinBitsOne`；传 nullptr 则内部按 1.0 初始化且不回写）
/// @param eps_trigger_count_io [in/out] 同上（起始值 0）
/// @return 0 成功；>0 为 cudaError 码（-1 为参数校验失败）
template <int MAX_STREAMS, int MAX_UNITS, int BLOCK>
int steer_apply_launcher(float* R_host,
                         long long T,
                         int n_streams,
                         int hidden,
                         const float* gates_host,
                         int layer,
                         const InjectUnitPOD<MAX_STREAMS>* units_host,
                         int n_units,
                         const float* assistant_axis_host,
                         const float* omega_layer_host,
                         float tau,
                         float epsilon,
                         const float* dir_table_host,
                         int dir_stride,
                         AuditSlot* audit_host,
                         unsigned int* eps_min_bits_io,
                         unsigned int* eps_trigger_count_io,
                         cudaStream_t stream = 0) {
  if (R_host == nullptr || T <= 0 || n_streams < 1 || n_streams > MAX_STREAMS || hidden < 1 ||
      n_units < 0 || n_units > MAX_UNITS || units_host == nullptr ||
      assistant_axis_host == nullptr || omega_layer_host == nullptr || dir_stride < hidden) {
    return -1;
  }
  if (n_units == 0) {
    return 0;  // 本层无 unit：Step 7/8 不在该层执行（kernel 永不读 U_ℓ=0 行）
  }
  if (dir_table_host == nullptr) {
    return -1;
  }

  const size_t elems = static_cast<size_t>(T) * n_streams * hidden;
  const size_t r_bytes = elems * sizeof(float);
  const size_t gate_bytes = gates_host != nullptr ? r_bytes : 0;
  const size_t unit_bytes = static_cast<size_t>(n_units) * sizeof(InjectUnitPOD<MAX_STREAMS>);
  const size_t axis_bytes = static_cast<size_t>(hidden) * sizeof(float);
  const size_t omega_bytes = static_cast<size_t>(n_streams) * sizeof(float);
  const size_t audit_bytes = static_cast<size_t>(T) * MAX_UNITS * sizeof(AuditSlot);

  // 方向表按本轮实际用到的最大 dir_slot 截断（不拷整张表）
  int max_slot = -1;
  for (int j = 0; j < n_units; ++j) {
    if (units_host[j].dir_slot > max_slot) {
      max_slot = units_host[j].dir_slot;
    }
  }
  const size_t dir_bytes = static_cast<size_t>(max_slot + 1) * static_cast<size_t>(dir_stride) *
                           sizeof(float);
  const size_t shared_floats =
      static_cast<size_t>(n_streams) * hidden + hidden + MAX_UNITS + 4 + BLOCK;

  float* d_R = nullptr;
  float* d_gates = nullptr;
  InjectUnitPOD<MAX_STREAMS>* d_units = nullptr;
  float* d_axis = nullptr;
  float* d_omega = nullptr;
  float* d_dirs = nullptr;
  float* d_audit = nullptr;
  unsigned int* d_eps = nullptr;  // [0]=eps_min_bits [1]=eps_trigger_count

  int status = 0;
  do {
    if ((status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_R), r_bytes))) != 0) {
      break;
    }
    if (gate_bytes > 0 &&
        (status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_gates), gate_bytes))) !=
            0) {
      break;
    }
    if ((status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_units), unit_bytes))) !=
        0) {
      break;
    }
    if ((status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_axis), axis_bytes))) !=
        0) {
      break;
    }
    if ((status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_omega), omega_bytes))) !=
        0) {
      break;
    }
    if ((status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_dirs), dir_bytes))) !=
        0) {
      break;
    }
    if (audit_host != nullptr &&
        (status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_audit), audit_bytes))) !=
            0) {
      break;
    }
    if ((status = static_cast<int>(cudaMalloc(reinterpret_cast<void**>(&d_eps),
                                              2 * sizeof(unsigned int)))) != 0) {
      break;
    }

    if ((status = static_cast<int>(cudaMemcpyAsync(d_R, R_host, r_bytes,
                                                   cudaMemcpyHostToDevice, stream))) != 0) {
      break;
    }
    if (gate_bytes > 0 &&
        (status = static_cast<int>(cudaMemcpyAsync(d_gates, gates_host, gate_bytes,
                                                   cudaMemcpyHostToDevice, stream))) != 0) {
      break;
    }
    if ((status = static_cast<int>(cudaMemcpyAsync(d_units, units_host, unit_bytes,
                                                   cudaMemcpyHostToDevice, stream))) != 0) {
      break;
    }
    if ((status = static_cast<int>(cudaMemcpyAsync(d_axis, assistant_axis_host, axis_bytes,
                                                   cudaMemcpyHostToDevice, stream))) != 0) {
      break;
    }
    if ((status = static_cast<int>(cudaMemcpyAsync(d_omega, omega_layer_host, omega_bytes,
                                                   cudaMemcpyHostToDevice, stream))) != 0) {
      break;
    }
    if ((status = static_cast<int>(cudaMemcpyAsync(d_dirs, dir_table_host, dir_bytes,
                                                   cudaMemcpyHostToDevice, stream))) != 0) {
      break;
    }

    // 归约标量：起始值由调用方给（每轮 set_spec 重置为 kEpsMinBitsOne / 0）
    const unsigned int init_pair[2] = {
        eps_min_bits_io != nullptr ? *eps_min_bits_io : kEpsMinBitsOne,
        eps_trigger_count_io != nullptr ? *eps_trigger_count_io : 0u};
    if ((status = static_cast<int>(cudaMemcpyAsync(d_eps, init_pair, sizeof(init_pair),
                                                   cudaMemcpyHostToDevice, stream))) != 0) {
      break;
    }

    const dim3 grid(static_cast<unsigned int>(T));
    const dim3 block(static_cast<unsigned int>(BLOCK));
    const size_t shared_bytes = shared_floats * sizeof(float);
    steer_apply_kernel<MAX_STREAMS, MAX_UNITS, BLOCK><<<grid, block, shared_bytes, stream>>>(
        d_R, T, n_streams, hidden, d_gates, layer, d_units, n_units, d_axis, d_omega, tau, epsilon,
        d_dirs, dir_stride, d_audit, d_eps, d_eps + 1);
    if ((status = static_cast<int>(cudaGetLastError())) != 0) break;

    if ((status = static_cast<int>(cudaMemcpyAsync(R_host, d_R, r_bytes,
                                                   cudaMemcpyDeviceToHost, stream))) != 0) {
      break;
    }
    if (audit_host != nullptr &&
        (status = static_cast<int>(cudaMemcpyAsync(audit_host, d_audit, audit_bytes,
                                                   cudaMemcpyDeviceToHost, stream))) != 0) {
      break;
    }
    unsigned int out_pair[2] = {0u, 0u};
    if ((status = static_cast<int>(cudaMemcpyAsync(out_pair, d_eps, sizeof(out_pair),
                                                   cudaMemcpyDeviceToHost, stream))) != 0) {
      break;
    }
    if ((status = static_cast<int>(cudaStreamSynchronize(stream))) != 0) break;
    if (eps_min_bits_io != nullptr) *eps_min_bits_io = out_pair[0];
    if (eps_trigger_count_io != nullptr) *eps_trigger_count_io = out_pair[1];
  } while (false);

  cudaFree(d_R);
  cudaFree(d_gates);
  cudaFree(d_units);
  cudaFree(d_axis);
  cudaFree(d_omega);
  cudaFree(d_dirs);
  cudaFree(d_audit);
  cudaFree(d_eps);
  return status;
}

/// `SteeringSpecView` 重载：按**全局 layer 直接索引**三张 `[num_layers]` 全表
/// （`assistant_axis[layer]` / `omega_tilde_layer[layer]` / `tau_layer[layer]`），
/// **不做 layer_local 偏移**（卡1 layer 47 不越界，A14 / A17）。
/// `spec.enabled == false` → 唯一权威开关短路，kernel 不启动（恒等）。
template <int MAX_STREAMS, int MAX_UNITS, int BLOCK>
int steer_apply_launcher(const SteeringSpecView<MAX_STREAMS>& spec,
                         float* R_host,
                         long long T,
                         const float* gates_host,
                         int layer,
                         const float* dir_table_host,
                         int dir_stride,
                         AuditSlot* audit_host,
                         unsigned int* eps_min_bits_io,
                         unsigned int* eps_trigger_count_io,
                         cudaStream_t stream = 0) {
  if (!spec.enabled) {
    return 0;  // 无 unit 级开关：整体不启动，与未加载向量逐 bit 一致
  }
  if (spec.units == nullptr || spec.n_units == 0 || layer < 0 || layer >= spec.num_layers) {
    return -1;
  }
  const float* axis_layer =
      spec.assistant_axis + static_cast<size_t>(layer) * static_cast<size_t>(spec.hidden);
  const float* omega_layer =
      spec.omega_tilde_layer + static_cast<size_t>(layer) * static_cast<size_t>(spec.n_streams);
  const float tau = spec.tau_layer[layer];
  const int group = spec.units[0].layer_group;  // = group_resolved（同层唯一）
  if (group < 0 || group > 1) {
    return -1;
  }
  return steer_apply_launcher<MAX_STREAMS, MAX_UNITS, BLOCK>(
      R_host, T, spec.n_streams, spec.hidden, gates_host, layer, spec.units,
      static_cast<int>(spec.n_units), axis_layer, omega_layer, tau, spec.epsilon[group],
      dir_table_host, dir_stride, audit_host, eps_min_bits_io, eps_trigger_count_io, stream);
}

// ---------------------------------------------------------------------------
// 两卡归约合并（§10.5 / §5.4.1 Step 8：t4 post-write）
// ---------------------------------------------------------------------------

/// `epsilon_scale_factor = min(卡0, 卡1)`（未缩放 = 1.0，禁止只读单卡）；
/// `epsilon_scale_triggered_count = 卡0 + 卡1`。只计**首次 ε 缩放比 s**，不含收尾 λ。
///
/// 用比较取 min（不用 fminf），与标量核保持同一数值风格。
/// @return 0 成功；-1 表示输入不在 (0,1] / 计数为负，输出回退为 1.0 / 0。
inline int reduce_merge_two_devices(float f0,
                                    unsigned int c0,
                                    float f1,
                                    unsigned int c1,
                                    float* factor,
                                    unsigned int* count) {
  const float m = (f0 < f1) ? f0 : f1;
  const bool ok = (m > 0.0f) && (m <= 1.0f);
  if (factor != nullptr) {
    *factor = ok ? m : 1.0f;
  }
  if (count != nullptr) {
    *count = c0 + c1;
  }
  return ok ? 0 : -1;
}

// ---------------------------------------------------------------------------
// 显式实例化：单流（qwen3.6）与四流（qwen4）两档都参与编译（容量上界取 8 / 256）
// ---------------------------------------------------------------------------

template int steer_apply_launcher<1, 8, 256>(float*, long long, int, int, const float*, int,
                                             const InjectUnitPOD<1>*, int, const float*,
                                             const float*, float, float, const float*, int,
                                             AuditSlot*, unsigned int*, unsigned int*,
                                             cudaStream_t);
template int steer_apply_launcher<4, 8, 256>(float*, long long, int, int, const float*, int,
                                             const InjectUnitPOD<4>*, int, const float*,
                                             const float*, float, float, const float*, int,
                                             AuditSlot*, unsigned int*, unsigned int*,
                                             cudaStream_t);

}  // namespace cx_steer
