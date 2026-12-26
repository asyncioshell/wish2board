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

## 实测厂商记录

> 只登记**实测通过**的厂商；当前开发环境未配置任何模型 API Key，因此本表暂无通过记录，不作推测或虚构。

| 厂商 | 模型名称与版本 | 测试样例 | 运行命令 | 预期结果 | 实测结论 |
| --- | --- | --- | --- | --- | --- |
| （待实测填写） | — | — | — | 输出合法 Spec JSON，13 项锁定约束齐全，CLI 退出码 0 | — |
