## Add plugin: dsh-capture-export

**Repo:** https://github.com/zhangyukum/dsh-capture-export
**Release:** https://github.com/zhangyukum/dsh-capture-export/releases/tag/v1.1.2
**Category:** workflow

### 简介
dsh-capture-export 是 量化交易和无法后台静默工作的多软件同时工作出现抢前台拿数据时必备的武器，快速录像-高清扫描→数据导出插件：把软件界面里的表格，通过“边滚动边录像 + 多帧择优本地高清增强 + profile 驱动 OCR 列对齐去重”，变成可验收的 CSV/JSON 数据文件。

给需要“录屏保存后获取表格数据”的用户准备：窗口滚动截图 + 同步录像证据链 → 录像多帧清晰度择优 + 本地高清增强 → profile 驱动高清 OCR 对齐/去重/质量门 → 导出 CSV/JSON，导出目录可直接接入 `dsh-autonomy-core` 的 directory 数据源接口。

### 功能（4 个工具）
- `capture_record`：快速视频录制——按窗口标题滚动截图 + 同步录像 + manifest（页码↔时间戳↔视频帧号）；重叠先重试2次再判 STALLED_OR_BOTTOM；结束默认最小化释放前台
- `capture_enhance`：AI增强——读取录像对每页抽多候选帧、按拉普拉斯清晰度评分选最佳帧，再 CLAHE 对比度 + Lanczos 超分放大（默认2×）+ USM 锐化；输出 enhanced/*.png + enhance_manifest.json（来源帧/候选数/得分，`generative_ai=false`，本地确定性不伪造数据）
- `capture_table`：高清扫描与数据导出——按 profile JSON（ROI、列中心、表头关键字、列正则、序号/唯一键、质量门）RapidOCR 支持 upscale，自动采用 enhanced/ 增强帧；列对齐 → 按序号去重 → CSV + JSON + quality.json + RESULT_JSON
- `capture_text`：单图高清 OCR（块数/平均置信/低置信块/预览）
- 纯本地零网络零遥测；不删除原始截图/录像/增强帧；无个人路径与特定软件硬编码

### 测试
- `node smoke_test.mjs` → **14 PASS / 0 FAIL**（4 工具注册；非存在窗口 NO_WINDOW rc=2；合成表图真实 OCR 正例 quality_pass=true rows=3 cols=4、缺序号负例 quality_pass=false missing=1；合成 mp4 6 帧即使停留帧更糊仍选中清晰邻帧 frame 3（候选6）、增强输出 1000×420、自动用增强帧 OCR 导出 quality_pass=true；单图 OCR 识别 HELLO/12345）
- Python 依赖：`rapidocr onnxruntime pillow numpy opencv-python pywin32`（README 列明）

### 边界
- “AI增强”为本地确定性图像增强（多帧择优+CLAHE+Lanczos超分+USM锐化），**非生成式模型**、不凭空补字不伪造数据；低置信由质量门标出可回帧复扫或人工复核
- `capture_record` 需用户授权可见窗口；不提供交易/选股逻辑；不自动下单
