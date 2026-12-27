# 模型接入与兼容性实测记录

#嘉立创EDA AI生态热身赛

本作品参加**工具生态赛道**，按赛事规则可按需接入模型。核心流水线为离线确定性实现，不依赖任何外部大模型即可完整运行 6 个测试案例（不含 case6 模型矩阵验证时，5/5 核心案例全部离线通过）。

## 适配器就绪说明

`wish2board.llm` 提供 **3 种协议适配器**：

| 适配器 | 协议 | API 端点 |
|--------|------|----------|
| `call_openai_compatible()` | OpenAI Chat Completions | `{base_url}/chat/completions` |
| `call_anthropic_messages()` | Anthropic Messages | `{base_url}/messages` |
| `call_gemini_generate_content()` | Gemini generateContent | `{base_url}/models/{model}:generateContent` |

`wish2board.providers` 内置 **10 家厂商注册表**：

| 厂商 ID | 名称 | 协议 | 认证方式 |
|---------|------|------|----------|
| `openai` | OpenAI | openai | `OPENAI_API_KEY` |
| `deepseek` | DeepSeek | openai | `DEEPSEEK_API_KEY` |
| `dsh` | DeepSeek Harness | openai | `DSH_API_KEY` |
| `workbuddy` | WorkBuddy | openai | `WORKBUDDY_API_KEY` |
| `qoderwork` | QoderWork | openai | `QW_API_KEY` |
| `trae` | Trae | openai | `TRAE_API_KEY` |
| `codex` | OpenAI Codex CLI | openai | `CODEX_API_KEY` |
| `claude` | Claude Code (Anthropic) | anthropic | `ANTHROPIC_API_KEY` |
| `gemini` | Google Antigravity (Gemini) | gemini | `GEMINI_API_KEY` |
| `jlcpcb` | 嘉立创专用 Agent | openai | `JLC_AGENT_API_KEY` |

模型返回 `product / functions / metrics / bom_deltas` JSON 后，规则层 `compile_wish` 重新合并全部安全锁定约束（Type-C 5.1kΩ CC 下拉、TP4056 PROG/TEMP/EP/CE 等），防止模型输出遗漏关键要求。

### 复现命令

```bash
# 方式一：--provider 走注册表（推荐）
wish2board compile \
  --wish "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电" \
  --provider dsh \
  --llm-record work/dsh_record.json

# 方式二：传统 --llm-model 参数（向后兼容）
export OPENAI_API_KEY="<your-key>"
python -m wish2board compile \
  --wish "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电" \
  --llm-base-url "https://api.openai.com/v1" \
  --llm-model "gpt-4o" \
  --llm-record work/openai_record.json

# 多厂商验证矩阵
python tests/case6_provider_matrix.py --ci
```

## 适配器结构验证（2026-12-27）

LLM 适配器与多厂商注册表已完成结构验证：

| 检查项 | 结果 |
| --- | --- |
| 模块导入 | ✅ `wish2board.llm` 正常加载 |
| 模块导入 | ✅ `wish2board.providers` 正常加载，10 家厂商注册 |
| SYSTEM_PROMPT | ✅ 中文硬件规格编译指令 |
| `call_openai_compatible()` | ✅ 参数：`wish, base_url, model, api_key, timeout` |
| `call_anthropic_messages()` | ✅ Anthropic Messages API 适配（`x-api-key`, `anthropic-version` 头） |
| `call_gemini_generate_content()` | ✅ Gemini API 适配（`systemInstruction`, `generateContent`） |
| `compile_with_llm()` | ✅ 规则层兜底合并安全约束（向后兼容） |
| `compile_with_provider()` | ✅ 厂商注册表 → 适配器分发 → 规则层合并 |
| `LLMError` 异常类 | ✅ JSON 解析失败时抛出明确错误 |
| JSON 输出净化 | ✅ 自动剥离 Markdown 代码块标记 |
| 记录留存 | ✅ `--llm-record` 保存模型原始响应与合并结果 |
| `--provider` CLI 标志 | ✅ `compile` 子命令支持 `--provider dsh/workbuddy/openai/...` |
| case6 矩阵测试 | ✅ 3 组固定 wish × N 厂商，无 Key 时 SKIP + exit 0 |

适配器遵循标准协议，兼容同协议下的任意服务。实际 API 调用需配置对应的环境变量（见上表）。

## 实测厂商记录

> 只登记**实测通过**的厂商（通过 API 实际调用模型完成 Spec 编译并返回合法 JSON，不含纯本地结构验证）。

| 厂商 | 模型名称与版本 | 测试样例 | 运行命令 | 实测结论 |
| --- | --- | --- | --- | --- |
| DeepSeek | `deepseek-chat` (2026-12-27) | case6 全矩阵 (3/3 通过) | `DEEPSEEK_API_KEY=<key> python tests/case6_provider_matrix.py --providers deepseek` | ✅ 通过：3 组 wish 均成功编译为合法 Spec，BOM/约束完整，规则层安全锁定正常合并 |
| WorkBuddy | `deepseek-v4.1-flash` (2026-12-27) | case6 全矩阵 (3/3 通过) | `WORKBUDDY_API_KEY=<key> python tests/case6_provider_matrix.py --providers workbuddy` | ✅ 通过：3 组 wish 均成功编译为合法 Spec，响应时间 w1≈35s（较慢），w2/w3 <7s |
| 其余 8 家 | — | — | — | 适配器代码就绪，API Key 待配置（`openai`/`claude`/`gemini` 等已设 `api_key_env` 环境变量注入，配置即用） |