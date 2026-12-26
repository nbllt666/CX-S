// build/seal4/kv_seal4_lossless_test.cpp - standalone C++/CUDA test for q36_seal4_lossless (T2).
//
// Not wired into CMake (T4 registers the engine source list). Compile in WSL with nvcc:
//   nvcc -std=c++17 -O2 -arch=sm_86 -I vendor/strata/engine/include \
//        build/seal4/kv_seal4_lossless_test.cpp vendor/strata/engine/src/qwen35/q36_seal4_lossless.cu \
//        -o build/seal4/kv_seal4_lossless_test
//
// Reads the vector suite exported by build/seal4/test_kvseal.py (cases.tsv + *.bin), cross-checks CPU and CUDA
// encode/decode against the Python reference pages (bit-exact), runs error-path injectors, writes C++-encoded
// pages to --out for independent Python verification, and writes a deterministic JSON result to --json.
#include "strata/kernels/kv_seal4_lossless.hpp"

#include <cuda_runtime.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

using namespace strata::kernels;

namespace {

struct TestCase {
    std::string name;
    int n_cells = 16;
    int layer = 0;
    int kv = 0;
    uint32_t token_start = 0;
    bool force_raw = false;
    std::string input_file;
    std::string page_file;
};

struct CaseResult {
    std::string name;
    int n_cells = 0;
    int layer = 0;
    int kv = 0;
    uint32_t token_start = 0;
    bool force_raw = false;
    size_t input_values = 0;
    size_t expected_page_bytes = 0;
    size_t expected_n_esc = 0;
    bool expected_raw = false;
    bool cpu_encode_equal = false;
    bool gpu_encode_equal = false;
    bool cpu_decode_equal = false;
    bool gpu_decode_equal = false;
    bool header_fields_equal = false;
    size_t gpu_written = 0;
    std::string gpu_encode_status = "not_run";
    std::string gpu_decode_status = "not_run";
    bool pass = false;
};

struct ErrTest {
    std::string name;
    bool pass = false;
    std::string expect;
    std::string actual;
};

}  // namespace

namespace {

std::vector<uint8_t> read_file(const std::string& path, bool* ok) {
    std::ifstream f(path, std::ios::binary);
    if (!f) {
        if (ok != nullptr) *ok = false;
        return {};
    }
    std::vector<uint8_t> data((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
    if (ok != nullptr) *ok = true;
    return data;
}

bool write_file(const std::string& path, const uint8_t* data, size_t len) {
    std::ofstream f(path, std::ios::binary | std::ios::trunc);
    if (!f) return false;
    if (len > 0) f.write(reinterpret_cast<const char*>(data), static_cast<std::streamsize>(len));
    return static_cast<bool>(f);
}

std::vector<std::string> split_tabs(const std::string& line) {
    std::vector<std::string> out;
    std::string cur;
    for (char c : line) {
        if (c == '\t') {
            out.push_back(cur);
            cur.clear();
        } else if (c != '\r' && c != '\n') {
            cur.push_back(c);
        }
    }
    out.push_back(cur);
    return out;
}

std::string st_name(kv_seal4_status s) { return std::string(kv_seal4_status_name(s)); }

bool load_vectors(const std::string& dir, std::vector<TestCase>* cases, std::string* err) {
    const std::string path = dir + "/cases.tsv";
    std::ifstream f(path);
    if (!f) {
        *err = "cannot open " + path;
        return false;
    }
    std::string line;
    int lineno = 0;
    while (std::getline(f, line)) {
        ++lineno;
        if (line.empty() || line[0] == '#') continue;
        std::vector<std::string> cols = split_tabs(line);
        if (cols.size() != 8) {
            *err = "cases.tsv line " + std::to_string(lineno) + " has " + std::to_string(cols.size()) + " columns (expect 8)";
            return false;
        }
        TestCase c;
        c.name = cols[0];
        c.n_cells = std::atoi(cols[1].c_str());
        c.layer = std::atoi(cols[2].c_str());
        c.kv = std::atoi(cols[3].c_str());
        c.token_start = static_cast<uint32_t>(std::strtoul(cols[4].c_str(), nullptr, 10));
        c.force_raw = (std::atoi(cols[5].c_str()) != 0);
        c.input_file = cols[6];
        c.page_file = cols[7];
        cases->push_back(c);
    }
    return true;
}

std::string cuda_version_string() {
    int rt = 0;
    int drv = 0;
    cudaRuntimeGetVersion(&rt);
    cudaDriverGetVersion(&drv);
    std::ostringstream o;
    o << "runtime " << (rt / 1000) << "." << ((rt % 1000) / 10) << " / driver " << (drv / 1000) << "."
      << ((drv % 1000) / 10);
    return o.str();
}

struct PageMeta {
    bool is_raw = false;
    uint16_t n_esc = 0;
};

PageMeta meta_from_expected(const std::vector<uint8_t>& page) {
    PageMeta m;
    if (page.size() >= KV_SEAL4_HEADER_BYTES) {
        m.is_raw = (page[5] & KV_SEAL4_FLAG_RAW) != 0;
        m.n_esc = static_cast<uint16_t>(page[16] | (static_cast<uint16_t>(page[17]) << 8));
    }
    return m;
}

}  // namespace

int main(int argc, char** argv) {
    std::string vectors_dir = "/mnt/c/CX-S/build/seal4/kvseal_vectors";
    std::string out_dir = "";
    std::string json_path = "";
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--vectors" && i + 1 < argc) {
            vectors_dir = argv[++i];
        } else if (a == "--out" && i + 1 < argc) {
            out_dir = argv[++i];
        } else if (a == "--json" && i + 1 < argc) {
            json_path = argv[++i];
        } else {
            std::cerr << "[ERROR] unknown/incomplete argument: " << a << "\n";
            return 2;
        }
    }
    if (out_dir.empty() || json_path.empty()) {
        std::cerr << "[ERROR] --out and --json are required\n";
        return 2;
    }

    // ---------------- CPU self-tests (table/constants/CRC/billing)
    bool table_contiguous = true;
    for (int i = 0; i < 15; ++i) {
        if (KV_SEAL4_EXP_TABLE[i] != 120 + i) table_contiguous = false;
    }
    const char* crc_msg = "123456789";
    const uint32_t crc_vec = kv_seal4_crc32(crc_msg, 9);
    const bool crc_ok = (crc_vec == 0xCBF43926u) && (kv_seal4_crc32("", 0) == 0u);
    const bool sizes_ok =
        sizeof(kv_seal4_page_header) == 32 &&
        KV_SEAL4_MAIN_STREAM_BYTES == 12288 &&
        KV_SEAL4_RAW_FULL_PAGE_BYTES == 16416 &&
        KV_SEAL4_MAX_PAGE_BYTES == 16416 &&
        KV_SEAL4_COMPRESSED_MAX_PAGE_BYTES == 13344 &&
        kv_seal4_values_count(16) == 8192 &&
        kv_seal4_values_count(0) == 0 &&
        kv_seal4_compressed_payload_bytes(0) == 12288 &&
        kv_seal4_compressed_page_bytes(0) == 12320 &&
        kv_seal4_compressed_payload_bytes(512) == 13312 &&
        kv_seal4_compressed_page_bytes(512) == 13344 &&
        kv_seal4_compressed_page_bytes(1) == 12324 &&
        kv_seal4_raw_page_bytes(16) == 16416 &&
        kv_seal4_raw_page_bytes(5) == 5152 &&
        kv_seal4_bf16_bytes_per_token_part() == 1024.0 &&
        kv_seal4_bf16_bytes_per_token_layer() == 2048.0;
    const bool billing_ok =
        kv_seal4_bytes_per_token(2048u * 130u, 130u) == 2048.0 &&
        kv_seal4_compression_ratio(2048u * 128u, 128u, 2048.0) == 1.0 &&
        kv_seal4_compression_ratio(1024u * 128u, 128u) == 1.0;

    // ---------------- GPU init (CUDA_VISIBLE_DEVICES=1 expected)
    int dev_count = 0;
    cudaError_t ce = cudaGetDeviceCount(&dev_count);
    bool gpu_available = (ce == cudaSuccess && dev_count > 0);
    std::string device_name = "none";
    if (gpu_available) {
        cudaDeviceProp prop{};
        if (cudaGetDeviceProperties(&prop, 0) == cudaSuccess) {
            device_name = prop.name;
            std::cout << "[INFO] CUDA device 0: " << prop.name << " sm_" << prop.major << prop.minor << "\n";
        }
        size_t free_b = 0, total_b = 0;
        if (cudaMemGetInfo(&free_b, &total_b) == cudaSuccess) {
            std::cout << "[INFO] device mem before: free=" << free_b << " total=" << total_b << "\n";
        }
    } else {
        std::cerr << "[ERROR] CUDA device unavailable: " << cudaGetErrorString(ce) << "\n";
    }
    std::cout << "[INFO] CUDA " << cuda_version_string() << " | crc_vector=0x" << std::hex << crc_vec << std::dec
              << " | sizes_ok=" << sizes_ok << " billing_ok=" << billing_ok << "\n";

    // ---------------- vector cases
    std::vector<TestCase> cases;
    std::string load_err;
    if (!load_vectors(vectors_dir, &cases, &load_err)) {
        std::cerr << "[ERROR] " << load_err << "\n";
        return 1;
    }
    std::vector<CaseResult> results;
    bool all_cases_pass = true;
    for (const TestCase& c : cases) {
        CaseResult r;
        r.name = c.name;
        r.n_cells = c.n_cells;
        r.layer = c.layer;
        r.kv = c.kv;
        r.token_start = c.token_start;
        r.force_raw = c.force_raw;
        bool ok_in = false;
        bool ok_pg = false;
        const std::vector<uint8_t> in_bytes = read_file(vectors_dir + "/" + c.input_file, &ok_in);
        const std::vector<uint8_t> exp_page = read_file(vectors_dir + "/" + c.page_file, &ok_pg);
        const size_t n_values = static_cast<size_t>(c.n_cells) * KV_SEAL4_VALUES_PER_CELL;
        if (!ok_in || !ok_pg || in_bytes.size() != n_values * sizeof(uint16_t) || exp_page.empty()) {
            r.pass = false;
            all_cases_pass = false;
            std::cerr << "[ERROR] case " << c.name << ": missing/bad vector files\n";
            results.push_back(r);
            continue;
        }
        std::vector<uint16_t> values(n_values);
        std::memcpy(values.data(), in_bytes.data(), in_bytes.size());
        r.input_values = n_values;
        r.expected_page_bytes = exp_page.size();
        const PageMeta pm = meta_from_expected(exp_page);
        r.expected_n_esc = pm.n_esc;
        r.expected_raw = pm.is_raw;

        // ---- CPU encode
        std::vector<uint8_t> cpu_page(KV_SEAL4_MAX_PAGE_BYTES, 0);
        size_t cpu_written = 0;
        const kv_seal4_status st_cpu_enc =
            kv_seal4_encode_page(values.data(), static_cast<uint16_t>(c.layer), static_cast<uint8_t>(c.kv),
                                 c.token_start, static_cast<uint16_t>(c.n_cells), c.force_raw, cpu_page.data(),
                                 cpu_page.size(), &cpu_written);
        r.cpu_encode_equal = (st_cpu_enc == kv_seal4_status::ok) && (cpu_written == exp_page.size()) &&
                             (std::memcmp(cpu_page.data(), exp_page.data(), exp_page.size()) == 0);

        // ---- CPU decode (expected page)
        std::vector<uint16_t> cpu_decoded(n_values, 0);
        kv_seal4_page_header cpu_hdr{};
        size_t cpu_consumed = 0;
        const kv_seal4_status st_cpu_dec =
            kv_seal4_decode_page(exp_page.data(), exp_page.size(), cpu_decoded.data(), cpu_decoded.size(), &cpu_hdr,
                                 &cpu_consumed);
        r.cpu_decode_equal = (st_cpu_dec == kv_seal4_status::ok) && (cpu_consumed == exp_page.size()) &&
                             (std::memcmp(cpu_decoded.data(), values.data(), in_bytes.size()) == 0);
        r.header_fields_equal = (st_cpu_dec == kv_seal4_status::ok) &&
                                (cpu_hdr.layer == static_cast<uint16_t>(c.layer)) &&
                                (cpu_hdr.kv == static_cast<uint8_t>(c.kv)) &&
                                (cpu_hdr.token_start == c.token_start) &&
                                (cpu_hdr.n_cells == static_cast<uint16_t>(c.n_cells)) &&
                                (cpu_hdr.flags == exp_page[5]) && (cpu_hdr.n_esc == pm.n_esc);

        // ---- CUDA encode
        std::vector<uint8_t> gpu_page(KV_SEAL4_MAX_PAGE_BYTES, 0);
        size_t gpu_written = 0;
        kv_seal4_status st_gpu_enc = kv_seal4_status::cuda_error;
        if (gpu_available) {
            st_gpu_enc = kv_seal4_encode_page_cuda(values.data(), static_cast<uint16_t>(c.layer),
                                                   static_cast<uint8_t>(c.kv), c.token_start,
                                                   static_cast<uint16_t>(c.n_cells), c.force_raw, gpu_page.data(),
                                                   gpu_page.size(), &gpu_written);
        }
        r.gpu_encode_status = st_name(st_gpu_enc);
        r.gpu_written = gpu_written;
        r.gpu_encode_equal = gpu_available && (st_gpu_enc == kv_seal4_status::ok) &&
                             (gpu_written == exp_page.size()) &&
                             (std::memcmp(gpu_page.data(), exp_page.data(), exp_page.size()) == 0);

        // ---- CUDA decode (expected page)
        std::vector<uint16_t> gpu_decoded(n_values, 0);
        kv_seal4_page_header gpu_hdr{};
        size_t gpu_consumed = 0;
        kv_seal4_status st_gpu_dec = kv_seal4_status::cuda_error;
        if (gpu_available) {
            st_gpu_dec = kv_seal4_decode_page_cuda(exp_page.data(), exp_page.size(), gpu_decoded.data(),
                                                   gpu_decoded.size(), &gpu_hdr, &gpu_consumed);
        }
        r.gpu_decode_status = st_name(st_gpu_dec);
        r.gpu_decode_equal = gpu_available && (st_gpu_dec == kv_seal4_status::ok) &&
                             (gpu_consumed == exp_page.size()) &&
                             (std::memcmp(gpu_decoded.data(), values.data(), in_bytes.size()) == 0);

        // ---- independent Python verification artifact: C++ GPU-encoded page
        const bool wrote = write_file(out_dir + "/" + c.name + ".page.bin", gpu_page.data(), gpu_written);
        r.pass = r.cpu_encode_equal && r.cpu_decode_equal && r.header_fields_equal && r.gpu_encode_equal &&
                 r.gpu_decode_equal && wrote;
        if (!r.pass) {
            all_cases_pass = false;
            std::cerr << "[ERROR] case " << c.name << " fail: cpu_enc=" << r.cpu_encode_equal
                      << " cpu_dec=" << r.cpu_decode_equal << " hdr=" << r.header_fields_equal
                      << " gpu_enc=" << r.gpu_encode_equal
                      << " gpu_dec=" << r.gpu_decode_equal << " st_gpu_enc=" << r.gpu_encode_status
                      << " st_gpu_dec=" << r.gpu_decode_status << "\n";
        } else {
            std::cout << "[INFO] case " << c.name << " PASS bytes=" << exp_page.size() << " raw=" << pm.is_raw
                      << " n_esc=" << pm.n_esc << "\n";
        }
        results.push_back(r);
    }

    // ---------------- CPU error-path tests (synthetic pages)
    std::vector<ErrTest> cpu_errs;
    {
        uint16_t base_val = static_cast<uint16_t>((124u << 7) | 0x12u);
        std::vector<uint16_t> vals(KV_SEAL4_N_VALUES, base_val);
        std::vector<uint8_t> page0(KV_SEAL4_MAX_PAGE_BYTES, 0);
        size_t written0 = 0;
        kv_seal4_status st0 = kv_seal4_encode_page(vals.data(), 3, 0, 0, 16, false, page0.data(), page0.size(), &written0);
        page0.resize(written0);
        // one-escape page (for pad / escape-count injectors)
        std::vector<uint16_t> vals1 = vals;
        vals1[0] = 0x0000u;
        std::vector<uint8_t> page1(KV_SEAL4_MAX_PAGE_BYTES, 0);
        size_t written1 = 0;
        kv_seal4_status st1 = kv_seal4_encode_page(vals1.data(), 3, 0, 0, 16, false, page1.data(), page1.size(), &written1);
        page1.resize(written1);
        // raw page
        std::vector<uint8_t> page_raw(KV_SEAL4_MAX_PAGE_BYTES, 0);
        size_t written_raw = 0;
        kv_seal4_status st_raw = kv_seal4_encode_page(vals.data(), 3, 0, 0, 16, true, page_raw.data(), page_raw.size(), &written_raw);
        page_raw.resize(written_raw);

        std::vector<uint16_t> out(KV_SEAL4_N_VALUES, 0);
        auto check = [&](const std::string& name, kv_seal4_status expect, kv_seal4_status actual) {
            ErrTest e;
            e.name = name;
            e.expect = st_name(expect);
            e.actual = st_name(actual);
            e.pass = (expect == actual);
            cpu_errs.push_back(e);
            if (!e.pass) std::cerr << "[ERROR] cpu error test " << name << " expect=" << e.expect << " actual=" << e.actual << "\n";
        };
        auto decode_page_copy = [&](std::vector<uint8_t> p, size_t avail) {
            kv_seal4_page_header h{};
            size_t consumed = 0;
            return kv_seal4_decode_page(p.data(), avail, out.data(), out.size(), &h, &consumed);
        };

        if (st0 == kv_seal4_status::ok && st1 == kv_seal4_status::ok && st_raw == kv_seal4_status::ok) {
            std::vector<uint8_t> p;
            p = page0; p[0] ^= 0x01u; check("bad_magic", kv_seal4_status::bad_magic, decode_page_copy(p, p.size()));
            p = page0; p[4] = 2; check("bad_version", kv_seal4_status::bad_version, decode_page_copy(p, p.size()));
            p = page0; p[5] |= 0x02u; check("bad_flags", kv_seal4_status::bad_flags, decode_page_copy(p, p.size()));
            p = page0; p[9] = 1; check("bad_reserved0", kv_seal4_status::bad_reserved, decode_page_copy(p, p.size()));
            p = page0; p[26] = 1; check("bad_pad", kv_seal4_status::bad_reserved, decode_page_copy(p, p.size()));
            p = page0; p[30] = 1; check("bad_reserved1", kv_seal4_status::bad_reserved, decode_page_copy(p, p.size()));
            p = page0; p[8] = 2; check("bad_kv", kv_seal4_status::bad_header_field, decode_page_copy(p, p.size()));
            p = page0; p[14] = 15; check("bad_n_cells_compressed", kv_seal4_status::bad_header_field, decode_page_copy(p, p.size()));
            p = page0; p[18] = static_cast<uint8_t>(p[18] + 1u); check("payload_len_mismatch", kv_seal4_status::payload_len_mismatch, decode_page_copy(p, p.size()));
            p = page0; p[32] ^= 0x01u; check("crc_mismatch", kv_seal4_status::crc_mismatch, decode_page_copy(p, p.size()));
            check("truncated_header", kv_seal4_status::truncated_page, decode_page_copy(page0, 31));
            check("truncated_payload", kv_seal4_status::truncated_page, decode_page_copy(page0, page0.size() - 1));
            {
                std::vector<uint8_t> p2 = page0; p2.push_back(0);
                check("trailing_bytes", kv_seal4_status::trailing_bytes, decode_page_copy(p2, p2.size()));
            }
            {
                kv_seal4_page_header h{};
                kv_seal4_status st = kv_seal4_decode_page(page0.data(), page0.size(), out.data(), 8191, &h, nullptr);
                check("output_too_small", kv_seal4_status::output_too_small, st);
            }
            // bad padding: page1 has n_esc=1 -> payload has 2 zero padding bytes at end; flip last byte
            p = page1; p.back() ^= 0x01u;
            check("bad_padding", kv_seal4_status::bad_padding, decode_page_copy(p, p.size()));
            // escape count mismatch: page1 has n_esc=1 and payload_len=12292; changing n_esc to 2 keeps payload_len=12292
            {
                std::vector<uint8_t> p2 = page1;
                p2[16] = 2; p2[17] = 0;
                const size_t payload_len = static_cast<size_t>(p2[18]) | (static_cast<size_t>(p2[19]) << 8) |
                                           (static_cast<size_t>(p2[20]) << 16) | (static_cast<size_t>(p2[21]) << 24);
                const uint32_t crc = kv_seal4_crc32(p2.data() + KV_SEAL4_HEADER_BYTES, payload_len);
                p2[22] = static_cast<uint8_t>(crc & 0xFFu);
                p2[23] = static_cast<uint8_t>((crc >> 8) & 0xFFu);
                p2[24] = static_cast<uint8_t>((crc >> 16) & 0xFFu);
                p2[25] = static_cast<uint8_t>((crc >> 24) & 0xFFu);
                check("escape_count_mismatch", kv_seal4_status::escape_count_mismatch, decode_page_copy(p2, p2.size()));
            }
            // raw page with n_esc nonzero -> bad_header_field
            p = page_raw; p[16] = 1; check("raw_with_esc", kv_seal4_status::bad_header_field, decode_page_copy(p, p.size()));
            // reader helper: concatenated pages
            {
                std::vector<uint8_t> cat = page0;
                cat.insert(cat.end(), page1.begin(), page1.end());
                std::vector<uint16_t> out2(KV_SEAL4_N_VALUES, 0);
                kv_seal4_page_header h{};
                size_t consumed = 0;
                kv_seal4_status st = kv_seal4_decode_page_at(cat.data(), cat.size(), 0, out2.data(), out2.size(), &h, &consumed);
                bool ok2 = (st == kv_seal4_status::ok) && (consumed == page0.size()) &&
                           (std::memcmp(out2.data(), vals.data(), vals.size() * 2) == 0);
                if (ok2) {
                    size_t consumed2 = 0;
                    st = kv_seal4_decode_page_at(cat.data(), cat.size(), consumed, out2.data(), out2.size(), &h, &consumed2);
                    ok2 = (st == kv_seal4_status::ok) && (consumed2 == page1.size()) &&
                          (std::memcmp(out2.data(), vals1.data(), vals1.size() * 2) == 0);
                }
                check("decode_page_at_two_pages", kv_seal4_status::ok, ok2 ? kv_seal4_status::ok : kv_seal4_status::out_of_bounds);
                size_t consumed_oob = 0;
                kv_seal4_status st_oob = kv_seal4_decode_page_at(cat.data(), cat.size(), cat.size(), out2.data(), out2.size(), &h, &consumed_oob);
                check("decode_page_at_offset_eof", kv_seal4_status::out_of_bounds, st_oob);
                kv_seal4_status st_near = kv_seal4_decode_page_at(cat.data(), cat.size(), cat.size() - 4, out2.data(), out2.size(), &h, &consumed_oob);
                check("decode_page_at_offset_truncated", kv_seal4_status::truncated_page, st_near);
            }
        } else {
            ErrTest e;
            e.name = "synthetic_setup";
            e.pass = false;
            e.actual = st_name(st0) + "/" + st_name(st1) + "/" + st_name(st_raw);
            cpu_errs.push_back(e);
        }
        // error-path tests for GPU decode on a corrupt page
        std::vector<ErrTest> gpu_errs;
        if (gpu_available && st0 == kv_seal4_status::ok) {
            auto gpu_decode_copy = [&](std::vector<uint8_t> p, size_t avail, size_t out_count) {
                kv_seal4_page_header h{};
                size_t consumed = 0;
                return kv_seal4_decode_page_cuda(p.data(), avail, out.data(), out_count, &h, &consumed);
            };
            {
                ErrTest e; e.name = "gpu_crc_mismatch"; e.expect = "crc_mismatch";
                std::vector<uint8_t> p = page0; p[32] ^= 0x01u;
                e.actual = st_name(gpu_decode_copy(p, p.size(), out.size()));
                e.pass = (e.actual == e.expect); gpu_errs.push_back(e);
            }
            {
                ErrTest e; e.name = "gpu_bad_magic"; e.expect = "bad_magic";
                std::vector<uint8_t> p = page0; p[0] ^= 0x01u;
                e.actual = st_name(gpu_decode_copy(p, p.size(), out.size()));
                e.pass = (e.actual == e.expect); gpu_errs.push_back(e);
            }
            {
                ErrTest e; e.name = "gpu_truncated"; e.expect = "truncated_page";
                e.actual = st_name(gpu_decode_copy(page0, page0.size() - 1, out.size()));
                e.pass = (e.actual == e.expect); gpu_errs.push_back(e);
            }
            {
                ErrTest e; e.name = "gpu_output_too_small"; e.expect = "output_too_small";
                e.actual = st_name(gpu_decode_copy(page0, page0.size(), 8191));
                e.pass = (e.actual == e.expect); gpu_errs.push_back(e);
            }
        }
        bool errs_pass = true;
        for (const ErrTest& e : cpu_errs) errs_pass = errs_pass && e.pass;
        bool gpu_errs_pass = gpu_available;
        for (const ErrTest& e : gpu_errs) gpu_errs_pass = gpu_errs_pass && e.pass;
        if (!gpu_available) gpu_errs_pass = false;

        // ---------------- memory release check / reset
        if (gpu_available) {
            size_t free_b = 0, total_b = 0;
            if (cudaMemGetInfo(&free_b, &total_b) == cudaSuccess) {
                std::cout << "[INFO] device mem after tests (before reset): free=" << free_b << " total=" << total_b << "\n";
            }
            cudaDeviceSynchronize();
            cudaDeviceReset();
        }

        const bool selftests_pass = table_contiguous && crc_ok && sizes_ok && billing_ok;
        const bool all_pass = selftests_pass && gpu_available && all_cases_pass && errs_pass && gpu_errs_pass;

        // ---------------- deterministic JSON result
        std::ostringstream js;
        js << "{\n";
        js << "  \"schema\": \"seal4.kvseal_cuda_result/1\",\n";
        js << "  \"device\": \"" << device_name << "\",\n";
        js << "  \"cuda\": \"" << cuda_version_string() << "\",\n";
        js << "  \"gpu_available\": " << (gpu_available ? "true" : "false") << ",\n";
        js << "  \"selftests\": {\n";
        js << "    \"exp_table_contiguous\": " << (table_contiguous ? "true" : "false") << ",\n";
        js << "    \"crc32_vector_123456789\": " << (crc_ok ? "true" : "false") << ",\n";
        js << "    \"sizes_and_constants\": " << (sizes_ok ? "true" : "false") << ",\n";
        js << "    \"billing\": " << (billing_ok ? "true" : "false") << ",\n";
        js << "    \"all_pass\": " << (selftests_pass ? "true" : "false") << "\n";
        js << "  },\n";
        js << "  \"error_path_tests_cpu\": [\n";
        for (size_t i = 0; i < cpu_errs.size(); ++i) {
            const ErrTest& e = cpu_errs[i];
            js << "    {\"name\": \"" << e.name << "\", \"expect\": \"" << e.expect << "\", \"actual\": \"" << e.actual
               << "\", \"pass\": " << (e.pass ? "true" : "false") << "}" << (i + 1 < cpu_errs.size() ? "," : "") << "\n";
        }
        js << "  ],\n";
        js << "  \"error_path_tests_cuda\": [\n";
        for (size_t i = 0; i < gpu_errs.size(); ++i) {
            const ErrTest& e = gpu_errs[i];
            js << "    {\"name\": \"" << e.name << "\", \"expect\": \"" << e.expect << "\", \"actual\": \"" << e.actual
               << "\", \"pass\": " << (e.pass ? "true" : "false") << "}" << (i + 1 < gpu_errs.size() ? "," : "") << "\n";
        }
        js << "  ],\n";
        js << "  \"cases\": [\n";
        for (size_t i = 0; i < results.size(); ++i) {
            const CaseResult& r = results[i];
            js << "    {\"name\": \"" << r.name << "\", \"n_cells\": " << r.n_cells << ", \"layer\": " << r.layer
               << ", \"kv\": " << r.kv << ", \"token_start\": " << r.token_start
               << ", \"force_raw\": " << (r.force_raw ? "true" : "false") << ", \"input_values\": " << r.input_values
               << ", \"expected_page_bytes\": " << r.expected_page_bytes << ", \"expected_raw\": "
               << (r.expected_raw ? "true" : "false") << ", \"expected_n_esc\": " << r.expected_n_esc
               << ", \"cpu_encode_equal\": " << (r.cpu_encode_equal ? "true" : "false")
               << ", \"gpu_encode_equal\": " << (r.gpu_encode_equal ? "true" : "false")
               << ", \"cpu_decode_equal\": " << (r.cpu_decode_equal ? "true" : "false")
               << ", \"gpu_decode_equal\": " << (r.gpu_decode_equal ? "true" : "false")
               << ", \"gpu_written\": " << r.gpu_written << ", \"gpu_encode_status\": \"" << r.gpu_encode_status
               << "\", \"gpu_decode_status\": \"" << r.gpu_decode_status << "\", \"pass\": "
               << (r.pass ? "true" : "false") << "}" << (i + 1 < results.size() ? "," : "") << "\n";
        }
        js << "  ],\n";
        js << "  \"summary\": {\n";
        js << "    \"n_cases\": " << results.size() << ",\n";
        size_t n_pass_cases = 0;
        for (const CaseResult& r : results) n_pass_cases += r.pass ? 1u : 0u;
        js << "    \"n_cases_pass\": " << n_pass_cases << ",\n";
        js << "    \"n_cpu_error_tests\": " << cpu_errs.size() << ",\n";
        js << "    \"n_cuda_error_tests\": " << gpu_errs.size() << ",\n";
        js << "    \"cpu_error_tests_pass\": " << (errs_pass ? "true" : "false") << ",\n";
        js << "    \"cuda_error_tests_pass\": " << (gpu_errs_pass ? "true" : "false") << ",\n";
        js << "    \"all_case_encode_decode_equal\": " << ((all_cases_pass && !results.empty()) ? "true" : "false") << ",\n";
        js << "    \"all_pass\": " << (all_pass ? "true" : "false") << "\n";
        js << "  }\n";
        js << "}\n";

        const std::string json_text = js.str();
        if (!write_file(json_path, reinterpret_cast<const uint8_t*>(json_text.data()), json_text.size())) {
            std::cerr << "[ERROR] cannot write " << json_path << "\n";
            return 1;
        }
        std::cout << "[INFO] result json -> " << json_path << "\n";
        std::cout << (all_pass ? "SEAL4_KVSEAL_LOSSLESS_TEST_PASS" : "SEAL4_KVSEAL_LOSSLESS_TEST_FAIL")
                  << " cases=" << n_pass_cases << "/" << results.size() << " cpu_errs=" << errs_pass
                  << " cuda_errs=" << gpu_errs_pass << "\n";
        return all_pass ? 0 : 1;
    }
}
