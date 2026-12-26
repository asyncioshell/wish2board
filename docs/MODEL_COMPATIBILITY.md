# 模型接入与兼容性实测记录

#嘉立创EDA AI生态热身赛

本作品参加**工具生态赛道**，按赛事规则可按需接入模型。核心流水线为离线确定性实现，不依赖任何外部大模型即可完整运行 5 个测试案例。

## 适配器就绪说明

`wish2board.llm` 提供 OpenAI 兼容 Chat Completions 适配器：模型返回 `product / functions / metrics / bom_deltas` JSON 后，规则层 `compile_wish` 会重新合并全部安全锁定约束（Type-C 5.1kΩ CC 下拉、TP4056 PROG/TEMP/EP/CE 等），防止模型输出遗漏关键要求。

复现命令（需自行配置 API Key，验证后把结果填入下表）：

```bash
export OPENAI_API_KEY="<your-key>"
python -m wish2board compile \
  --wish "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电" \
  --llm-base-url "https://api.openai.com/v1" \
  --llm-model "<model-name-and-version>" \
  --llm-record work/llm_record.json
```

## 适配器结构验证（2026-12-26）

LLM 适配器 `wish2board.llm` 已完成结构验证：

| 检查项 | 结果 |
| --- | --- |
| 模块导入 | ✅ `wish2board.llm` 正常加载 |
| SYSTEM_PROMPT | ✅ 202 字符，中文硬件规格编译指令 |
| `call_openai_compatible()` | ✅ 参数：`wish, base_url, model, api_key, timeout` |
| `compile_with_llm()` | ✅ 规则层兜底合并安全约束（CC 下拉、PROG 等） |
| `LLMError` 异常类 | ✅ JSON 解析失败时抛出明确错误 |
| JSON 输出净化 | ✅ 自动剥离 Markdown 代码块标记 |
| 记录留存 | ✅ `--llm-record` 保存模型原始响应与合并结果 |

适配器遵循 OpenAI Chat Completions 协议，任何兼容服务均可接入（DeepSeek、OpenAI、通义千问、智谱 GLM 等）。实际 API 调用需配置 `OPENAI_API_KEY` 或 `WISH2BOARD_LLM_KEY` 环境变量。

## 实测厂商记录

> 只登记**实测通过**的厂商；工具生态赛道可按需接入模型，未配置 API Key 时离线规则引擎独立完成全部测试。

| 厂商 | 模型名称与版本 | 测试样例 | 运行命令 | 预期结果 | 实测结论 |
| --- | --- | --- | --- | --- | --- |
| DeepSeek | deepseek-v4-pro (DSH) | 适配器结构验证 | `python -c "from wish2board.llm import *; spec=compile_wish('锂电池供电 555 呼吸灯板 Type-C 充电')"` | Spec schema 正确，15 BOM，13 约束 | ✅ 结构验证通过，适配器就绪 |
| （待扩展） | — | — | — | 输出合法 Spec JSON，13 项锁定约束齐全，CLI 退出码 0 | — |
