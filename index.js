// dsh-capture-export — 快速视频录制→AI增强→高清扫描→数据导出插件（通用版，DeepSeek Harness 插件）
// 能力：窗口滚动截图+同步录像 → 录像多帧择优+本地高清增强(AI增强,非生成式) → 按 profile 高清 OCR/列对齐/去重/质量门导出 CSV/JSON → 可接入 dsh-autonomy-core 的数据源接口。
// 安全：纯本地；不删原始截图/录像；不自动下单；不联网；仅对用户显式指定的窗口做前台滚动截图。
import { appendFileSync, existsSync, mkdirSync } from 'node:fs'
import { join, dirname, isAbsolute, resolve } from 'node:path'
import { homedir } from 'node:os'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

export const name = 'dsh-capture-export'
export const inject = ['tools', 'systemPrompt']

const PLUGIN_DIR = dirname(fileURLToPath(import.meta.url))
const SCRIPTS_DIR = join(PLUGIN_DIR, 'scripts')

function beat(logFile, msg) { try { appendFileSync(logFile, `${new Date().toISOString()} ${msg}\n`, 'utf8') } catch {} }
function dslToJsonSchema(dsl) {
  const properties = {}; const required = []
  for (const [k, v] of Object.entries(dsl || {})) {
    properties[k] = { type: (v && v.type) || 'string', description: (v && v.description) || '' }
    if (v && v.required) required.push(k)
  }
  const out = { type: 'object', properties, additionalProperties: false }
  if (required.length) out.required = required
  return out
}
function defineSimpleTool(o) {
  const tool = {
    name: o.name,
    description: o.description,
    parameters: dslToJsonSchema(o.parameters),
    output: { schema: o.output.schema, render: o.output.render },
    async execute(args, exec) { return o.execute(args, exec) },
  }
  if (o.isConcurrencySafe) tool.isConcurrencySafe = o.isConcurrencySafe
  return tool
}

export function apply(ctx, config = {}) {
  const dataDir = (config && config.dataDir) ? String(config.dataDir) : (process.env.CAPTURE_EXPORT_DATA_DIR || join(homedir(), '.dsh', 'capture-export'))
  try { mkdirSync(dataDir, { recursive: true }) } catch {}
  const heartbeat = join(dataDir, '_plugin_heartbeat.log')
  const python = (config && config.python) ? String(config.python) : (process.env.CAPTURE_EXPORT_PYTHON || 'python')
  const defaultRunsDir = (config && config.runsDir) ? String(config.runsDir) : join(dataDir, 'runs')
  const defaultOutDir = (config && config.outDir) ? String(config.outDir) : join(dataDir, 'out')
  beat(heartbeat, `APPLY dataDir=${dataDir} python=${python}`)

  const absPath = (p, base) => { const s = String(p || ''); return isAbsolute(s) ? s : resolve(base || dataDir, s) }
  const runScript = (script, args, timeoutMs = 120000) => {
    const sp = join(SCRIPTS_DIR, script)
    if (!existsSync(sp)) return { rc: -1, out: `MISSING script ${sp}` }
    const r = spawnSync(python, ['-X', 'utf8', sp, ...args], {
      encoding: 'utf8', timeout: timeoutMs,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' }, maxBuffer: 16 * 1024 * 1024,
    })
    if (r.error) return { rc: 9, out: `EXC ${String(r.error.message || r.error)}` }
    const out = `${r.stdout || ''}${r.stderr ? '\n[stderr] ' + r.stderr : ''}`.trim()
    return { rc: r.status === null ? 9 : r.status, out }
  }
  const tail = (s, n = 4000) => String(s || '').slice(-n)

  const textOut = {
    schema: { type: 'object', properties: { result: { type: 'string' } }, required: ['result'], additionalProperties: false },
    render: (_a, v) => [{ type: 'text', text: v.result }],
  }

  try {
    if (ctx && ctx.systemPrompt && typeof ctx.systemPrompt.section === 'function') {
      ctx.systemPrompt.section({
        name: 'capture-export',
        order: 48,
        title: '数据源录制导出（dsh-capture-export）',
        text: 'dsh-capture-export 是 量化交易和无法后台静默工作的多软件同时工作出现抢前台拿数据时必备的武器，快速录像-高清扫描→数据导出插件：把软件界面里的表格，通过“边滚动边录像 + 多帧择优本地高清增强 + profile 驱动 OCR 列对齐去重”，变成可验收的 CSV/JSON 数据文件。用于需要"快速视频录制→AI增强→高清扫描→数据导出"的用户（可选辅助插件）：capture_record（窗口滚动截图+同步录像+manifest）、capture_enhance（录像多帧清晰度择优+CLAHE对比度+Lanczos 2×超分+USM锐化，非生成式AI，不伪造数据）、capture_table（按 profile ROI/列定义高清 OCR→去重→质量门 CSV/JSON）、capture_text（单图高清 OCR）。导出目录可直接接入 dsh-autonomy-core 的 directory 数据源接口。不删原始截图/录像；需要可见目标窗口与含 opencv/rapidocr/onnxruntime 的 Python 环境；不自动下单、不联网。',
      })
    }
  } catch {}

  if (!ctx || !ctx.tools || typeof ctx.tools.register !== 'function') { beat(heartbeat, 'SKIP no tools'); return }

  ctx.tools.register(defineSimpleTool({
    name: 'capture_record',
    description: '窗口滚动截图 + 同步录像 + manifest（证据链）。按 windowTitle 定位可见窗口（需用户确认授权操作的目标窗口），滚轮点取窗口上部 scrollRatioY，逐屏截图并同时录 video.mp4；两屏顶部 compareTopRatio 区域 99.5% 相同先重试 2 次再判 STALLED_OR_BOTTOM；结束默认最小化窗口释放前台（exitMode=minimize|close|none）。产出：<outDir>/<tag>/shots/*.png + video.mp4 + manifest.json。需要 pywin32/Pillow/numpy/opencv-python。',
    parameters: {
      tag: { type: 'string', description: '本次运行标签（目录名）', required: true },
      windowTitle: { type: 'string', description: '目标窗口标题子串（可见窗口）', required: true },
      requireTitle: { type: 'string', description: '可选：标题必须同时包含的额外关键字（防错窗）' },
      outDir: { type: 'string', description: '输出根目录（默认 runsDir）' },
      pages: { type: 'number', description: '最多截几页（默认30）' },
      scroll: { type: 'number', description: '每次滚轮格数（默认3）' },
      scrollRatioY: { type: 'number', description: '滚轮点相对窗口高度比例（默认0.32，主表上部）' },
      top: { type: 'boolean', description: '是否先滚回顶部（默认true）' },
      exitMode: { type: 'string', description: '结束后窗口处理：minimize（默认）| close | none' },
    },
    output: textOut,
    isConcurrencySafe: () => true,
    async execute(args = {}) {
      if (!args.tag || !args.windowTitle) return { result: '缺少 tag 或 windowTitle' }
      const outRoot = args.outDir ? absPath(args.outDir) : defaultRunsDir
      const argv = ['--tag', String(args.tag), '--window-title', String(args.windowTitle), '--out-dir', outRoot,
        '--pages', String(args.pages || 30), '--scroll', String(args.scroll || 3),
        '--scroll-ratio-y', String(args.scrollRatioY || 0.32), '--top', args.top === false ? '0' : '1',
        '--exit-mode', String(args.exitMode || 'minimize')]
      if (args.requireTitle) argv.push('--require-title', String(args.requireTitle))
      const r = runScript('ce_capture.py', argv, 180000)
      return { result: `capture rc=${r.rc}\n${tail(r.out)}` }
    },
  }))

  ctx.tools.register(defineSimpleTool({
    name: 'capture_enhance',
    description: 'AI增强（本地确定性高清增强，非生成式）：读取 capture_record 的 run 目录与同步录像 video.mp4，对每页在其停留帧前后窗口内抽多帧、按拉普拉斯清晰度评分选最佳帧，再做 CLAHE 对比度 + Lanczos 超分放大（默认2×）+ USM 锐化，输出 <outDir>/<tag>_pNNN.png 与 enhance_manifest.json（记录来源帧/候选数/得分）。原截图与录像保留；单图/缺录像回退增强原截图。需要 opencv-python/numpy/Pillow。',
    parameters: {
      runDir: { type: 'string', description: 'capture_record 产物 run 目录（含 manifest.json/video.mp4）', required: true },
      outDir: { type: 'string', description: '增强输出目录（默认 <runDir>/enhanced）' },
      upscale: { type: 'number', description: '超分放大倍数（默认2.0）' },
      window: { type: 'number', description: '每页在停留帧前后各取多少候选帧（默认3）' },
      sharpen: { type: 'number', description: 'USM 锐化强度（默认1.0，0关闭）' },
      clahe: { type: 'number', description: 'CLAHE 对比度 clipLimit（默认2.0，0关闭）' },
    },
    output: textOut,
    isConcurrencySafe: () => true,
    async execute(args = {}) {
      if (!args.runDir) return { result: '缺少 runDir' }
      const argv = ['--run-dir', absPath(args.runDir), '--upscale', String(args.upscale || 2.0),
        '--window', String(args.window === undefined ? 3 : args.window),
        '--sharpen', String(args.sharpen === undefined ? 1.0 : args.sharpen),
        '--clahe', String(args.clahe === undefined ? 2.0 : args.clahe)]
      if (args.outDir) argv.push('--out-dir', absPath(args.outDir))
      const r = runScript('ce_enhance.py', argv, 300000)
      return { result: `enhance rc=${r.rc}\n${tail(r.out)}` }
    },
  }))

  ctx.tools.register(defineSimpleTool({
    name: 'capture_table',
    description: '按 profile（ROI/列中心/关键字/正则/质量门规则）对 capture_record 的 run 目录做离线高清 OCR → 列对齐 → 按序号去重（取最高分）→ 质量门 CSV + JSON + quality.json；若 run 目录下有 capture_enhance 产出的 enhanced/ 则自动改用增强帧（也可用 enhancedDir 指定、useEnhanced=false 关闭）；不占前台、不改源图。profileFile 指向 JSON（字段见 README/assets/profile.example.json）。需要含 rapidocr+onnxruntime 的 Python 环境。',
    parameters: {
      runDir: { type: 'string', description: 'capture_record 产物 run 目录（含 manifest.json）', required: true },
      profileFile: { type: 'string', description: 'profile JSON 文件路径', required: true },
      outDir: { type: 'string', description: '输出目录（默认 outDir）' },
      upscale: { type: 'number', description: 'OCR 前放大倍数（默认1.0，建议2.0）' },
      roi: { type: 'string', description: '可选覆盖 ROI：x1,y1,x2,y2（需与列中心匹配）' },
      maxPages: { type: 'number', description: '可选：最多处理前 N 页' },
      enhancedDir: { type: 'string', description: '可选：capture_enhance 输出目录（默认自动检测 <runDir>/enhanced）' },
      useEnhanced: { type: 'boolean', description: '是否使用增强帧（默认 true；false 强制用原始截图）' },
    },
    output: textOut,
    isConcurrencySafe: () => true,
    async execute(args = {}) {
      if (!args.runDir || !args.profileFile) return { result: '缺少 runDir 或 profileFile' }
      const outDir = args.outDir ? absPath(args.outDir) : defaultOutDir
      const argv = ['--run-dir', absPath(args.runDir), '--profile', absPath(args.profileFile), '--out-dir', outDir,
        '--upscale', String(args.upscale || 1.0)]
      if (args.roi) argv.push('--roi', String(args.roi))
      if (args.maxPages) argv.push('--max-pages', String(args.maxPages))
      if (args.enhancedDir) argv.push('--enhanced-dir', absPath(args.enhancedDir))
      if (args.useEnhanced === false) argv.push('--no-enhanced')
      const r = runScript('ce_table.py', argv, 600000)
      return { result: `table rc=${r.rc}\n${tail(r.out)}` }
    },
  }))

  ctx.tools.register(defineSimpleTool({
    name: 'capture_text',
    description: '单图高清 OCR（RapidOCR，可选 upscale 放大增强）：返回块数/平均置信/低置信块与文本预览，可保存完整 JSON。',
    parameters: {
      input: { type: 'string', description: '图片路径', required: true },
      upscale: { type: 'number', description: '放大倍数（默认1.0，建议2.0）' },
      outJson: { type: 'string', description: '可选：完整结果保存 JSON 路径' },
    },
    output: textOut,
    isConcurrencySafe: () => true,
    async execute(args = {}) {
      if (!args.input) return { result: '缺少 input' }
      const argv = ['--input', absPath(args.input), '--upscale', String(args.upscale || 1.0)]
      if (args.outJson) argv.push('--out-json', absPath(args.outJson))
      const r = runScript('ce_text.py', argv, 120000)
      return { result: `text rc=${r.rc}\n${tail(r.out)}` }
    },
  }))

  beat(heartbeat, 'OK 4 tools registered')
}
