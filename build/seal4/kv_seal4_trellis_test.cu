// build/seal4/kv_seal4_trellis_test.cu - standalone T3 CUDA/C++ test for SealKV K4V4 trellis kernels.
//
// Not wired into CMake. Built by build/seal4/run_sealkv_cuda.sh with WSL nvcc:
//   nvcc -std=c++17 -O2 -arch=sm_86 --fmad=false -I vendor/strata/engine/include \
//        build/seal4/kv_seal4_trellis_test.cu vendor/strata/engine/src/qwen35/q36_seal4_trellis.cu \
//        -o build/seal4/kv_seal4_trellis_test
// Runs on GPU1 via CUDA_VISIBLE_DEVICES=1.
//   * Host checks: frame params / sealed block counts / frame plan / frame bytes / block bytes /
//     header pack+unpack / codebook file load.
//   * GPU checks: encode + decode per vector case (build/seal4/cuda_vectors/cases.txt), encode determinism,
//     and error paths (fp16 overflow -> input_range_error, bad scale -> input_range_error, invalid args ->
//     invalid_argument).
//   * Per-case outputs written to --out-dir: <name>_codes.bin, <name>_scale.bin (u16 fp16 bits),
//     <name>_mean.bin (u16), <name>_dec.bin (u16 fp16 bits, token-major [n_tokens][n_kv_heads][256]).
//     build/seal4/sealkv_cuda_compare.py compares these against build/seal4/sealkv_ref.py.

#include "strata/kernels/kv_seal4_trellis.hpp"

#include <cuda_fp16.h>
#include <cuda_runtime.h>

#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

using namespace strata::kernels;

namespace {

int g_fails = 0;
int g_checks = 0;

void check(bool cond, const std::string& msg) {
    ++g_checks;
    if (!cond) {
        ++g_fails;
        std::printf("[ERROR] CHECK FAILED: %s\n", msg.c_str());
    }
}

bool read_file(const std::string& path, void* dst, size_t nbytes) {
    std::ifstream f(path, std::ios::binary);
    if (!f) return false;
    f.read(reinterpret_cast<char*>(dst), (std::streamsize) nbytes);
    if (!f) return false;
    return (size_t) f.gcount() == nbytes;
}

bool write_file(const std::string& path, const void* src, size_t nbytes) {
    std::ofstream f(path, std::ios::binary);
    if (!f) return false;
    f.write(reinterpret_cast<const char*>(src), (std::streamsize) nbytes);
    return f.good();
}

uint64_t fnv1a64(const void* data, size_t n) {
    const uint8_t* p = reinterpret_cast<const uint8_t*>(data);
    uint64_t h = 1469598103934665603ull;
    for (size_t i = 0; i < n; ++i) {
        h ^= (uint64_t) p[i];
        h *= 1099511628211ull;
    }
    return h;
}

struct CaseSpec {
    std::string name;
    std::string file;
    int n_tokens;
    int n_kv_heads;
};

bool parse_cases(const std::string& path, std::vector<CaseSpec>* out) {
    std::ifstream f(path);
    if (!f) return false;
    std::string line;
    while (std::getline(f, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream ss(line);
        CaseSpec c;
        if (ss >> c.name >> c.file >> c.n_tokens >> c.n_kv_heads) out->push_back(c);
    }
    return true;
}

void host_tests(const std::string& table_path, std::vector<float>* host_table) {
    const char* reason = nullptr;
    check(kv_seal4_tr_validate_frame(16, 256, 128, 192, &reason) == kv_seal4_tr_status::ok, "defaults valid");
    check(kv_seal4_tr_validate_frame(16, 256, 128, 128, &reason) == kv_seal4_tr_status::invalid_argument,
          "reject delta==B");
    check(kv_seal4_tr_validate_frame(16, 256, 128, 300, &reason) == kv_seal4_tr_status::invalid_argument,
          "reject delta>W");
    check(kv_seal4_tr_validate_frame(16, 256, 20, 192, &reason) == kv_seal4_tr_status::invalid_argument,
          "reject B%32!=0");
    check(kv_seal4_tr_validate_frame(16, 256, 300, 192, &reason) == kv_seal4_tr_status::invalid_argument,
          "reject B>256");
    check(kv_seal4_tr_validate_frame(70, 256, 128, 192, &reason) == kv_seal4_tr_status::invalid_argument,
          "reject P>64");
    check(kv_seal4_tr_validate_frame(64, 64, 32, 48, &reason) == kv_seal4_tr_status::invalid_argument,
          "reject P>=W");
    check(kv_seal4_tr_validate_frame(16, 128, 64, 192, &reason) == kv_seal4_tr_status::invalid_argument,
          "reject delta>W(b64)");

    check(kv_seal4_tr_sealed_block_count(0, 16, 128, 192) == 0, "k(T=0)=0");
    check(kv_seal4_tr_sealed_block_count(1, 16, 128, 192) == 0, "k(T=1)=0");
    check(kv_seal4_tr_sealed_block_count(128, 16, 128, 192) == 0, "k(128)=0");
    check(kv_seal4_tr_sealed_block_count(335, 16, 128, 192) == 0, "k(335)=0");
    check(kv_seal4_tr_sealed_block_count(336, 16, 128, 192) == 1, "k(336)=1");
    check(kv_seal4_tr_sealed_block_count(337, 16, 128, 192) == 1, "k(337)=1");
    check(kv_seal4_tr_sealed_block_count(463, 16, 128, 192) == 1, "k(463)=1");
    check(kv_seal4_tr_sealed_block_count(464, 16, 128, 192) == 2, "k(464)=2");
    check(kv_seal4_tr_sealed_block_count(465, 16, 128, 192) == 2, "k(465)=2");
    check(kv_seal4_tr_sealed_block_count(591, 16, 128, 192) == 2, "k(591)=2");
    check(kv_seal4_tr_sealed_block_count(592, 16, 128, 192) == 3, "k(592)=3");

    kv_seal4_tr_frame_plan p{};
    check(kv_seal4_tr_frame_plan_make(337, 16, 256, 128, 192, &p) == kv_seal4_tr_status::ok, "plan T=337 ok");
    check(p.sealed_blocks == 1 && p.sealed_token_start == 16 && p.sealed_token_end == 144 &&
              p.tail_tokens == 193 && p.raw_tokens == 209 && p.sealed_tokens == 128 && p.first_seal_T == 336,
          "plan T=337 fields");
    check(std::fabs(p.sealed_fraction - 128.0 / 337.0) < 1e-15, "plan T=337 fraction");
    check(kv_seal4_tr_frame_plan_make(200, 16, 256, 128, 192, &p) == kv_seal4_tr_status::ok, "plan T=200 ok");
    check(p.sealed_blocks == 0 && p.sealed_token_start == -1 && p.sealed_token_end == 16 && p.tail_tokens == 184 &&
              p.raw_tokens == 200 && p.sealed_fraction == 0.0,
          "plan T=200 fields");
    check(kv_seal4_tr_frame_plan_make(1, 16, 256, 128, 192, &p) == kv_seal4_tr_status::ok, "plan T=1 ok");
    check(p.sealed_blocks == 0 && p.sealed_token_end == 1 && p.tail_tokens == 0 && p.raw_tokens == 1,
          "plan T=1 fields");
    check(kv_seal4_tr_frame_plan_make(0, 16, 256, 128, 192, &p) == kv_seal4_tr_status::invalid_argument,
          "plan T=0 rejected");
    check(kv_seal4_tr_frame_plan_make(337, 16, 256, 128, 128, &p) == kv_seal4_tr_status::invalid_argument,
          "plan bad delta rejected");

    kv_seal4_tr_block_bytes bb = kv_seal4_tr_block_bytes_for(128, 2, 256);
    check(bb.codes == 32768 && bb.block_mean == 1024 && bb.per_token_scale == 512 && bb.header == 16 &&
              bb.total == 34320,
          "block_bytes B=128 HKV=2 HD=256 == 34320");

    kv_seal4_tr_frame_bytes fb{};
    check(kv_seal4_tr_frame_bytes_make(150, 16, 256, 128, 192, 2, 256, &fb) == kv_seal4_tr_status::ok,
          "frame_bytes T=150 ok");
    check(fb.sealed_blocks == 0 && fb.raw_bytes == 150 * 2048 && fb.total_bytes == 150 * 2048 &&
              std::fabs(fb.bytes_per_token - 2048.0) < 1e-9 && std::fabs(fb.compression_ratio - 1.0) < 1e-12,
          "frame_bytes T=150 raw only ratio 1.0");
    check(kv_seal4_tr_frame_bytes_make(337, 16, 256, 128, 192, 2, 256, &fb) == kv_seal4_tr_status::ok,
          "frame_bytes T=337 ok");
    const double bpt337 = 496672.0 / 337.0;
    check(fb.sealed_blocks == 1 && fb.total_bytes == 496672 &&
              std::fabs(fb.bytes_per_token - bpt337) < 1e-9 &&
              std::fabs(fb.compression_ratio - 2048.0 / bpt337) < 1e-9 &&
              std::fabs(fb.steady_state_bytes_per_token - 536.25) < 1e-9,
          "frame_bytes T=337 total/bpt/ratio/steady");
    check(kv_seal4_tr_frame_bytes_make(355, 16, 256, 128, 192, 2, 256, &fb) == kv_seal4_tr_status::ok,
          "frame_bytes T=355 ok");
    check(fb.total_bytes == 533536 && std::fabs(fb.compression_ratio - 1.3626821807713068) < 1e-9,
          "frame_bytes T=355 ratio");
    check(std::fabs(2048.0 / 536.25 - 3.819114219114219) < 1e-9, "steady ratio 3.819114");
    check(kv_seal4_tr_frame_bytes_make(355, 16, 256, 128, 300, 2, 256, &fb) == kv_seal4_tr_status::invalid_argument,
          "frame_bytes rejects delta>W");

    // header pack / unpack
    kv_seal4_tr_block_header h{};
    h.magic = KV_SEAL4_TR_MAGIC;
    h.version = KV_SEAL4_TR_VERSION;
    h.flags = KV_SEAL4_TR_FLAG_KV;
    h.layer = 15;
    h.block_idx = 7;
    h.token_start = 912;
    h.n_tokens = 128;
    uint8_t hb[16] = {0};
    check(kv_seal4_tr_pack_header(&h, hb) == kv_seal4_tr_status::ok, "pack_header ok");
    check(hb[0] == 0x53 && hb[1] == 0x34 && hb[2] == 1 && hb[3] == 1 && hb[4] == 15 && hb[5] == 0 && hb[6] == 7 &&
              hb[9] == 0 && hb[10] == (912 & 0xFF) && hb[11] == ((912 >> 8) & 0xFF) && hb[14] == 128 &&
              hb[15] == 0,
          "pack_header little-endian bytes");
    kv_seal4_tr_block_header h2{};
    check(kv_seal4_tr_unpack_header(hb, &h2) == kv_seal4_tr_status::ok, "unpack_header ok");
    check(h2.magic == h.magic && h2.version == h.version && h2.flags == h.flags && h2.layer == h.layer &&
              h2.block_idx == h.block_idx && h2.token_start == h.token_start && h2.n_tokens == h.n_tokens,
          "header pack/unpack roundtrip");
    uint8_t bad[16];
    std::memcpy(bad, hb, 16);
    bad[0] ^= 0xFF;
    check(kv_seal4_tr_unpack_header(bad, &h2) == kv_seal4_tr_status::invalid_argument, "unpack bad magic");
    std::memcpy(bad, hb, 16);
    bad[2] = 9;
    check(kv_seal4_tr_unpack_header(bad, &h2) == kv_seal4_tr_status::invalid_argument, "unpack bad version");
    std::memcpy(bad, hb, 16);
    bad[3] = 0x02;
    check(kv_seal4_tr_unpack_header(bad, &h2) == kv_seal4_tr_status::invalid_argument, "unpack reserved flags");
    std::memcpy(bad, hb, 16);
    bad[14] = 0;
    bad[15] = 0;
    check(kv_seal4_tr_unpack_header(bad, &h2) == kv_seal4_tr_status::invalid_argument, "unpack n_tokens=0");

    // codebook file load
    host_table->assign(KV_SEAL4_TR_TABLE_SIZE, 0.0f);
    check(kv_seal4_tr_load_table_file(table_path.c_str(), host_table->data()) == kv_seal4_tr_status::ok,
          "load_table_file ok (" + table_path + ")");
    float tmin = 1e30f, tmax = -1e30f;
    double tsum = 0.0;
    bool tfin = true;
    for (float v : *host_table) {
        if (!std::isfinite(v)) tfin = false;
        if (v < tmin) tmin = v;
        if (v > tmax) tmax = v;
        tsum += (double) v;
    }
    check(tfin, "table entries finite");
    std::printf("[INFO] table stats n=%d min=%.8f max=%.8f sum=%.8f\n", (int) host_table->size(), tmin, tmax, tsum);
    check(kv_seal4_tr_load_table_file("/nonexistent/table.bin", host_table->data()) == kv_seal4_tr_status::io_error,
          "missing table -> io_error");
}

struct GpuStats {
    int cases_ok = 0;
    int cases_fail = 0;
};

GpuStats gpu_tests(const std::string& table_path, const std::string& cases_path, const std::string& out_dir,
                   const std::vector<float>& host_table) {
    GpuStats stats;
    int dev_count = 0;
    cudaError_t e = cudaGetDeviceCount(&dev_count);
    check(e == cudaSuccess && dev_count > 0, "cudaGetDeviceCount");
    if (dev_count <= 0) return stats;
    cudaDeviceProp prop{};
    cudaGetDeviceProperties(&prop, 0);
    int rt = 0;
    cudaRuntimeGetVersion(&rt);
    std::printf("[INFO] cuda device=%s cc=%d.%d mem=%.2fGiB runtime=%d\n", prop.name, prop.major, prop.minor,
                (double) prop.totalGlobalMem / (1024.0 * 1024.0 * 1024.0), rt);

    float* d_table = nullptr;
    check(cudaMalloc(&d_table, KV_SEAL4_TR_TABLE_SIZE * sizeof(float)) == cudaSuccess, "cudaMalloc d_table");
    check(kv_seal4_tr_upload_table(host_table.data(), d_table, nullptr) == kv_seal4_tr_status::ok,
          "upload_table ok");
    cudaDeviceSynchronize();

    std::vector<CaseSpec> cases;
    if (!cases_path.empty()) {
        check(parse_cases(cases_path, &cases), "parse cases file " + cases_path);
    }
    std::printf("[INFO] gpu cases=%d\n", (int) cases.size());

    for (const CaseSpec& c : cases) {
        const int n_tokens = c.n_tokens;
        const int n_kv_heads = c.n_kv_heads;
        const int hd = KV_SEAL4_TR_HEAD_DIM;
        const size_t n_rows = (size_t) n_tokens * (size_t) n_kv_heads;
        const size_t in_bytes = n_rows * hd * sizeof(uint16_t);
        const size_t codes_bytes = n_rows * (hd / 2);
        const size_t scale_bytes = n_rows * sizeof(uint16_t);
        const size_t mean_bytes = (size_t) n_kv_heads * hd * sizeof(uint16_t);
        const size_t dec_bytes = n_rows * hd * sizeof(uint16_t);

        std::vector<uint16_t> h_in(n_rows * hd, 0);
        bool ok = read_file(c.file, h_in.data(), in_bytes);
        check(ok, "read input " + c.file);
        if (!ok) {
            ++stats.cases_fail;
            continue;
        }
        uint16_t* d_in = nullptr;
        uint8_t* d_codes = nullptr;
        uint16_t* d_scale = nullptr;
        uint16_t* d_mean = nullptr;
        uint16_t* d_dec = nullptr;
        void* ws_e_mem = nullptr;
        void* ws_d_mem = nullptr;
        const size_t wb_e = kv_seal4_tr_encode_workspace_bytes(n_tokens, n_kv_heads, hd);
        const size_t wb_d = kv_seal4_tr_decode_workspace_bytes(n_tokens, n_kv_heads, hd);
        cudaMalloc(&d_in, in_bytes);
        cudaMalloc(&d_codes, codes_bytes);
        cudaMalloc(&d_scale, scale_bytes);
        cudaMalloc(&d_mean, mean_bytes);
        cudaMalloc(&d_dec, dec_bytes);
        cudaMalloc(&ws_e_mem, wb_e);
        cudaMalloc(&ws_d_mem, wb_d);
        cudaMemcpy(d_in, h_in.data(), in_bytes, cudaMemcpyHostToDevice);

        kv_seal4_tr_encode_workspace ws_e{};
        kv_seal4_tr_decode_workspace ws_d{};
        check(kv_seal4_tr_encode_workspace_init(&ws_e, ws_e_mem, wb_e, n_tokens, n_kv_heads, hd) ==
                  kv_seal4_tr_status::ok,
              "encode ws init " + c.name);
        check(kv_seal4_tr_decode_workspace_init(&ws_d, ws_d_mem, wb_d, n_tokens, n_kv_heads, hd) ==
                  kv_seal4_tr_status::ok,
              "decode ws init " + c.name);

        auto t0 = std::chrono::high_resolution_clock::now();
        kv_seal4_tr_status st_enc = kv_seal4_tr_encode_block_cuda(d_in, n_tokens, n_kv_heads, hd, d_table,
                                                                  d_codes, d_scale, d_mean, &ws_e, nullptr);
        auto t1 = std::chrono::high_resolution_clock::now();
        std::vector<uint8_t> h_codes(codes_bytes);
        std::vector<uint16_t> h_scale(n_rows);
        std::vector<uint16_t> h_mean((size_t) n_kv_heads * hd);
        cudaMemcpy(h_codes.data(), d_codes, codes_bytes, cudaMemcpyDeviceToHost);
        cudaMemcpy(h_scale.data(), d_scale, scale_bytes, cudaMemcpyDeviceToHost);
        cudaMemcpy(h_mean.data(), d_mean, mean_bytes, cudaMemcpyDeviceToHost);
        // encode determinism: second run must produce identical codes/scale/mean
        std::vector<uint16_t> h_in2 = h_in;
        (void) h_in2;
        kv_seal4_tr_status st_enc2 = kv_seal4_tr_encode_block_cuda(d_in, n_tokens, n_kv_heads, hd, d_table,
                                                                   d_codes, d_scale, d_mean, &ws_e, nullptr);
        std::vector<uint8_t> h_codes2(codes_bytes);
        std::vector<uint16_t> h_scale2(n_rows);
        std::vector<uint16_t> h_mean2((size_t) n_kv_heads * hd);
        cudaMemcpy(h_codes2.data(), d_codes, codes_bytes, cudaMemcpyDeviceToHost);
        cudaMemcpy(h_scale2.data(), d_scale, scale_bytes, cudaMemcpyDeviceToHost);
        cudaMemcpy(h_mean2.data(), d_mean, mean_bytes, cudaMemcpyDeviceToHost);
        const bool deterministic = (st_enc == st_enc2) && (h_codes == h_codes2) && (h_scale == h_scale2) &&
                                   (h_mean == h_mean2);

        auto t2 = std::chrono::high_resolution_clock::now();
        kv_seal4_tr_status st_dec = kv_seal4_tr_decode_block_cuda(d_codes, d_scale, d_mean, n_tokens, n_kv_heads,
                                                                  hd, d_table, d_dec, &ws_d, nullptr);
        auto t3 = std::chrono::high_resolution_clock::now();
        std::vector<uint16_t> h_dec(n_rows * hd);
        cudaMemcpy(h_dec.data(), d_dec, dec_bytes, cudaMemcpyDeviceToHost);

        double enc_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
        double dec_ms = std::chrono::duration<double, std::milli>(t3 - t2).count();
        int nonfinite = 0;
        float dmin = 1e30f, dmax = -1e30f;
        for (uint16_t b : h_dec) {
            const float v = __half2float(__ushort_as_half(b));
            if (!std::isfinite(v)) ++nonfinite;
            if (v < dmin) dmin = v;
            if (v > dmax) dmax = v;
        }
        const bool status_ok = (st_enc == kv_seal4_tr_status::ok) && (st_dec == kv_seal4_tr_status::ok);
        check(status_ok, "encode/decode status ok: " + c.name);
        check(deterministic, "encode determinism: " + c.name);
        check(nonfinite == 0, "decoded fp16 finite: " + c.name);

        // write outputs
        write_file(out_dir + "/" + c.name + "_codes.bin", h_codes.data(), codes_bytes);
        write_file(out_dir + "/" + c.name + "_scale.bin", h_scale.data(), scale_bytes);
        write_file(out_dir + "/" + c.name + "_mean.bin", h_mean.data(), mean_bytes);
        write_file(out_dir + "/" + c.name + "_dec.bin", h_dec.data(), dec_bytes);
        std::printf("[INFO] case=%s n_tokens=%d n_kv_heads=%d st_enc=%d st_dec=%d deterministic=%d "
                    "enc_ms=%.3f dec_ms=%.3f codes_fnv=0x%016llx scale_fnv=0x%016llx mean_fnv=0x%016llx "
                    "dec_fnv=0x%016llx dec_range=[%.5f,%.5f] nonfinite=%d\n",
                    c.name.c_str(), n_tokens, n_kv_heads, (int) st_enc, (int) st_dec, (int) deterministic, enc_ms,
                    dec_ms, (unsigned long long) fnv1a64(h_codes.data(), codes_bytes),
                    (unsigned long long) fnv1a64(h_scale.data(), scale_bytes),
                    (unsigned long long) fnv1a64(h_mean.data(), mean_bytes),
                    (unsigned long long) fnv1a64(h_dec.data(), dec_bytes), dmin, dmax, nonfinite);
        if (status_ok && deterministic && nonfinite == 0) {
            ++stats.cases_ok;
        } else {
            ++stats.cases_fail;
        }
        cudaFree(d_in);
        cudaFree(d_codes);
        cudaFree(d_scale);
        cudaFree(d_mean);
        cudaFree(d_dec);
        cudaFree(ws_e_mem);
        cudaFree(ws_d_mem);
    }

    // ---- error-path tests ----
    {
        const int n_tokens = 4, nkv = 2, hd = KV_SEAL4_TR_HEAD_DIM;
        const size_t n_rows = (size_t) n_tokens * nkv;
        const size_t in_bytes = n_rows * hd * sizeof(uint16_t);
        const size_t codes_bytes = n_rows * (hd / 2);
        const size_t scale_bytes = n_rows * sizeof(uint16_t);
        const size_t mean_bytes = (size_t) nkv * hd * sizeof(uint16_t);
        const size_t dec_bytes = n_rows * hd * sizeof(uint16_t);
        std::vector<uint16_t> h_ov(n_rows * hd, __half_as_ushort(__float2half_rn(60000.0f)));
        std::vector<uint16_t> h_zero_mean(nkv * hd, 0);
        std::vector<uint8_t> h_zero_codes(codes_bytes, 0);
        std::vector<uint16_t> h_inf_scale(n_rows, 0x7C00u);  // +inf fp16
        uint16_t* d_in = nullptr;
        uint8_t* d_codes = nullptr;
        uint16_t* d_scale = nullptr;
        uint16_t* d_mean = nullptr;
        uint16_t* d_dec = nullptr;
        void* ws_e_mem = nullptr;
        void* ws_d_mem = nullptr;
        const size_t wb_e = kv_seal4_tr_encode_workspace_bytes(n_tokens, nkv, hd);
        const size_t wb_d = kv_seal4_tr_decode_workspace_bytes(n_tokens, nkv, hd);
        cudaMalloc(&d_in, in_bytes);
        cudaMalloc(&d_codes, codes_bytes);
        cudaMalloc(&d_scale, scale_bytes);
        cudaMalloc(&d_mean, mean_bytes);
        cudaMalloc(&d_dec, dec_bytes);
        cudaMalloc(&ws_e_mem, wb_e);
        cudaMalloc(&ws_d_mem, wb_d);
        kv_seal4_tr_encode_workspace ws_e{};
        kv_seal4_tr_decode_workspace ws_d{};
        check(kv_seal4_tr_encode_workspace_init(&ws_e, ws_e_mem, wb_e, n_tokens, nkv, hd) == kv_seal4_tr_status::ok,
              "err-ws encode init");
        check(kv_seal4_tr_decode_workspace_init(&ws_d, ws_d_mem, wb_d, n_tokens, nkv, hd) == kv_seal4_tr_status::ok,
              "err-ws decode init");
        check(kv_seal4_tr_encode_workspace_init(&ws_e, ws_e_mem, wb_e - 1, n_tokens, nkv, hd) ==
                  kv_seal4_tr_status::invalid_argument,
              "workspace too small rejected");

        // fp16 overflow on encode (constant 60000 -> RHT DC=960000 -> mean overflows fp16)
        cudaMemcpy(d_in, h_ov.data(), in_bytes, cudaMemcpyHostToDevice);
        kv_seal4_tr_status st = kv_seal4_tr_encode_block_cuda(d_in, n_tokens, nkv, hd, d_table, d_codes, d_scale,
                                                              d_mean, &ws_e, nullptr);
        check(st == kv_seal4_tr_status::input_range_error, "encode fp16 overflow -> input_range_error");
        std::printf("[INFO] error_path encode_overflow status=%d (expect %d)\n", (int) st,
                    (int) kv_seal4_tr_status::input_range_error);

        // invalid args
        st = kv_seal4_tr_encode_block_cuda(d_in, n_tokens, nkv, 128, d_table, d_codes, d_scale, d_mean, &ws_e,
                                           nullptr);
        check(st == kv_seal4_tr_status::invalid_argument, "encode head_dim!=256 -> invalid_argument");
        st = kv_seal4_tr_encode_block_cuda(d_in, n_tokens + 1, nkv, hd, d_table, d_codes, d_scale, d_mean, &ws_e,
                                           nullptr);
        check(st == kv_seal4_tr_status::invalid_argument, "encode ws mismatch -> invalid_argument");
        st = kv_seal4_tr_encode_block_cuda(nullptr, n_tokens, nkv, hd, d_table, d_codes, d_scale, d_mean, &ws_e,
                                           nullptr);
        check(st == kv_seal4_tr_status::invalid_argument, "encode null input -> invalid_argument");

        // decode invalid scale (+inf fp16) -> input_range_error
        cudaMemcpy(d_codes, h_zero_codes.data(), codes_bytes, cudaMemcpyHostToDevice);
        cudaMemcpy(d_scale, h_inf_scale.data(), scale_bytes, cudaMemcpyHostToDevice);
        cudaMemcpy(d_mean, h_zero_mean.data(), mean_bytes, cudaMemcpyHostToDevice);
        st = kv_seal4_tr_decode_block_cuda(d_codes, d_scale, d_mean, n_tokens, nkv, hd, d_table, d_dec, &ws_d,
                                           nullptr);
        check(st == kv_seal4_tr_status::input_range_error, "decode inf scale -> input_range_error");
        std::printf("[INFO] error_path decode_inf_scale status=%d (expect %d)\n", (int) st,
                    (int) kv_seal4_tr_status::input_range_error);
        st = kv_seal4_tr_decode_block_cuda(d_codes, d_scale, d_mean, n_tokens, nkv, 128, d_table, d_dec, &ws_d,
                                           nullptr);
        check(st == kv_seal4_tr_status::invalid_argument, "decode head_dim!=256 -> invalid_argument");
        cudaFree(d_in);
        cudaFree(d_codes);
        cudaFree(d_scale);
        cudaFree(d_mean);
        cudaFree(d_dec);
        cudaFree(ws_e_mem);
        cudaFree(ws_d_mem);
    }

    cudaFree(d_table);
    cudaDeviceSynchronize();
    return stats;
}

}  // namespace

int main(int argc, char** argv) {
    std::string table_path;
    std::string cases_path;
    std::string out_dir;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--table" && i + 1 < argc) {
            table_path = argv[++i];
        } else if (a == "--cases" && i + 1 < argc) {
            cases_path = argv[++i];
        } else if (a == "--out-dir" && i + 1 < argc) {
            out_dir = argv[++i];
        } else {
            std::printf("[ERROR] unknown argument: %s\n", a.c_str());
            return 2;
        }
    }
    if (table_path.empty()) {
        std::printf("[ERROR] --table is required\n");
        return 2;
    }
    std::printf("[INFO] kv_seal4_trellis_test start (header=%zu bytes, states=%d, table=%d, head_dim=%d)\n",
                KV_SEAL4_TR_HEADER_BYTES, KV_SEAL4_TR_STATES, KV_SEAL4_TR_TABLE_SIZE, KV_SEAL4_TR_HEAD_DIM);
    std::vector<float> host_table;
    host_tests(table_path, &host_table);
    GpuStats gs = gpu_tests(table_path, cases_path, out_dir, host_table);
    const bool all_pass = (g_fails == 0);
    std::printf("[INFO] SUMMARY checks=%d fails=%d cases_ok=%d cases_fail=%d all_pass=%d\n", g_checks, g_fails,
                gs.cases_ok, gs.cases_fail, (int) all_pass);
    return all_pass ? 0 : 1;
}
