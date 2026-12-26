#嘉立创EDA AI生态热身赛

## 项目：Wish2Board · 许愿式硬件增量改版引擎（工具生态赛道）

**一句话目标**：从一句产品构想出发，自动拆解功能指标、器件选型、成本与结构约束，端到端产出可编辑的嘉立创 EDA 原理图/PCB、BOM 与制造文件；用户追加或变更需求后，在原工程上做精准增量改版，完整保留已锁定约束，并闭环复验电气规则、可制造性与受影响关键指标。

| 目标项 | 可核验验收标准 | 验证方式 | 当前状态 |
| --- | --- | --- | --- |
| 1. 许愿 → 规格拆解 | 输出含功能、指标、锁定约束、BOM、参考成本、结构约束的结构化 JSON | `python tests/case1_wish_to_spec.py` → 13 约束 / 15 BOM / ¥1.33 | 已达成 |
| 2. 端到端可编辑工程与制造文件 | 真实 `.epro2` 通过 `lceda-pro format validate` 0 error；SCH↔PCB 77 引脚 0 差异；导出 BOM / 网表 / CPL CSV 与复验报告 | `python tests/case2_end_to_end.py`、`wish2board export` | 已达成 |
| 3. 原工程精准增量改版 | 追加需求后仅改受影响记录并输出 diff，未涉及文档逻辑摘要不变 | `python tests/case3_incremental_revision.py` → 仅 2 条 ATTR 变化，复验 0.50 A / 2.00 s | 已达成 |
| 4. 锁定约束完整保留 | SHA-256 约束账本逐条校验；触碰安全约束返回 BLOCKED 且零写入 | `python tests/case4_constraint_guard.py` | 已达成 |
| 5. 闭环复验与异常修复 | 25 项 ERC/DFM/网表/指标/BOM/CLI 检查；注入故障→检出→修复后 P0=0 | `python tests/case5_violation_and_repair.py`、`python -m wish2board test`（5/5 passed） | 已达成 |
| 6. 工具生态实质接入 | 解析 `.epro2` / `.eprj3` V3 记录流并实质调用 `lceda-pro format validate`（JLCEDA Pro 4.1.128） | `wish2board cli-check`、`.github/workflows/ci.yml` | 已达成 |

**现有限制**：改版后的采购料号需按新阻值另行匹配；ERC/DFM 为可机检子集，不替代官方原生 DRC；模型兼容性实测记录视 API Key 配置情况补充，不虚构成绩。
