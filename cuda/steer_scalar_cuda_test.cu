// CX-S 动机注入 · A19 host/device 函数级对拍 harness（`steer_scalar_cuda_test`）。
//
// 契约来源：上游文档 v3.18 §5.5.1（A19 ①②④）——**同一份冻结样本 + 同一组 7 个入参**
// 喂给 `compose_step()` 的 **device / host 两个编译产物**，验
// `p_pre / p_tgt / Δp_eff / hit_lo / hit_hi` 全五输出**逐 bit 一致**
// （含 clamp_lo=−INF / clamp_hi=+INF / g=1 / p_dev 越安全界 等边界样本）。
//
// 本 harness 不加载引擎权重、不跑 forward、不读写 GDN/QSA state；样本表是**确定性冻结**
// 的（无 RNG），因此每次运行的 golden 内容完全相同，可安全重跑。
//
// 输出：
//   - 全部通过 → 打印 `SCALAR_PARITY_PASS n=<N>`，退出码 0；
//   - 任一失败 → 打印 `SCALAR_PARITY_FAIL case=<i> field=<f> host=<bits> dev=<bits>`，
//     退出码 1；
//   - 同时把样本 + host 输出按 `{case, inputs, p_pre_bits, ...}` 写入
//     `tests/fixtures/scalar_golden.json`（无第三方 JSON 库，手工打印；float 一律写
//     IEEE-754 binary32 位模式十六进制串，±INF 无损）。
#include <cmath>
#include <cstdio>
#include <cstring>
#include <limits>
#include <string>
#include <vector>

#include <sys/stat.h>
#include <sys/types.h>

#include <cuda_runtime.h>

#include "cx_steer/scalar_step.hpp"

namespace {

const float kInf = std::numeric_limits<float>::infinity();

/// 确定性冻结样本：7 个入参即 `compose_step()` 的完整形参表。
struct ScalarCase {
  const char* tag;
  float p_dev;
  float p_bar;
  float inv_sigma;
  float alpha_abs;
  float g;
  float clamp_lo;
  float clamp_hi;
};

/// 五输出（host / device 各一份）。
struct CaseResult {
  float p_pre;
  float p_tgt;
  float dp_eff;
  unsigned char hit_lo;
  unsigned char hit_hi;
};

// 覆盖矩阵（≥24 例）：普通 / ±INF 单侧 / g=1 / p_dev=p̄ / p_dev 越安全界 /
// clamp_lo=−INF / clamp_hi=+INF / alpha_abs 大值 / 负数 / 极小 inv_sigma。
const ScalarCase kCases[] = {
    {"g=1 且 p_dev=p_bar（add 侧唯一贡献），双侧 ±INF",
     0.30f, 0.3f, 2.0f, 0.05f, 1.0f, -kInf, kInf},
    {"g>1 放大档 neg_finite：clamp_lo 有限 / clamp_hi=+INF",
     0.42f, 0.3f, 2.0f, 0.05f, 1.8f, -1.2f, kInf},
    {"g<1 阻尼档 pos_finite：clamp_lo=−INF / clamp_hi 有限",
     0.25f, 0.3f, 2.0f, 0.05f, 0.5f, -kInf, 1.8f},
    {"both 双侧有限窄区间（0.29, 0.31）", 0.30f, 0.3f, 2.0f, 0.05f, 1.0f, 0.29f, 0.31f},
    {"负 p_bar + 负 alpha_abs", 9.87f, -1.25f, 0.75f, -0.013f, 2.5f, -2.0f, 2.0f},
    {"p_dev 越上安全界（被 Step 4 拽回 p̄+3σ）", 5.00f, 0.3f, 2.0f, 0.05f, 1.5f, -kInf, 1.8f},
    {"p_dev 越下安全界（被 Step 4 拽回 p̄−3σ）", -5.00f, 0.3f, 2.0f, 0.05f, 0.7f, -1.2f, kInf},
    {"alpha_abs 大正值（Δp 主导）", 0.30f, 0.3f, 2.0f, 1234.5f, 1.0f, -kInf, kInf},
    {"alpha_abs 大负值（Δp 主导、方向相反）", 0.30f, 0.3f, 2.0f, -987.25f, 3.0f, -kInf, kInf},
    {"极小 inv_sigma：安全界极宽，p_dev 在界内", 0.30f, 0.3f, 1e-4f, 0.05f, 1.2f, -kInf, kInf},
    {"极小 inv_sigma + p_dev 远越上安全界", 1.0e6f, 0.3f, 1e-4f, 0.05f, 1.2f, -kInf, kInf},
    {"极小 inv_sigma + p_dev 远越下安全界", -1.0e6f, 0.3f, 1e-4f, 0.05f, 1.2f, -kInf, kInf},
    {"全零输入（κ→0 整体恒等基线）", 0.0f, 0.0f, 1.0f, 0.0f, 1.0f, -kInf, kInf},
    {"clamp_lo=clamp_hi=p_bar（both 退化单点）", 0.30f, 0.3f, 2.0f, 0.0f, 1.0f, 0.3f, 0.3f},
    {"极大量级 1e30（同号相消）", 1e30f, -1e30f, 3.0f, 1e30f, 5.0f, -kInf, kInf},
    {"极大量级 1e30（反向相消）", -1e30f, 1e30f, 3.0f, -1e30f, 0.25f, -kInf, kInf},
    {"p_dev=+INF（安全界上沿钳住，不产生 NaN）", kInf, 0.3f, 2.0f, 0.05f, 1.0f, -kInf, kInf},
    {"p_dev=−INF（安全界下沿钳住，不产生 NaN）", -kInf, 0.3f, 2.0f, 0.05f, 1.0f, -kInf, kInf},
    {"clamp_hi 低于 p_pre → hit_hi（上侧饱和）", 0.30f, 0.3f, 2.0f, 0.05f, 1.0f, -kInf, 0.1f},
    {"clamp_lo 高于 p_pre → hit_lo（下侧饱和）", 0.30f, 0.3f, 2.0f, 0.05f, 1.0f, 0.9f, kInf},
    {"inv_sigma=0.5（中等 σ）", 2.0f, 0.5f, 0.5f, 0.1f, 1.9f, -kInf, kInf},
    {"大 inv_sigma=100（小 σ，安全界收窄）", 0.1f, 0.1f, 100.0f, 0.001f, 1.05f, -kInf, kInf},
    {"极窄 both 区间（相邻 float）", 0.30f, 0.3f, 2.0f, 0.05f, 1.0f, 0.30000001f, 0.3000001f},
    {"负零 p_dev（±0 位模式独立）", -0.0f, 0.0f, 2.0f, 0.0f, 1.0f, -kInf, kInf},
    {"g=0（g<1 极值档，阻尼拉满）", 0.30f, 0.3f, 2.0f, 0.05f, 0.0f, -kInf, kInf},
    {"微小量级 1e-30（次正规附近）", 1e-30f, 1e-30f, 1e-6f, 1e-30f, 1.0f, -kInf, kInf},
};

/// 逐例 1 线程：一个 block 承载一个样本（`grid = N`、`block = 1`）。
__global__ void scalar_case_kernel(const float* in, float* out, unsigned char* hits) {
  const int i = static_cast<int>(blockIdx.x);
  const float* c = in + static_cast<size_t>(i) * 7;
  float p_pre = 0.0f;
  float p_tgt = 0.0f;
  float dp_eff = 0.0f;
  bool hit_lo = false;
  bool hit_hi = false;
  cx_steer::compose_step(c[0], c[1], c[2], c[3], c[4], c[5], c[6], &p_pre, &p_tgt, &dp_eff,
                         &hit_lo, &hit_hi);
  out[static_cast<size_t>(i) * 3 + 0] = p_pre;
  out[static_cast<size_t>(i) * 3 + 1] = p_tgt;
  out[static_cast<size_t>(i) * 3 + 2] = dp_eff;
  hits[static_cast<size_t>(i) * 2 + 0] = hit_lo ? static_cast<unsigned char>(1)
                                                 : static_cast<unsigned char>(0);
  hits[static_cast<size_t>(i) * 2 + 1] = hit_hi ? static_cast<unsigned char>(1)
                                                 : static_cast<unsigned char>(0);
}

/// IEEE-754 binary32 位模式（`0x%08x`），用于 golden 与失败信息。
std::string f32_hex(float x) {
  unsigned int bits = 0;
  std::memcpy(&bits, &x, sizeof(bits));
  char buf[16];
  std::snprintf(buf, sizeof(buf), "0x%08x", bits);
  return std::string(buf);
}

std::string u8_hex(unsigned char b) {
  char buf[8];
  std::snprintf(buf, sizeof(buf), "0x%02x", static_cast<unsigned>(b));
  return std::string(buf);
}

bool same_bytes(const void* a, const void* b, size_t n) { return std::memcmp(a, b, n) == 0; }

bool write_golden(const char* path, const ScalarCase* cases, const CaseResult* host, int n) {
  ::mkdir("tests/fixtures", 0777);  // 已存在返回 EEXIST，忽略；再按 path 兜底建目录
  std::string p(path);
  const size_t slash = p.find_last_of('/');
  if (slash != std::string::npos && slash > 0) {
    ::mkdir(p.substr(0, slash).c_str(), 0777);
  }

  std::FILE* f = std::fopen(path, "w");
  if (f == nullptr) {
    return false;
  }
  std::fprintf(f, "{\n");
  std::fprintf(f, "  \"generator\": \"cuda/steer_scalar_cuda_test.cu\",\n");
  std::fprintf(f,
               "  \"contract\": \"cx_steer::compose_step(p_dev, p_bar, inv_sigma, alpha_abs, g, "
               "clamp_lo, clamp_hi) -> p_pre/p_tgt/dp_eff/hit_lo/hit_hi\",\n");
  std::fprintf(f,
               "  \"note\": \"inputs / *_bits 均为 IEEE-754 binary32 位模式十六进制串（可无损表达 "
               "±INF）；host 输出由同一份 scalar_step.hpp 的 host 编译产物产出，"
               "Python 侧按 cx_steer.scalar.compose_step 复算对拍。\",\n");
  std::fprintf(f, "  \"n_cases\": %d,\n", n);
  std::fprintf(f, "  \"cases\": [\n");
  for (int i = 0; i < n; ++i) {
    const ScalarCase& c = cases[i];
    const CaseResult& r = host[i];
    std::fprintf(f, "    {\n");
    std::fprintf(f, "      \"case\": %d,\n", i);
    std::fprintf(f, "      \"tag\": \"%s\",\n", c.tag);
    std::fprintf(f, "      \"inputs\": {\n");
    std::fprintf(f, "        \"p_dev\": \"%s\",\n", f32_hex(c.p_dev).c_str());
    std::fprintf(f, "        \"p_bar\": \"%s\",\n", f32_hex(c.p_bar).c_str());
    std::fprintf(f, "        \"inv_sigma\": \"%s\",\n", f32_hex(c.inv_sigma).c_str());
    std::fprintf(f, "        \"alpha_abs\": \"%s\",\n", f32_hex(c.alpha_abs).c_str());
    std::fprintf(f, "        \"g\": \"%s\",\n", f32_hex(c.g).c_str());
    std::fprintf(f, "        \"clamp_lo\": \"%s\",\n", f32_hex(c.clamp_lo).c_str());
    std::fprintf(f, "        \"clamp_hi\": \"%s\"\n", f32_hex(c.clamp_hi).c_str());
    std::fprintf(f, "      },\n");
    std::fprintf(f, "      \"p_pre_bits\": \"%s\",\n", f32_hex(r.p_pre).c_str());
    std::fprintf(f, "      \"p_tgt_bits\": \"%s\",\n", f32_hex(r.p_tgt).c_str());
    std::fprintf(f, "      \"dp_eff_bits\": \"%s\",\n", f32_hex(r.dp_eff).c_str());
    std::fprintf(f, "      \"hit_lo\": %u,\n", static_cast<unsigned>(r.hit_lo));
    std::fprintf(f, "      \"hit_hi\": %u\n", static_cast<unsigned>(r.hit_hi));
    std::fprintf(f, "    }%s\n", (i + 1 < n) ? "," : "");
  }
  std::fprintf(f, "  ]\n");
  std::fprintf(f, "}\n");
  std::fclose(f);
  return true;
}

}  // namespace

int main(int argc, char** argv) {
  const char* golden_path = (argc > 1) ? argv[1] : "tests/fixtures/scalar_golden.json";
  const int n = static_cast<int>(sizeof(kCases) / sizeof(kCases[0]));

  std::vector<float> in(static_cast<size_t>(n) * 7);
  std::vector<CaseResult> host(static_cast<size_t>(n));
  for (int i = 0; i < n; ++i) {
    const ScalarCase& c = kCases[i];
    in[static_cast<size_t>(i) * 7 + 0] = c.p_dev;
    in[static_cast<size_t>(i) * 7 + 1] = c.p_bar;
    in[static_cast<size_t>(i) * 7 + 2] = c.inv_sigma;
    in[static_cast<size_t>(i) * 7 + 3] = c.alpha_abs;
    in[static_cast<size_t>(i) * 7 + 4] = c.g;
    in[static_cast<size_t>(i) * 7 + 5] = c.clamp_lo;
    in[static_cast<size_t>(i) * 7 + 6] = c.clamp_hi;

    bool hit_lo = false;
    bool hit_hi = false;
    cx_steer::compose_step(c.p_dev, c.p_bar, c.inv_sigma, c.alpha_abs, c.g, c.clamp_lo, c.clamp_hi,
                           &host[i].p_pre, &host[i].p_tgt, &host[i].dp_eff, &hit_lo, &hit_hi);
    host[i].hit_lo = hit_lo ? 1u : 0u;
    host[i].hit_hi = hit_hi ? 1u : 0u;
  }

  float* d_in = nullptr;
  float* d_out = nullptr;
  unsigned char* d_hits = nullptr;
  std::vector<float> dev_out(static_cast<size_t>(n) * 3);
  std::vector<unsigned char> dev_hits(static_cast<size_t>(n) * 2);

  cudaError_t err = cudaMalloc(reinterpret_cast<void**>(&d_in), in.size() * sizeof(float));
  if (err == cudaSuccess) {
    err = cudaMalloc(reinterpret_cast<void**>(&d_out), dev_out.size() * sizeof(float));
  }
  if (err == cudaSuccess) {
    err = cudaMalloc(reinterpret_cast<void**>(&d_hits), dev_hits.size() * sizeof(unsigned char));
  }
  if (err != cudaSuccess) {
    std::fprintf(stderr, "CUDA_ERROR cudaMalloc: %s\n", cudaGetErrorString(err));
    return 1;
  }
  cudaMemcpy(d_in, in.data(), in.size() * sizeof(float), cudaMemcpyHostToDevice);
  scalar_case_kernel<<<n, 1>>>(d_in, d_out, d_hits);
  err = cudaDeviceSynchronize();
  if (err != cudaSuccess) {
    std::fprintf(stderr, "CUDA_ERROR scalar_case_kernel: %s\n", cudaGetErrorString(err));
    cudaFree(d_in);
    cudaFree(d_out);
    cudaFree(d_hits);
    return 1;
  }
  cudaMemcpy(dev_out.data(), d_out, dev_out.size() * sizeof(float), cudaMemcpyDeviceToHost);
  cudaMemcpy(dev_hits.data(), d_hits, dev_hits.size() * sizeof(unsigned char),
             cudaMemcpyDeviceToHost);
  cudaFree(d_in);
  cudaFree(d_out);
  cudaFree(d_hits);

  int failures = 0;
  for (int i = 0; i < n; ++i) {
    const size_t k = static_cast<size_t>(i);
    const float dev_pre = dev_out[k * 3 + 0];
    const float dev_tgt = dev_out[k * 3 + 1];
    const float dev_eff = dev_out[k * 3 + 2];
    const unsigned char dev_lo = dev_hits[k * 2 + 0];
    const unsigned char dev_hi = dev_hits[k * 2 + 1];

    if (!same_bytes(&host[k].p_pre, &dev_pre, sizeof(float))) {
      std::printf("SCALAR_PARITY_FAIL case=%d field=p_pre host=%s dev=%s\n", i,
                  f32_hex(host[k].p_pre).c_str(), f32_hex(dev_pre).c_str());
      ++failures;
    }
    if (!same_bytes(&host[k].p_tgt, &dev_tgt, sizeof(float))) {
      std::printf("SCALAR_PARITY_FAIL case=%d field=p_tgt host=%s dev=%s\n", i,
                  f32_hex(host[k].p_tgt).c_str(), f32_hex(dev_tgt).c_str());
      ++failures;
    }
    if (!same_bytes(&host[k].dp_eff, &dev_eff, sizeof(float))) {
      std::printf("SCALAR_PARITY_FAIL case=%d field=dp_eff host=%s dev=%s\n", i,
                  f32_hex(host[k].dp_eff).c_str(), f32_hex(dev_eff).c_str());
      ++failures;
    }
    if (!same_bytes(&host[k].hit_lo, &dev_lo, sizeof(unsigned char))) {
      std::printf("SCALAR_PARITY_FAIL case=%d field=hit_lo host=%s dev=%s\n", i,
                  u8_hex(host[k].hit_lo).c_str(), u8_hex(dev_lo).c_str());
      ++failures;
    }
    if (!same_bytes(&host[k].hit_hi, &dev_hi, sizeof(unsigned char))) {
      std::printf("SCALAR_PARITY_FAIL case=%d field=hit_hi host=%s dev=%s\n", i,
                  u8_hex(host[k].hit_hi).c_str(), u8_hex(dev_hi).c_str());
      ++failures;
    }
  }

  if (failures != 0) {
    std::printf("SCALAR_PARITY_FAIL_TOTAL mismatches=%d n=%d\n", failures, n);
    return 1;
  }

  if (!write_golden(golden_path, kCases, host.data(), n)) {
    std::fprintf(stderr, "GOLDEN_WRITE_FAIL path=%s\n", golden_path);
    return 1;
  }
  std::printf("SCALAR_PARITY_PASS n=%d\n", n);
  std::printf("GOLDEN_WRITTEN path=%s n=%d\n", golden_path, n);
  return 0;
}
