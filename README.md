# dsh-capture-export — 快速录像-高清扫描→数据导出插件（DeepSeek Harness 插件）

dsh-capture-export 是 量化交易和无法后台静默工作的多软件同时工作出现抢前台拿数据时必备的武器，快速录像-高清扫描→数据导出插件：把软件界面里的表格，通过“边滚动边录像 + 多帧择优本地高清增强 + profile 驱动 OCR 列对齐去重”，变成可验收的 CSV/JSON 数据文件。

**给需要“录屏保存后获取表格数据”的用户准备的取数插件**：窗口滚动截图 + 同步录像（证据链）→ 录像多帧清晰度择优 + 本地高清增强 → profile 驱动的高清 OCR/列对齐/去重/质量门 → 导出 CSV/JSON；导出目录可直接接入 [`dsh-autonomy-core`](https://github.com/zhangyukum/dsh-autonomy-core) 的 `directory` 数据源接口，与自动化插件共同使用。

> **定位**：核心自动化插件 `dsh-autonomy-core` 假设数据源稳定、只提供数据接口；本插件负责“**快速视频录制 → AI增强 → 高清扫描 → 数据导出**”这一段，供数据来源需要屏幕采集的用户选用。不包含选股/交易逻辑，不自动下单。

## 特性

- **capture_record（快速视频录制）**：按窗口标题定位可见窗口 → 滚轮逐屏截图，同时录制 `video.mp4`，写入 `manifest.json`（页码↔时间戳↔视频帧号）；两屏顶部区域相似先重试 2 次再判 `STALLED_OR_BOTTOM`；结束默认最小化窗口释放前台（`exitMode=minimize|close|none`）。
- **capture_enhance（AI增强）**：读取 `manifest.json` + `video.mp4`，对每页在其停留帧前后窗口内抽多候选帧、按拉普拉斯清晰度评分选最佳帧，再做 CLAHE 对比度 + Lanczos 超分放大（默认 2×）+ USM 锐化；输出 `enhanced/<tag>_pNNN.png` + `enhance_manifest.json`（记录来源帧/候选数/得分）。**本地确定性增强，非生成式模型，不伪造数据**。
- **capture_table（高清扫描→数据导出）**：读取 `manifest.json` + profile JSON（ROI、列中心 x、列正则、表头关键字、序号规则、唯一键、质量门）→ RapidOCR（可 `upscale` 高清放大；存在 `enhanced/` 时自动改用增强帧）→ 按行分组/列对齐 → 按序号去重取最高分 → 输出 `CSV + JSON + *_quality.json + RESULT_JSON`（`quality_pass` 可机器判定）。
- **capture_text**：单图高清 OCR（可选放大），返回块数/平均置信/低置信块与文本预览。
- **证据链保留**：原始截图、视频、增强帧、manifest、profile 全部保留（本插件不删除文件）。
- **纯本地**：无网络请求、无遥测、无账号、无密钥；不含个人路径或特定软件名硬编码。

## 安装与运行依赖

- DSH `>=0.4.0-rc.1 <0.5.0-0`，Node.js ≥18。
- Python ≥3.10 环境，安装：`pip install rapidocr onnxruntime pillow numpy opencv-python pywin32`（`capture_record` 需要 pywin32/opencv/numpy/Pillow；`capture_enhance` 需要 opencv/numpy/Pillow；`capture_table`/`capture_text` 需要 rapidocr+onnxruntime+Pillow）。
- 在插件配置 `cordis.patch.yml` 的 `config.python` 指定含上述依赖的 Python 路径（默认 `python`）；可选 `dataDir`、`runsDir`、`outDir`。
- 最近一次实测环境：RapidOCR 3.10.1 + onnxruntime 1.32.0 + Pillow 13 + numpy 2.5 + opencv 5.1 + pywin32（Windows）。

## 快速开始

1. **快速视频录制**（对用户授权的可见窗口；结束时默认最小化）：

```text
capture_record(tag="my_table_1d", windowTitle="我的软件窗口标题", pages=30, scroll=3, scrollRatioY=0.32, exitMode="minimize")
```

2. **AI增强**（离线、无需前台；录像多帧择优+超分+对比度/锐化）：

```text
capture_enhance(runDir="<runsDir>/my_table_1d", upscale=2.0, window=3)
```

3. **配置 profile**（示例见 `assets/profile.example.json`），字段说明：

| 字段 | 说明 |
|---|---|
| `roi` | 裁剪框 `[x1,y1,x2,y2]`（截图像素坐标，相对整窗） |
| `columns` | 列数组：`{name, x_center 或 x_ratio, pattern?}`；`pattern` 为正则校验（整格 fullmatch） |
| `header_keywords` | 表头行必须同时包含的关键词（用于定位表头） |
| `skip_keywords` | 命中任一关键词的行跳过（如重复表头） |
| `index_col` / `index_pattern` | 序号列下标与序号正则（默认 `\d{1,3}`） |
| `unique_key` | 可选：唯一键列下标（查重） |
| `require_contiguous_from_1` | 是否要求序号从 1 连续（默认 true） |
| `allow_empty` | 是否允许空单元（默认 false） |
| `low_conf_threshold` | 低置信阈值（默认 0.85，写入质量报告） |

4. **高清扫描 → 数据导出**（自动使用 `enhanced/` 增强帧；`useEnhanced=false` 可强制原始截图）：

```text
capture_table(runDir="<runsDir>/my_table_1d", profileFile="profile.json", outDir="<outDir>", upscale=2.0)
```

输出：`<outDir>/<tag>.csv`、`<outDir>/<tag>.json`、`<outDir>/<tag>_quality.json`，并返回 `RESULT_JSON`（`rows/cols/missing_count/quality_pass/frames_source` 等）。

5. **接入自动化插件**：把 `<outDir>` 配成 `dsh-autonomy-core` 的数据源并验证：

```text
autonomy_datasource(action="set", kind="directory", path="<outDir>", minFiles=1)
autonomy_datasource(action="check")
```

## 工具（4 个）

| 工具 | 作用 |
|---|---|
| `capture_record` | 快速视频录制：窗口滚动截图 + 同步录像 + manifest（需可见目标窗口，用户显式指定） |
| `capture_enhance` | AI增强：录像多帧清晰度择优 + 2×Lanczos 超分 + CLAHE 对比度 + USM 锐化（非生成式） |
| `capture_table` | 高清扫描与数据导出：按 profile 离线 OCR → 列对齐/去重 → 质量门 CSV+JSON |
| `capture_text` | 单图高清文本 OCR |

## 数据目录

- 默认 `~/.dsh/capture-export`（或插件配置 `dataDir`/环境变量 `CAPTURE_EXPORT_DATA_DIR`）。
- `runs/` 存录屏 run（`shots/*.png`、`video.mp4`、`manifest.json`、`enhanced/*.png` + `enhance_manifest.json`）；`out/` 存导出 CSV/JSON/质量报告。
- 插件心跳：`<dataDir>/_plugin_heartbeat.log`。

## 测试

- `node --check index.js`、`python -m py_compile scripts/ce_*.py` 通过。
- `node smoke_test.mjs` → **14 PASS / 0 FAIL**（4 工具注册 + systemPrompt；非存在窗口名 `NO_WINDOW rc=2` 安全返回；合成表图真实 OCR：正例 `quality_pass=true rows=3 cols=4`、缺序号负例 `quality_pass=false missing=1`；合成 mp4 录像 6 帧：即便停留帧更模糊，`capture_enhance` 选中更清晰邻帧 frame 3（候选 6）、`generative_ai=false`、输出 1000×420 PNG，`capture_table` 自动用增强帧导出 `quality_pass=true rows=3`；单图 OCR 找到 `HELLO/12345`）。

## 当前边界（如实）

- **“AI增强”为本地确定性图像增强**（多帧清晰度择优 + CLAHE 对比度 + Lanczos 超分 + USM 锐化），**不是生成式 AI 修补**，不凭空补字、不伪造数据；低置信仍以质量门标出，坏帧可从录像回帧复扫或人工复核。
- `capture_record` 需要 Windows 桌面可见窗口（pywin32）与用户授权；不会对未指定窗口操作；无桌面/无窗口环境仅能使用 `capture_enhance`/`capture_table`/`capture_text` 离线能力。
- 截图分辨率、DPI 缩放、字体与深色背景会影响 OCR，必须在 profile 中校准 ROI 与列中心并用质量门验收；`quality_pass=true` 仅代表该次单表满足 profile 规则。
- 不提供交易/下单/选股逻辑，不构成投资建议。

## 许可

MIT © 2026 煜坤仁兄
