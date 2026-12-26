# Qwen3.6-35B-A3B GSQ 4-bit 脚本包（T7 就绪，本地未执行）

> 状态：**not_run_local_hw_limit** — 本机 2×RTX 3080（sm86，20 GB×2）不满足 GSQ README 标注的 4×H200 级资源要求；本目录只交付脚本、配置、资源需求与校验清单，**本地未执行 35B GSQ 训练/RCO 搜索/评测**。

## 文件

| 文件 | 用途 |
|---|---|
| `qwen36_35b_gsq4.yaml` | Qwen3.6-35B-A3B 的 GSQ 4-bit 配置（`gsq_bits: 4`、`gptq.wbits: 4`、group 128；派生自 GSQ `configs/qwen35/qwen35_35B_A3B.yaml`，`wandb: false`） |
| `run_gsq_qwen36_35b.sh` | 目标机运行脚本（默认 `NPROC=4`，调用 GSQ `scripts/run.sh`；含环境变量检查） |
| `rco_commands.sh` | RCO 位宽分配命令骨架（仅命令草案，注明与 GSQ 无自动集成） |
| `resource_requirements.md` | 资源需求（4×H200 级 / 存储/显存估算 / RCO 状态 / 未测声明） |
| `validation_checklist.md` | 目标机执行校验清单（环境/执行/评测/RCO/证据） |

## 快速索引

- 小模型（Qwen3-0.6B）实际执行结果与偏差：`data/reports/weight_quant/gsq_small.md`、`data/reports/weight_quant/gsq_small.json`
- T6 环境/数据/命令依据：`build/weight_quant/README_pipeline.md`
- GSQ 仓库 commit：`03fc16484c369e3127225615d5e03e8d3a6043e3`；RCO commit：`9a1e09c07d468109cbe60a1b87d5036034a79d10`
