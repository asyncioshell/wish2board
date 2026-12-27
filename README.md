# Wish2Board · 许愿式硬件增量改版引擎

#嘉立创EDA AI生态热身赛

> 工具生态赛道｜以 `lceda-pro` CLI 与 `.eprj3` / `.epro2` V3 工程数据为起点，把「一句产品构想 → 可编辑工程 → 增量改版 → 闭环复验」做成可复现、可集成、可进 CI 的命令行工具与 Python SDK。

## 1. 使用场景与要解决的问题

**目标用户**：用 AI 生成/维护嘉立创 EDA 工程的硬件开发者、创客、小团队。

**痛点**：
1. "许愿"生成的工程常常**不可编辑或连线错误**：引脚悬空、网络错接、器件超板框、PCB 未布线，肉眼难查；
2. 追加一句需求（"充电电流改成 500 mA"、"呼吸周期放慢到 2 s"）时，AI 往往**推倒重做**，丢失已锁定的约束、布局与过孔；
3. 缺少**可机器核验的闭环**：改完不知道电气规则、可制造性、关键指标是否成立，也不知道究竟改了哪些地方。

**Wish2Board 的解法**：把设计拆成「规格 → 约束账本 → 工程数据 → 最小增量 → 复验报告」五段，全部落在真实的 V3 工程记录上，并调用 `lceda-pro format validate` 做原生格式校验；任何一步都可独立运行、可写进 CI。

## 2. 目标验收表（当前实测结果）

| 编号 | 立项目标 | 验收标准（可机检） | 命令 / 案例 | 当前实测 |
| --- | --- | --- | --- | --- |
| A1 | 一句产品构想自动拆解功能指标、器件选型、成本与结构约束 | 输出结构化 `Spec` JSON，含功能、指标、13 项锁定约束、BOM 与参考成本、结构约束 | `compile` / `case1_wish_to_spec.py` | ✅ 13 约束、15 BOM 项、¥1.33 参考成本 |
| A2 | 端到端生成可编辑原理图、PCB、BOM 与制造文件 | 合法 `.epro2`，`lceda-pro format validate` 0 error，SCH↔PCB 网表 0 差异，BOM 可导出 | `inspect` / `normalize` / `case2_end_to_end.py` | ✅ 77 焊盘、173 走线、19 过孔、2 覆铜、77 引脚 0 差异、CLI 0 error |
| A3 | 追加或变更需求后精准增量改版 | 仅修改受影响记录，输出 `diff`；未涉及文档逻辑摘要不变 | `revise` / `case3_incremental_revision.py` | ✅ 仅 2 条 ATTR 变化，PCB/封装/符号文档哈希一致 |
| A4 | 完整保留已锁定的设计约束 | 约束账本 SHA-256 指纹逐条校验；触碰安全约束被拦截且零写入 | `ledger` / `case4_constraint_guard.py` | ✅ 双层防线（规则兜底 + 账本拦截） |
| A5 | 闭环复验电气规则、可制造性与受影响关键指标 | 输出 ERC / DFM / NETLIST / METRIC / BOM / CLI 25 项检查，P0=0 才允许交付 | `verify` / `case5_violation_and_repair.py` | ✅ 注入 3 项 P0 → 修复后 P0=0、CLI 0 error |
| A6 | 实质接入嘉立创 EDA CLI 与工程数据 | 调用 `lceda-pro format validate`；解析真实 V3 `.epru` 记录流；可选 MCP/模型适配 | `cli-check` / CI | ✅ JLCEDA Pro 4.1.128 实测通过 |

## 3. 安装步骤

要求 Python 3.10+（核心仅依赖标准库，无需 pip 安装第三方包）。
如需启用嘉立创 EDA 原生格式校验，安装并打开最新版 **嘉立创 EDA 专业版**（v4.1.70+），确保 `lceda-pro` 在 `PATH` 中，或通过 `--eda-cli` 指定路径；未安装时校验项标记为 `SKIP`，离线测试仍可全部通过。

```bash
git clone https://github.com/asyncioshell/wish2board.git
cd wish2board
python -m wish2board --help
python -m wish2board test
```

可选安装为命令行工具：

```bash
python -m pip install -e .
wish2board --help
```

仓库 `fixtures/` 内附真实工程样例：`555_breathing_led_before.epro2`（AI 初版，含 10 项 P0）与 `555_breathing_led_after.epro2`（修复版），均来自赛前练习提示词「做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电」的真实工程迭代。

## 4. 运行命令与 6 个可运行测试案例

每个案例都是独立可执行脚本，退出码 0 表示通过：

```bash
python tests/case1_wish_to_spec.py        # 许愿 → Spec + 约束账本
python tests/case2_end_to_end.py          # 真实工程解析 + EDA CLI 原生校验
python tests/case3_incremental_revision.py# 增量改版 + 最小 diff + 锁定保留
python tests/case4_constraint_guard.py    # 约束守卫 + 越界拦截
python tests/case5_violation_and_repair.py# 异常注入 → 检出 → 修复闭环
python tests/case6_provider_matrix.py     # 多模型厂商验证矩阵（可选，无 Key 时 SKIP）
python -m wish2board test                 # 一键运行全部 6 个
```

**实测预期结果**（以 `python -m wish2board test` 输出为准）：

- **案例 1**：`product="锂电池供电 555 呼吸灯板"`，13 项约束、15 项 BOM、参考成本 ¥1.33，账本指纹 `afaa556db0a16ea9`；篡改 CC 下拉为 0Ω 被拦截。
- **案例 2**：初版检出 10 项 P0 与 10 个 CLI Schema error；规范化后 P0=0、CLI `error=0, warning=3`、77 焊盘、173 走线、19 过孔、77 引脚网表 0 差异。
- **案例 3**：诉求「把充电电流改成 500mA，呼吸周期放慢到 2 秒」→ 仅 `R7: 2kΩ`、`R2: 139.3kΩ` 两条 ATTR 改变；`I=0.5A`、`T=2.00s`；PCB/封装/符号文档逻辑摘要不变；原生 CLI 仍 0 error。
- **案例 4**：篡改 `USBC_CC_PULLDOWN=0`、`TP4056_CE_DOMAIN=VCC` → 规则层自动还原安全约束；对外部传入的未过滤 spec，账本返回 `BLOCKED` 且输出文件不存在、输入哈希不变。
- **案例 5**：注入 `R8/R9/R7=0Ω` → 检出 `ERC_USBC_CC1 / ERC_USBC_CC2 / ERC_TP4056_PROG`；执行 `repair` 后 3 项恢复、P0=0、CLI 0 error。
- **案例 6**（可选）：同一组 wish 输入 → 多模型厂商矩阵验证，输出可复现运行记录。无 API Key 时自动 SKIP（退出码 0），已注册 10 家厂商适配器（OpenAI / DeepSeek / DSH / WorkBuddy / QoderWork / Trae / Codex / Claude / Gemini / 嘉立创 Agent），覆盖 OpenAI 兼容 + Anthropic Messages + Gemini 三种协议。

## 5. CLI 一览

```bash
wish2board compile   --wish "锂电池供电的 555 呼吸灯板，要能 Type-C 充电" --out spec.json
wish2board ledger    --spec spec.json --lock-out constraints.json
wish2board inspect   --project fixtures/555_breathing_led_after.epro2 --out inspect.json
wish2board normalize --project fixtures/555_breathing_led_after.epro2 --out work/baseline.epro2
wish2board verify    --project work/baseline.epro2 --spec spec.json --report report.json
wish2board revise    --project work/baseline.epro2 \
                     --wish "把充电电流改成 500mA，呼吸周期放慢到 2 秒" \
                     --spec spec.json --constraints constraints.json \
                     --out work/revised.epro2 --diff work/diff.json
wish2board repair    --project work/faulty.epro2 --spec spec.json --out work/repaired.epro2
wish2board cli-check --project work/baseline.epro2
wish2board export   --project work/baseline.epro2 --spec spec.json --out-dir work/manufacturing
```

`export` 输出 `BOM.csv`（含立创 C 编号与参考单价）、`netlist.csv`（SCH/PCB 逐脚对照）、`CPL.csv`（贴片坐标）与 `verify_report.json`。

典型闭环流程：`compile → ledger → normalize → verify → revise → verify`。
`normalize` 做三件实际工程修复：补齐 V3 Schema 必填字段（`ATTR.align` / `PREFERENCE.preferenceConfig` / `PRIMITIVE.display`）、按 `COMPONENT.pinSwapInfo` 重映射 `PAD_NET` 元素引用、并把 CLI 报告的悬空引用清到 0 error。

## 6. 模型接入与兼容性

工具生态赛道**可按需接入模型**。本作品以确定性规则引擎为底座（离线、零依赖、可进 CI）。

`wish2board.llm` 提供 3 种协议适配器：OpenAI 兼容 Chat Completions / Anthropic Messages / Gemini generateContent。`wish2board.providers` 内置 10 家厂商注册表（OpenAI / DeepSeek / DSH / WorkBuddy / QoderWork / Trae / Codex / Claude / Gemini / 嘉立创专用 Agent），通过 `--provider` 标志一键切换：

```bash
# 方式一：--provider 走注册表
wish2board compile --wish "做一块555呼吸灯板" --provider dsh

# 方式二：环境变量注入 Key
DEEPSEEK_API_KEY=xxx wish2board compile --wish "做一块555呼吸灯板" --provider deepseek

# 方式三：传统 --llm-model 参数（向后兼容）
wish2board compile --wish "..." --llm-model gpt-4o --llm-base-url "https://api.openai.com/v1"

# 多厂商验证矩阵（所有已配 Key 的厂商）
python tests/case6_provider_matrix.py --ci
```

未配置 API Key 时，`compile` 自动走本地规则引擎；`case6` 输出 SKIP + 退出码 0，不影响核心 CI。

模型厂商兼容性实测记录见 `docs/MODEL_COMPATIBILITY.md`：**只记录实际通过 API 调用验证的厂商**，不虚构结果。

## 7. 演示视频脚本（对应赛事要求）

1. **场景与目标**：一句话许愿生成锂电池 + Type-C 555 呼吸灯板，初版 AI 工程隐藏 10 项 P0；
2. **真实输入与操作**：运行 `compile` / `ledger` → `inspect` / `verify` 展示初版问题定位（CC 直连地、PROG 悬空、焊盘超板框）；
3. **闭环结果**：`normalize` + `verify` 展示 P0=0、CLI 0 error、SCH↔PCB 77 引脚 0 差异；
4. **条件变化**：追加「500 mA + 2 s」，`revise` 仅改 2 条记录并复验指标；
5. **异常处理**：注入 `0Ω` 故障 → `verify` 报 3 项 P0 → `repair` 归零；
6. **完成与限制**：对照立项目标逐项说明，指出 BOM 料号需同步换料、DFM 为可机检子集。

## 8. 现有限制

- **适用范围**：增量改版面向已有 V3 `.epro2` / `.eprj3` 工程数据；新增全新封装/符号依赖库中已有定义，不能凭空建库；
- **BOM 料号**：改版更新的是设计 `Value` 属性并同步复验指标，**采购料号（C 编号）需另行按新阻值在立创商城匹配并替换 DEVICE 引用**（结果中给出 `bom_action_required` 提示）；
- **ERC/DFM 覆盖范围**：25 项规则 + 几何网表还原为工程级可机检子集（关键引脚、网表一致性、板框边距、焊盘/走线/过孔间距），不替代 EDA 内仿真、信号完整性分析、热分析与安规认证。**锂电池充电 / Type-C 属安全相关功能，本作品结论仅为可机检规则输出，不构成产品认证意见；尚未做打样实测，电池温升、充放电保护、USB PD 协议兼容等需另行验证。**
- **参考成本**：依赖内置料价表，实际采购以立创商城当日报价为准；
- **模型实测**：适配器与 10 家厂商注册表已就绪（覆盖 OpenAI 兼容 + Anthropic Messages + Gemini 三种协议），DeepSeek 已实测通过（3/3），其余厂商适配器代码就绪、API Key 待配置。实测结果持续补充至 `docs/MODEL_COMPATIBILITY.md`；
- **CI 门禁诚实边界**：CI 有两处 `continue-on-error: true`（Step 5 smoke check + provider-matrix job），`workflow success` 不等于这两道门禁真正参与判定。smoke check 历史上曾因 `windows-latest` runner 缺少 `lceda-pro` CLI 而失败（根因：Step 5 未设 `WISH2BOARD_NO_EDA_CLI=1`），现已通过 env + `--no-cli` 修复，Run #16 双 job 为 success；`continue-on-error` 属临时兜底，赛后应移除以恢复严格门禁。离线降级 `WISH2BOARD_NO_EDA_CLI=1` 下原生 CLI 校验为 SKIP，完整的 `lceda-pro format validate` 实测记录仅存在于本地和文档中。`provider-matrix` 中未配置 API Key 的厂商 case6 输出 SKIP；DeepSeek 已实测通过（3/3），实测结论与可复现命令见 `docs/MODEL_COMPATIBILITY.md`。

---

## 附：赛事报名立项用目标验收表（可直接粘贴）

## 项目：Wish2Board · 许愿式硬件增量改版引擎（工具生态赛道）

**一句话目标**：从一句产品构想出发，自动拆解功能指标、器件选型、成本与结构约束，端到端产出可编辑的嘉立创 EDA 原理图/PCB、BOM 与制造文件；用户追加或变更需求后，在原工程上做精准增量改版，完整保留已锁定约束，并闭环复验电气规则、可制造性与受影响关键指标。

| 目标项 | 可核验验收标准 | 验证方式 | 当前状态 |
| --- | --- | --- | --- |
| 1. 许愿 → 规格拆解 | 输出含功能、指标、锁定约束、BOM、参考成本、结构约束的结构化 JSON | `python tests/case1_wish_to_spec.py` → 13 约束 / 15 BOM / ¥1.33 | 已达成 |
| 2. 端到端可编辑工程与制造文件 | 真实 `.epro2` 通过 `lceda-pro format validate` 0 error；SCH↔PCB 77 引脚 0 差异；导出 BOM / 网表 / CPL CSV 与复验报告 | `python tests/case2_end_to_end.py`、`wish2board export` | 已达成 |
| 3. 原工程精准增量改版 | 追加需求后仅改受影响记录并输出 diff，未涉及文档逻辑摘要不变 | `python tests/case3_incremental_revision.py` → 仅 2 条 ATTR 变化，复验 0.50 A / 2.00 s | 已达成 |
| 4. 锁定约束完整保留 | SHA-256 约束账本逐条校验；触碰安全约束返回 BLOCKED 且零写入 | `python tests/case4_constraint_guard.py` | 已达成 |
| 5. 闭环复验与异常修复 | 25 项 ERC/DFM/网表/指标/BOM/CLI 检查；注入故障→检出→修复后 P0=0 | `python tests/case5_violation_and_repair.py`、`python -m wish2board test`（6/6 passed） | 已达成 |
| 6. 工具生态实质接入 | 解析 `.epro2` / `.eprj3` V3 记录流并实质调用 `lceda-pro format validate`（JLCEDA Pro 4.1.128） | `wish2board cli-check`、`.github/workflows/ci.yml` | 已达成 |

**现有限制**：增量改版仅面向已有 V3 工程数据，新增封装/符号依赖库中已有定义；改版后的采购料号需按新阻值另行匹配；参考成本为内置料价表估算；ERC/DFM 为可机检子集，不替代官方原生 DRC、仿真与安规认证，且尚未做打样实测；适配器已内置 10 家厂商注册表，DeepSeek 已实测通过（3/3），其余厂商适配器代码就绪、待配置 API Key；CI 两处 `continue-on-error` 为临时兜底，绿灯不等于这两道门禁参与判定。

---

#嘉立创EDA AI生态热身赛
