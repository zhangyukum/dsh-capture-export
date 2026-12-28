# Changelog

## [1.1.1] - 2026-12-29

### Changed
- 定位文案统一为：dsh-capture-export 是 DeepSeek Harness 的快速视频录制→AI增强→高清扫描→数据导出插件：把软件界面里的表格，通过“边滚动边录像 + 多帧择优本地高清增强 + profile 驱动 OCR 列对齐去重”，变成可验收的 CSV/JSON 数据文件。

## [1.1.0] - 2026-12-29

### Added
- `capture_enhance`（AI增强，本地确定性非生成式）：从同步录像按页抽多候选帧 → 拉普拉斯清晰度评分选最佳帧 → CLAHE 对比度 + Lanczos 2× 超分 + USM 锐化 → 输出 `enhanced/*.png` + `enhance_manifest.json`（来源帧/候选数/得分/`generative_ai=false`）。
- `capture_table` 新增 `enhancedDir` / `useEnhanced` 参数；存在 `enhanced/enhance_manifest.json` 时自动改用增强帧，并新增导出 `<tag>.json`（列名→值），`RESULT_JSON` 增加 `frames_source`/`enhanced_pages`。
- 冒烟测试扩至 14 项：真实 mp4 6 帧择优（选 frame 3 而非更模糊停留帧 2）→ 增强 2× → 自动用增强帧 OCR 导出 `quality_pass=true`。
- 定位统一为“快速视频录制→AI增强→高清扫描→数据导出插件”。

## [1.0.0] - 2026-12-29

### Added
- 通用版 dsh-capture-export：数据源录制→高清 OCR→扫描导出插件。
- `capture_record`：按 profile 参数（窗口标题、滚动比例、页数、重叠重试、结束最小化/关闭/无）做窗口滚动截图 + 同步录像 + manifest 证据链。
- `capture_table`：按 profile（ROI、列中心、表头关键字、列正则、序号/唯一键规则、质量门）离线 RapidOCR（支持 upscale）→ 列对齐 → 按序号去重 → CSV + quality.json + RESULT_JSON。
- `capture_text`：单图高清 OCR（可选 upscale，输出完整 JSON）。
- 提供 `assets/profile.example.json` profile 模板。
- 纯本地零网络零遥测；不删除原始截图/录像；无个人路径、无特定软件名硬编码。
