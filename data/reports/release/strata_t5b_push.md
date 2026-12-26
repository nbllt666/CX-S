# Strata-turbo-steel 追加提交：T5b 引擎变更发布

- 远端：`git@github.com:nbllt666/Strata-turbo-steel.git` 分支 `turbo-steel`
- 新提交：`d91aaae62b60bf9f0780e06c96a61da7da01cf68`（父 `1b8cdc44d`），`fast-forward 1b8cdc44d..d91aaae62 main -> turbo-steel`（非 force；远端 `main` 保持 `1503ce9f…` 未动）
- 变更文件：`engine/src/qwen35/q36_engine.cu`（`STRATA_KV_DUMP_DECODE=1` 默认关闭的 decode KV dump 钩子，+15/−3）、`CXS_SEAL4.md`（第 5 节与特性表）
- 文档：`engine_patch/VENDOR_CHANGES.md` T5b 节、补丁 `engine_patch/vendor_t5b_decode_dump_20261220.patch`（sha `76cacfcd…`）、`README.md` §12、`.trae/documents/20261220_模块0_seal4_KV压缩接入.md`
- 本地重建：`build/engine/strata-q36` sha256 `bec8b9ed7ec6660e5326c24af6d6d9efb56a112efabdae11caa68ee1a64f0119`（旧 T4 基线 `de5aafe8…df31fe` 备份 `build/engine/strata-q36.pre-t5b-pub.bak`；构建日志 `data/reports/motivation_v2/strata_q36_build_t5b_pub_20261220.log`）
- 发布回归（`data/reports/seal4/t5b_publish_regression.json`）：`--kv fp16` 64 tokens 与 T4 基线**逐 token 一致**；`seal4_q4`/`seal4_lossless` 8-token 冒烟 rc=0；`STRATA_KV_DUMP_DECODE=1` 冒烟 `tokens=3`、12 文件（4 层 × Q/K/V）
- 推送日志：`data/reports/release/strata_push_t5b.log`；推送前 refs：`data/reports/release/lsremote_turbo_steel_pre_t5b.txt`
- 边界：此前新克隆一键安装验证在 `1b8cdc44`；本提交不改默认行为（env 未设置时逐字节不变），未针对 `d91aaae62` 重新克隆构建（如实登记）；T5b 报告「未发布」为测量时点表述，现已正式入库
