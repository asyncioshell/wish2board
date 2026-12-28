# Wish2Board 演示视频说明与发布文案

## 视频文件

- 文件：`wish2board-demo.mp4`（位于工作区根目录，与仓库同级）
- 规格：1280×720 / H.264 / 20 fps / 79.2 秒 / 无音轨（字幕式解说）
- 画面来源：`tools/capture_demo.py` **真实执行** 12 段 CLI 与测试命令后保存的逐字输出，由 `tools/build_demo_video.py` 渲染成片。**未合成任何 EDA 界面、未编造输出或实测数据。**
- 复现方式：

```bash
python tools/capture_demo.py
python tools/build_demo_video.py
```

## 逐镜内容（12 段真实命令 + 片头片尾）

| 镜 | 章节 | 真实命令 | 画面要点 |
|---|---|---|---|
| 01 | 许愿编译 | `compile --wish "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电"` | 拆出 3 项功能、¥1.33 估算成本、约束清单 |
| 02 | 约束账本 | `ledger --spec work/spec.json --lock-out work/constraints.json` | SHA-256 指纹、CC 5.1kΩ 等锁定约束 |
| 03 | 初版诊断 | `inspect --project fixtures/555_breathing_led_before.epro2` | 56 文档、21 器件、73 焊盘 |
| 04 | 问题定位 | `verify --project ...before.epro2 --no-cli` | 初版 **9 项 P0**（CC / VBUS / PROG / 板框等） |
| 05 | 规范化 | `normalize --project ...after.epro2 --out work/baseline.epro2` | V3 Schema 字段修复、PAD_NET 重映射 |
| 06 | 闭环复验 | `verify --project work/baseline.epro2` | **P0=0**、23/25 通过、2 项 P1 如实保留 |
| 07 | 原生 CLI | `cli-check --project work/baseline.epro2` | 本机 `lceda-pro format validate`：**error=0, warning=3** |
| 08 | 制造导出 | `export --project work/baseline.epro2` | BOM.csv / netlist.csv / CPL.csv / verify_report.json |
| 09 | 增量改版 | `python tests/case3_incremental_revision.py` | 追加 500mA / 2s → 仅改 R7=2kΩ、R2=139.3kΩ 两条 ATTR |
| 10 | 约束守卫 | `python tests/case4_constraint_guard.py` | 越界诉求 `BLOCKED`，零写入 |
| 11 | 故障与修复 | `python tests/case5_violation_and_repair.py` | 注入 0Ω → 3 项 P0 → `repair` 归零 |
| 12 | 自动化验收 | `python -m wish2board test` | `SUMMARY: 6/6 passed`（case6 无 Key 时 SKIP） |

## 视频发布简介（可直接粘贴）

```
Wish2Board：许愿式硬件开发 —— 从一句构想到可编辑原理图 / PCB 的端到端工具链。

输入「做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电」，自动拆解规格与锁定约束账本；解析嘉立创 EDA V3 .epro2 工程并检出初版 9 项 P0；规范化后闭环复验 P0=0、SCH/PCB 77 引脚 0 差异，本机 lceda-pro 原生格式校验 error=0 / warning=3，并导出 BOM / 网表 / CPL。追加 500mA、2s 需求后仅改 2 条 ATTR 完成增量改版；越界诉求 BLOCKED 零写入；注入故障后可自动修复归零。6/6 自动化案例通过，GitHub Actions 绿灯。

仓库：https://github.com/asyncioshell/wish2board
说明：ERC/DFM 为可机检子集，不替代官方 DRC、仿真与安规认证；锂电池充电 / Type-C 属安全相关功能，结论仅为规则输出，不构成认证意见，尚未做打样实测。视频画面全部来自真实命令执行输出。

#嘉立创EDA AI生态热身赛
```

## 如自行录屏补录的提示

- 赛事要求「清晰展示实际功能」，可在本视频基础上补录嘉立创 EDA Pro 打开 `work/baseline.epro2` 的画面与 Actions 绿灯页面；**没有实物或真实界面就勿用替代素材**。
- 口播/简介务必保留 `#嘉立创EDA AI生态热身赛`。
