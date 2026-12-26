#!/usr/bin/env python3
"""SealKV K4V4 参考实现测试（T3）。

覆盖：码表文件/sha256、FWHT 自逆、Viterbi 与穷举一致、码流往返、块编解码一致性、
块序列化/反序列化与损坏路径、帧状态机（sink/window/sealed 转移）、raw/sealed 语义、
边界用例（零/常数/极小/越界/NaN/维度/T=1）、真实 KV 块样本、复跑确定性、与 metrics 公式一致性。

日志写入 data/reports/seal4/sealkv_test.log（同时打印到 stdout）。
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import sealkv_ref as S  # noqa: E402
import metrics as M  # noqa: E402

LOG_PATH = ROOT / "data" / "reports" / "seal4" / "sealkv_test.log"


class Logger:
    """同时写 stdout 与日志文件。"""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = path.open("w", encoding="utf-8")
        self.t0 = time.time()

    def log(self, level: str, msg: str) -> None:
        line = f"[{datetime.now().strftime('%H:%M:%S')}] [{level}] {msg}"
        print(line)
        self.fh.write(line + "\n")
        self.fh.flush()

    def close(self) -> None:
        self.fh.close()


def _raises(fn, exc=ValueError, msg_sub: str | None = None) -> bool:
    """断言函数抛出指定异常（可检查消息子串）。"""
    try:
        fn()
    except exc as e:
        if msg_sub is not None and msg_sub not in str(e):
            return False
        return True
    except Exception:
        return False
    return False


def main() -> int:
    """执行全部测试，返回进程退出码（0=全过）。"""
    log = Logger(LOG_PATH)
    log.log("INFO", f"test_sealkv start python={sys.version.split()[0]} numpy={np.__version__} log={LOG_PATH}")
    results = []
    table = S.load_table(verify=True)

    def run_case(name: str, fn) -> None:
        t0 = time.time()
        try:
            detail = fn()
            ok = True
        except AssertionError as e:
            detail = f"ASSERT: {e}"
            ok = False
        except Exception as e:  # noqa: BLE001
            detail = f"EXCEPTION: {type(e).__name__}: {e}\n{traceback.format_exc()}"
            ok = False
        dt = time.time() - t0
        results.append({"name": name, "pass": ok, "detail": str(detail), "elapsed_s": round(dt, 3)})
        log.log("INFO" if ok else "ERROR", f"{name} {'PASS' if ok else 'FAIL'} ({dt:.2f}s) {str(detail)[:500]}")

    # ---------------------------------------------------------------- 1 codebook
    def t_codebook() -> str:
        info = S.table_sha256_and_version()
        assert info["table_sha256"] == S.TABLE_SHA256_EXPECTED, f"sha {info['table_sha256']}"
        meta = json.loads(S.TABLE_JSON.read_text(encoding="utf-8"))
        assert meta["L"] == 10 and meta["b"] == 4 and meta["table_size"] == 1024 and meta["n_states"] == 64
        t2 = np.array(meta["table"], dtype=np.float32)
        assert np.array_equal(t2, table), "json table != bin table"
        assert table.shape == (1024,) and np.all(np.isfinite(table))
        assert table.min() < -6.5 and table.max() > 6.5, f"level range {table.min()}..{table.max()}"
        assert len(np.unique(table)) == 1024, "duplicate codebook levels"
        assert meta["construction"]["heldout_eval"]["b_eff"] >= 3.5
        return f"sha256={info['table_sha256'][:16]}.. version={info['version']} range=[{table.min():.3f},{table.max():.3f}] n_unique=1024"

    run_case("codebook_file_and_metadata", t_codebook)

    # ---------------------------------------------------------------- 2 fwht
    def t_fwht() -> str:
        rng = np.random.default_rng(101)
        x = rng.standard_normal((64, 256), dtype=np.float32)
        y = S.fwht256(x)
        xx = S.fwht256(y)
        err = float(np.max(np.abs(xx - x)))
        assert err < 1e-5, f"self-inverse err {err}"
        n0 = np.linalg.norm(x.astype(np.float64), axis=1)
        n1 = np.linalg.norm(y.astype(np.float64), axis=1)
        perr = float(np.max(np.abs(n0 - n1)))
        assert perr < 1e-4, f"norm err {perr}"
        # 已知向量：全 1 -> DC=16（归一化 1/16 * 256）
        c = S.fwht256(np.ones((1, 256), dtype=np.float32))
        assert abs(float(c[0, 0]) - 16.0) < 1e-5 and np.max(np.abs(c[0, 1:])) < 1e-6
        return f"self_inverse_max_err={err:.3e} norm_max_err={perr:.3e} dc_const=16.0"

    run_case("fwht256_self_inverse_orthogonal", t_fwht)

    # ---------------------------------------------------------------- 3 viterbi exhaustive
    def t_viterbi_exhaust() -> str:
        rng = np.random.default_rng(202)
        for D in (1, 2, 3):
            z = rng.standard_normal((4, D), dtype=np.float32)
            idx = S.viterbi_indices(z, table)
            loss = np.sum((z - table[idx]) ** 2, axis=1, dtype=np.float64)
            # 穷举所有 16^D 分支序列（起始状态 0，终止自由）
            best = np.full(z.shape[0], np.inf, dtype=np.float64)
            import itertools
            for seq in itertools.product(range(16), repeat=D):
                state = 0
                level_sum = np.zeros(z.shape[0], dtype=np.float64)
                for d, b in enumerate(seq):
                    i = (state << 4) | b
                    state = i & 63
                    level_sum += (z[:, d].astype(np.float64) - float(table[i])) ** 2
                best = np.minimum(best, level_sum)
            diff = float(np.max(np.abs(best - loss)))
            assert diff < 1e-6, f"D={D} viterbi loss diff {diff}"
            # 解码一致性：由 codes 解码结果 == table[idx]
            if D % 2 == 0:
                codes = S.pack_indices(idx)
                z2 = S.decode_codes(codes, table, D)
                assert np.array_equal(z2, table[idx])
        return "D=1,2,3 exhaustive 16^D match (max loss diff < 1e-6)"

    run_case("viterbi_matches_exhaustive_small_D", t_viterbi_exhaust)

    # ---------------------------------------------------------------- 4 codes / pack / decode
    def t_codes() -> str:
        rng = np.random.default_rng(303)
        z = rng.standard_normal((8, 256), dtype=np.float32)
        idx = S.viterbi_indices(z, table)
        codes = S.pack_indices(idx)
        assert codes.shape == (8, 128) and codes.dtype == np.uint8
        br = S.unpack_branches(codes, 256)
        assert np.array_equal(br.astype(np.uint16), idx & 15)
        z_hat = S.decode_codes(codes, table, 256)
        assert np.array_equal(z_hat, table[idx])
        mse = float(np.mean((z.astype(np.float64) - z_hat.astype(np.float64)) ** 2))
        assert np.isfinite(mse) and mse < 0.05
        return f"pack/unpack roundtrip ok decode==table[idx] exact mse_row={mse:.5f}"

    run_case("codes_pack_unpack_and_decode_exact", t_codes)

    # ---------------------------------------------------------------- 5 block encode/decode + serialize
    def t_block_roundtrip() -> str:
        rng = np.random.default_rng(404)
        x = (rng.standard_normal((128, 2, 256), dtype=np.float32) * 0.5).astype(np.float32)
        enc = S.encode_block(x, table)
        dec = S.decode_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], table)
        assert dec.shape == x.shape and dec.dtype == np.float32 and np.all(np.isfinite(dec))
        assert enc["codes"].shape == (128, 2, 128) and enc["codes"].dtype == np.uint8
        assert enc["scale_fp16"].shape == (128, 2) and enc["scale_fp16"].dtype == np.float16
        assert enc["mean_fp16"].shape == (2, 256) and enc["mean_fp16"].dtype == np.float16
        assert np.all(np.isfinite(enc["scale_fp16"].astype(np.float32)))
        assert np.all(np.isfinite(enc["mean_fp16"].astype(np.float32)))
        mse = float(np.mean((x.astype(np.float64) - dec.astype(np.float64)) ** 2))
        cos = M.reconstruction_metrics(x, dec)["cosine"]
        assert cos > 0.99, f"cosine {cos}"
        # 序列化
        buf = S.serialize_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], 3, 0, 16, 0)
        assert len(buf) == S.block_payload_bytes(128) == 34320, len(buf)
        d = S.deserialize_block(buf, layer=3, kv=0)
        assert d["meta"]["token_start"] == 16 and d["meta"]["n_tokens"] == 128
        assert d["meta"]["block_idx"] == 0 and d["meta"]["kv"] == 0 and d["meta"]["layer"] == 3
        assert np.array_equal(d["codes"], enc["codes"])
        assert np.array_equal(d["scale_fp16"], enc["scale_fp16"])
        assert np.array_equal(d["mean_fp16"], enc["mean_fp16"])
        dec2 = S.decode_block(d["codes"], d["scale_fp16"], d["mean_fp16"], table)
        assert np.array_equal(dec, dec2), "serialized decode differs"
        # kv flag = 1
        buf_v = S.serialize_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], 39, 7, 912, 1)
        dv = S.deserialize_block(buf_v)
        assert dv["meta"]["kv"] == 1 and dv["meta"]["layer"] == 39 and dv["meta"]["block_idx"] == 7
        assert dv["meta"]["token_start"] == 912
        # 损坏路径
        bad = bytearray(buf)
        bad[0] ^= 0xFF
        assert _raises(lambda: S.deserialize_block(bytes(bad)), ValueError, "magic")
        bad = bytearray(buf)
        bad[2] = 9
        assert _raises(lambda: S.deserialize_block(bytes(bad)), ValueError, "version")
        bad = bytearray(buf)
        bad[3] = 0x02
        assert _raises(lambda: S.deserialize_block(bytes(bad)), ValueError, "reserved")
        assert _raises(lambda: S.deserialize_block(buf[:10]), ValueError, "short")
        assert _raises(lambda: S.deserialize_block(buf[:-1]), ValueError, "inconsistent")
        assert _raises(lambda: S.deserialize_block(buf, layer=4), ValueError, "layer")
        assert _raises(lambda: S.deserialize_block(buf, kv=1), ValueError, "kv")
        return f"mse={mse:.6f} cosine={cos:.5f} bytes=34320 header_roundtrip+6 corruption paths ok"

    run_case("block_encode_decode_serialize_and_corruption", t_block_roundtrip)

    # ---------------------------------------------------------------- 6 frame state machine
    def t_frame_state() -> str:
        S.validate_frame_params(16, 256, 128, 192)
        invalid = [
            (16, 256, 128, 128, "delta"),      # B < delta 违反
            (16, 256, 128, 300, "delta"),      # delta > W
            (16, 256, 20, 192, "B"),           # B 非 32 倍数/越界
            (16, 256, 300, 192, "B"),          # B > 256
            (16, 64, 32, 48, "W"),             # W < B? 32<=64 ok; actually skip
            (70, 256, 128, 192, "P"),          # P > 64
            (64, 64, 32, 48, "P"),             # P >= W
            (16, 128, 64, 192, "delta"),       # delta > W
        ]
        for P, W, B, delta, sub in invalid:
            if (P, W, B, delta) == (16, 64, 32, 48):
                continue
            assert _raises(lambda P=P, W=W, B=B, delta=delta: S.validate_frame_params(P, W, B, delta),
                           ValueError, sub), f"expected reject {(P, W, B, delta)}"
        expected = {0: 0, 1: 0, 128: 0, 335: 0, 336: 1, 337: 1, 463: 1, 464: 2, 465: 2, 591: 2, 592: 3}
        prev = 0
        for T, k in expected.items():
            if T == 0:
                assert S.sealed_block_count(0, 16, 128, 192) == 0
                continue
            plan = S.frame_plan(T)
            assert plan["sealed_blocks"] == k, f"T={T} k={plan['sealed_blocks']} != {k}"
            assert k >= prev, "sealed blocks must be non-decreasing"
            prev = k
            expect_end = min(16 + k * 128, T) if k == 0 else 16 + k * 128
            assert plan["b_seal_end"] == expect_end, f"T={T} b_seal_end={plan['b_seal_end']} expect={expect_end}"
            assert plan["b_seal_end"] <= T
            if k > 0:
                assert plan["b_seal_end"] <= T - 192, "seal end must be <= T-delta"
                tail = T - plan["b_seal_end"]
                assert 192 <= tail < 192 + 128, f"tail rule violated T={T} tail={tail}"
                assert plan["sealed_fraction"] == (k * 128) / T
            else:
                assert plan["sealed_token_start"] is None
        assert S.frame_plan(337)["first_seal_T"] == 336
        assert S.frame_plan(337)["sealed_token_start"] == 16 and S.frame_plan(337)["sealed_token_end"] == 144
        # 字节/压缩率与 metrics 公式一致（metrics 公式假设 T>=P；T<P 时 sink 覆盖全部 token）
        fb1 = S.frame_bytes(1)
        assert fb1["sealed_blocks"] == 0 and abs(fb1["bytes_per_token"] - 2048.0) < 1e-9
        for T in (128, 150, 335, 336, 337, 355, 464, 592, 1024):
            fb = S.frame_bytes(T)
            est = M.seal4_q4_expected_bytes_per_token(T)
            assert abs(fb["bytes_per_token"] - est) < 1e-9, f"T={T} {fb['bytes_per_token']} vs {est}"
        fb = S.frame_bytes(150)
        assert fb["compression_ratio"] == 1.0 and fb["sealed_blocks"] == 0
        fb337 = S.frame_bytes(337)
        fb355 = S.frame_bytes(355)
        assert abs(fb337["compression_ratio"] - 1.3896011854906256) < 1e-9
        assert abs(fb355["compression_ratio"] - 1.3626821807713068) < 1e-9
        assert abs(fb337["steady_state_bytes_per_token"] - 536.25) < 1e-12
        assert abs(fb337["steady_state_ratio"] - 3.819114219114219) < 1e-9
        assert S.block_bytes(128)["total"] == 34320
        return (f"T=335->0,336->1,464->2; ratio T150=1.0 T337={fb337['compression_ratio']:.4f} "
                f"T355={fb355['compression_ratio']:.4f} steady=536.25B/3.819x")

    run_case("frame_state_machine_and_params", t_frame_state)

    # ---------------------------------------------------------------- 7 frame raw/sealed semantics
    def t_frame_semantics() -> str:
        rng = np.random.default_rng(505)
        # 短序列：全 raw（fp16 舍环）
        x200 = rng.standard_normal((200, 2, 256), dtype=np.float32).astype(np.float16).astype(np.float32)
        r200 = S.frame_encode_layer(x200, layer=3, kv=0, table_flat=table)
        assert r200["plan"]["sealed_blocks"] == 0 and len(r200["blocks"]) == 0
        assert np.array_equal(r200["x_dec"], x200) and r200["raw_identical"] is True
        assert r200["actual_bytes_one_kv"] == 200 * 2 * 256 * 2
        # T=337：1 块覆盖 [16,144)
        x337 = rng.standard_normal((337, 2, 256), dtype=np.float32).astype(np.float16).astype(np.float32)
        r337 = S.frame_encode_layer(x337, layer=15, kv=1, table_flat=table)
        assert r337["plan"]["sealed_blocks"] == 1 and r337["plan"]["b_seal_end"] == 144
        assert np.array_equal(r337["x_dec"][:16], x337[:16]), "sink changed"
        assert np.array_equal(r337["x_dec"][144:], x337[144:]), "tail changed"
        assert r337["raw_identical"] is True
        assert not np.array_equal(r337["x_dec"][16:144], x337[16:144]), "sealed block unchanged?"
        assert len(r337["blocks"]) == 1 and r337["blocks"][0]["token_start"] == 16
        assert r337["blocks"][0]["bytes"] == 34320
        d = S.deserialize_block(r337["blocks"][0]["buf"], layer=15, kv=1)
        assert d["meta"]["token_start"] == 16 and d["meta"]["block_idx"] == 0
        dec_direct = S.decode_block(d["codes"], d["scale_fp16"], d["mean_fp16"], table)
        assert np.array_equal(r337["x_dec"][16:144], dec_direct)
        assert r337["actual_bytes_one_kv"] == (337 - 128) * 2 * 256 * 2 + 34320
        # T=464：2 块覆盖 [16,272)
        x464 = rng.standard_normal((464, 2, 256), dtype=np.float32).astype(np.float16).astype(np.float32)
        r464 = S.frame_encode_layer(x464, layer=27, kv=0, table_flat=table)
        assert r464["plan"]["sealed_blocks"] == 2 and r464["plan"]["b_seal_end"] == 272
        assert [b["token_start"] for b in r464["blocks"]] == [16, 144]
        assert np.array_equal(r464["x_dec"][:16], x464[:16])
        assert np.array_equal(r464["x_dec"][272:], x464[272:])
        assert r464["raw_identical"] is True
        assert r464["actual_bytes_one_kv"] == (464 - 256) * 2 * 256 * 2 + 2 * 34320
        # 变化只发生在 sealed 区
        mask = r464["sealed_mask"]
        assert mask.sum() == 256 and np.array_equal(r464["x_dec"][~mask], x464[~mask])
        return "T=200 raw-only exact; T=337 sealed[16,144) raw sink/tail exact; T=464 2 blocks raw exact"

    run_case("frame_raw_sink_tail_and_sealed_semantics", t_frame_semantics)

    # ---------------------------------------------------------------- 8 edge cases
    def t_edges() -> str:
        # 零块
        z = np.zeros((128, 2, 256), dtype=np.float32)
        enc = S.encode_block(z, table)
        assert np.all(enc["scale_fp16"].astype(np.float32) == 1.0), "zero block scale must be 1.0"
        assert np.all(enc["mean_fp16"].astype(np.float32) == 0.0)
        dec = S.decode_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], table)
        assert np.all(np.isfinite(dec))
        zero_err = float(np.max(np.abs(dec)))
        # 常数块（BMS 后为 0）
        c = np.full((128, 2, 256), 3.5, dtype=np.float32)
        encc = S.encode_block(c, table)
        decc = S.decode_block(encc["codes"], encc["scale_fp16"], encc["mean_fp16"], table)
        c_err = float(np.max(np.abs(decc - c)))
        assert np.all(np.isfinite(decc)) and c_err < 0.5, f"const err {c_err}"
        # 极小值（scale fp16 下溢 -> 1.0）
        tiny = (np.random.default_rng(606).standard_normal((16, 2, 256), dtype=np.float32) * 1e-9).astype(np.float32)
        enct = S.encode_block(tiny, table)
        dect = S.decode_block(enct["codes"], enct["scale_fp16"], enct["mean_fp16"], table)
        assert np.all(enct["scale_fp16"].astype(np.float32) == 1.0)
        assert np.all(np.isfinite(dect))
        # 单 token 块
        x1 = np.random.default_rng(607).standard_normal((1, 2, 256), dtype=np.float32)
        enc1 = S.encode_block(x1, table)
        dec1 = S.decode_block(enc1["codes"], enc1["scale_fp16"], enc1["mean_fp16"], table)
        assert np.all(np.isfinite(dec1)) and dec1.shape == (1, 2, 256)
        # 越界/非法输入
        assert _raises(lambda: S.encode_block(np.full((2, 2, 128), 1.0, np.float32), table), ValueError, "head_dim")
        assert _raises(lambda: S.encode_block(np.zeros((0, 2, 256), np.float32), table), ValueError, "T > 0")
        bad = np.zeros((4, 2, 256), np.float32)
        bad[0, 0, 0] = np.nan
        assert _raises(lambda: S.encode_block(bad, table), ValueError, "non-finite")
        big = np.full((4, 2, 256), 60000.0, dtype=np.float32)
        assert _raises(lambda: S.encode_block(big, table), ValueError, "fp16")
        # decode 形状错误
        assert _raises(lambda: S.decode_block(np.zeros((4, 2, 64), np.uint8), np.ones((4, 2), np.float16),
                                              np.zeros((2, 256), np.float16), table), ValueError, "head_dim")
        assert _raises(lambda: S.decode_block(np.zeros((4, 2, 128), np.uint8), np.ones((4, 3), np.float16),
                                              np.zeros((2, 256), np.float16), table), ValueError, "scale shape")
        nf = np.ones((4, 2), np.float16)
        nf[0, 0] = np.float16(np.inf)
        assert _raises(lambda: S.decode_block(np.zeros((4, 2, 128), np.uint8), nf,
                                              np.zeros((2, 256), np.float16), table), ValueError, "non-finite")
        # frame 非法参数 / T
        assert _raises(lambda: S.frame_plan(10, {"B": 128, "delta": 100}), ValueError)
        assert _raises(lambda: S.frame_plan(0), ValueError)
        nan_frame = np.zeros((4, 2, 256), np.float32)
        nan_frame[2, 1, 5] = np.inf
        assert _raises(lambda: S.frame_encode_layer(nan_frame, 0, 0, table_flat=table), ValueError, "non-finite")
        assert _raises(lambda: S.frame_encode_layer(np.zeros((0, 2, 256), np.float32), 0, 0, table_flat=table),
                       ValueError, "T > 0")
        return (f"zero block max|dec|={zero_err:.4f}; const max_err={c_err:.4f}; tiny scale->1 finite; "
                f"T=1 ok; 6 invalid paths rejected")

    run_case("edge_cases_zero_const_tiny_invalid", t_edges)

    # ---------------------------------------------------------------- 9 real KV sample
    def t_real_kv_sample() -> str:
        run_dir = S.DUMP_ROOT / "p05_zh_river_long"
        meta = json.loads((run_dir / "engine_meta.json").read_text(encoding="utf-8"))
        arr = M.load_dump_arrays(run_dir, meta, 3)
        kk = arr["k"]                       # [337,2,256]
        plan = S.frame_plan(kk.shape[0])
        assert plan["sealed_blocks"] == 1 and plan["b_seal_end"] == 144
        blk = kk[16:144]
        enc = S.encode_block(blk, table)
        dec = S.decode_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], table)
        m = M.reconstruction_metrics(blk, dec)
        assert m["cosine"] > 0.95 and np.all(np.isfinite(dec))
        # 确定性：重复编码字节一致
        enc2 = S.encode_block(blk, table)
        assert enc["codes"].tobytes() == enc2["codes"].tobytes()
        assert enc["scale_fp16"].tobytes() == enc2["scale_fp16"].tobytes()
        assert enc["mean_fp16"].tobytes() == enc2["mean_fp16"].tobytes()
        assert dec.tobytes() == S.decode_block(enc2["codes"], enc2["scale_fp16"], enc2["mean_fp16"], table).tobytes()
        # golden 块
        gk = np.load(S.GOLDEN_DIR / "gauss_k_f32.npy")[0].astype(np.float32)
        eg = S.encode_block(gk, table)
        dg = S.decode_block(eg["codes"], eg["scale_fp16"], eg["mean_fp16"], table)
        mg = M.reconstruction_metrics(gk, dg)
        assert mg["cosine"] > 0.98
        return (f"p05/layer3 K[16:144] mse={m['mse']:.6f} cosine={m['cosine']:.5f} deterministic=ok; "
                f"golden L0 cosine={mg['cosine']:.5f}")

    run_case("real_kv_block_and_golden_sample", t_real_kv_sample)

    # ---------------------------------------------------------------- 10 determinism / repeat
    def t_determinism() -> str:
        rng = np.random.default_rng(707)
        x = rng.standard_normal((128, 2, 256), dtype=np.float32)
        a = S.encode_block(x, table)
        b = S.encode_block(x, table)
        da = S.decode_block(a["codes"], a["scale_fp16"], a["mean_fp16"], table)
        db = S.decode_block(b["codes"], b["scale_fp16"], b["mean_fp16"], table)
        assert a["codes"].tobytes() == b["codes"].tobytes()
        assert a["scale_fp16"].tobytes() == b["scale_fp16"].tobytes()
        assert a["mean_fp16"].tobytes() == b["mean_fp16"].tobytes()
        assert da.tobytes() == db.tobytes()
        ba = S.serialize_block(a["codes"], a["scale_fp16"], a["mean_fp16"], 3, 0, 16, 0)
        bb = S.serialize_block(b["codes"], b["scale_fp16"], b["mean_fp16"], 3, 0, 16, 0)
        assert ba == bb
        fb1 = json.dumps(S.frame_bytes(337), sort_keys=True)
        fb2 = json.dumps(S.frame_bytes(337), sort_keys=True)
        assert fb1 == fb2
        t2 = S.load_table(verify=True)
        assert t2.tobytes() == table.tobytes()
        return "encode/decode/serialize/frame_bytes/load_table repeat byte-identical"

    run_case("determinism_repeat", t_determinism)

    # ---------------------------------------------------------------- 11 metrics consistency
    def t_metrics_consistency() -> str:
        # 零误差对照
        x = np.random.default_rng(808).standard_normal((16, 2, 256), dtype=np.float32)
        m = M.reconstruction_metrics(x, x)
        assert m["mse"] == 0.0 and m["cosine"] == 1.0 and M.b_eff_from_mse(m["mse"]) == "inf"
        # 使用 metrics 的 q4_sim 不能与 seal4 混淆：仅检查公式调用链一致
        rel = M.rel_err_stats(np.zeros((4, 4)))
        assert rel["mean"] == 0.0 and rel["p95"] == 0.0 and rel["max"] == 0.0 and rel["n_rows"] == 16
        return "metrics reconstruction/b_eff/rel_err zero-case consistent"

    run_case("metrics_reuse_consistency", t_metrics_consistency)

    n_pass = sum(1 for r in results if r["pass"])
    all_pass = n_pass == len(results)
    log.log("INFO", f"SUMMARY n_pass={n_pass}/{len(results)} all_pass={all_pass} total_elapsed={time.time() - log.t0:.2f}s")
    if not all_pass:
        for r in results:
            if not r["pass"]:
                log.log("ERROR", f"FAILED CASE {r['name']}: {r['detail']}")
    log.log("INFO", json.dumps({"cases": [{"name": r["name"], "pass": r["pass"]} for r in results],
                                "all_pass": all_pass}, ensure_ascii=False))
    log.close()
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
