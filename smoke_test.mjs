// smoke_test.mjs — mock ctx + real OCR smoke test for dsh-capture-export
// Tests: 3 tools registered, no-window capture guard (NO_WINDOW, no foreground action),
// synthetic table OCR end-to-end (positive + negative quality-gate case), single-image text OCR.
import { apply } from './index.js'
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, rmSync } from 'node:fs'
import { join, dirname, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

const __dirname = dirname(fileURLToPath(import.meta.url))
const WS = resolve(__dirname, '..', '..')
const PY = process.env.CAPTURE_EXPORT_PYTHON || 'python'
const PY_OK = existsSync(PY)
const tmp = mkdtempSync(join(WS, '_tmp_ce_smoke_'))
let pass = 0, fail = 0
const chk = (name, cond, detail = '') => { if (cond) { pass++; console.log(`PASS ${name} ${detail}`) } else { fail++; console.log(`FAIL ${name} ${detail}`) } }

const tools = new Map(); let promptSeen = false
const ctx = {
  systemPrompt: { section() { promptSeen = true } },
  tools: { register(t) { tools.set(t.name, t) } },
}
apply(ctx, { dataDir: tmp, python: PY_OK ? PY : 'python', runsDir: join(tmp, 'runs'), outDir: join(tmp, 'out') })
chk('4 tools registered', tools.size === 4, [...tools.keys()].join(','))
chk('systemPrompt section injected', promptSeen)
const call = async (name, args = {}) => {
  const t = tools.get(name); if (!t) throw new Error('missing tool ' + name)
  const r = await t.execute(args, {})
  return r && typeof r.result === 'string' ? r.result : JSON.stringify(r)
}

// 1) capture_record with non-existent window title must fail safely (NO_WINDOW, no GUI action)
const noWin = await call('capture_record', { tag: 'nowin', windowTitle: 'NO_SUCH_WINDOW_XYZ_9977', pages: 1, top: false, exitMode: 'none' })
chk('capture_record no window -> NO_WINDOW rc=2', noWin.includes('NO_WINDOW') && /rc=2/.test(noWin), noWin.slice(0, 80))

// 2) build synthetic table images with Pillow (ASCII only for deterministic OCR)
const makeTable = (pyFile) => {
  const script = `# -*- coding: utf-8 -*-
from PIL import Image, ImageDraw, ImageFont
import sys
rows = __ROWS__
img = Image.new('RGB', (500, 210), 'white')
d = ImageDraw.Draw(img)
try:
    font = ImageFont.truetype(r'C:\\Windows\\Fonts\\arial.ttf', 22)
except Exception:
    font = ImageFont.load_default()
xs = [40, 140, 260, 400]
headers = ['ID', 'CODE', 'NAME', 'VALUE']
for x, t in zip(xs, headers):
    d.text((x, 28), t, fill='black', font=font, anchor='mm')
y = 75
for r in rows:
    for x, t in zip(xs, [str(v) for v in r]):
        d.text((x, y), t, fill='black', font=font, anchor='mm')
    y += 42
img.save(sys.argv[1])
`
  const code = script.replace('__ROWS__', JSON.stringify(pyFile.rows))
  const py = join(tmp, pyFile.name + '.py')
  writeFileSync(py, code, 'utf8')
  const imgPath = join(tmp, pyFile.name + '.png')
  const r = spawnSync(PY_OK ? PY : 'python', ['-X', 'utf8', py, imgPath], { encoding: 'utf8', timeout: 30000 })
  if (r.status !== 0) console.log('makeTable err', r.stderr)
  return imgPath
}
const profile = {
  roi: [0, 0, 500, 210],
  columns: [
    { name: 'ID', x_center: 40, pattern: '\\d{1,3}' },
    { name: 'CODE', x_center: 140, pattern: '\\d{6}' },
    { name: 'NAME', x_center: 260, pattern: '[A-Z]{3,10}' },
    { name: 'VALUE', x_center: 400, pattern: '\\d+\\.\\d+' },
  ],
  header_keywords: ['ID', 'CODE', 'NAME'],
  skip_keywords: ['CODE'],
  index_col: 0, index_pattern: '\\d{1,3}', unique_key: 1,
  require_contiguous_from_1: true, allow_empty: false,
}
const profilePath = join(tmp, 'profile.json')
writeFileSync(profilePath, JSON.stringify(profile, null, 2), 'utf8')

function makeRun(tag, rows) {
  const runDir = join(tmp, 'runs', tag)
  mkdirSync(join(runDir, 'shots'), { recursive: true })
  const img = makeTable({ name: tag, rows })
  writeFileSync(join(runDir, 'shots', `${tag}_p001.png`), readFileSync(img))
  writeFileSync(join(runDir, 'manifest.json'), JSON.stringify({ tag, pages: [{ page: 1, file: `shots/${tag}_p001.png` }] }, null, 2), 'utf8')
  return runDir
}
const runOk = makeRun('synth_ok', [[1, '000001', 'ALPHA', '12.34'], [2, '000002', 'BRAVO', '23.45'], [3, '000003', 'CHARLIE', '34.56']])
const rOk = await call('capture_table', { runDir: runOk, profileFile: profilePath, outDir: join(tmp, 'out'), upscale: 2.0 })
console.log('TABLE_OK_OUT:', rOk.slice(0, 600))
let jOk = null
try { const m = /RESULT_JSON:(\{.*\})/s.exec(rOk); if (m) jOk = JSON.parse(m[1]) } catch {}
chk('capture_table positive run quality_pass=true', !!jOk && jOk.quality_pass === true, jOk ? `rows=${jOk.rows} cols=${jOk.cols} missing=${jOk.missing_count} fmtErr=${jOk.format_errors}` : rOk.slice(0, 200))
chk('capture_table rows=3 cols=4', !!jOk && jOk.rows === 3 && jOk.cols === 4, jOk ? `${jOk.rows}x${jOk.cols}` : '')
chk('capture_table CSV written', !!jOk && existsSync(jOk.csv) && readFileSync(jOk.csv, 'utf8').includes('ALPHA'))

const runBad = makeRun('synth_missing', [[1, '000001', 'ALPHA', '12.34'], [3, '000003', 'CHARLIE', '34.56']])
const rBad = await call('capture_table', { runDir: runBad, profileFile: profilePath, outDir: join(tmp, 'out'), upscale: 2.0 })
let jBad = null
try { const m = /RESULT_JSON:(\{.*\})/s.exec(rBad); if (m) jBad = JSON.parse(m[1]) } catch {}
chk('capture_table missing serial -> quality_pass=false', !!jBad && jBad.quality_pass === false && jBad.missing_count >= 1, jBad ? `missing=${jBad.missing_count} quality=${jBad.quality_pass}` : rBad.slice(0, 200))

// 2b) capture_enhance: video multi-frame sharpness selection + local HD enhancement -> capture_table uses enhanced frames
{
  const tag = 'synth_video'
  const runDir = makeRun(tag, [[1, '000001', 'ALPHA', '12.34'], [2, '000002', 'BRAVO', '23.45'], [3, '000003', 'CHARLIE', '34.56']])
  const shot = join(runDir, 'shots', `${tag}_p001.png`)
  const mk = `# -*- coding: utf-8 -*-
import cv2, numpy as np, sys
img = cv2.imread(r'${shot}')
if img is None: sys.exit(3)
h, w = img.shape[:2]
blur = cv2.GaussianBlur(img, (15, 15), 0)
vw = cv2.VideoWriter(r'${join(runDir, 'video.mp4')}', cv2.VideoWriter_fourcc(*'mp4v'), 8.0, (w, h))
frames = [blur, blur, blur, img, blur, blur]
for f in frames: vw.write(f)
vw.release()
print('VIDEO_OK frames', len(frames))
`
  const sp = join(tmp, 'mkvideo.py')
  writeFileSync(sp, mk, 'utf8')
  const rr = spawnSync(PY_OK ? PY : 'python', ['-X', 'utf8', sp], { encoding: 'utf8', timeout: 30000 })
  if (rr.status !== 0) console.log('mkvideo err', rr.stderr)
  const man = { tag,
    pages: [{ page: 1, file: `shots/${tag}_p001.png`, video_frame: 2, ts: 0, stalled_retry: 0 }],
    size: [500, 210], video: { file: 'video.mp4', frames_written: 6 } }
  writeFileSync(join(runDir, 'manifest.json'), JSON.stringify(man, null, 2), 'utf8')
  const rEnh = await call('capture_enhance', { runDir, upscale: 2.0, window: 3 })
  let jEnh = null
  try { const m = /RESULT_JSON:(\{.*\})/s.exec(rEnh); if (m) jEnh = JSON.parse(m[1]) } catch {}
  chk('capture_enhance ok from_video=1 pages=1', !!jEnh && jEnh.ok === true && jEnh.pages === 1 && jEnh.from_video === 1, jEnh ? `pages=${jEnh.pages} fromVideo=${jEnh.from_video}` : rEnh.slice(0, 200))
  const emPath = jEnh && jEnh.manifest
  let em = null
  try { if (emPath && existsSync(emPath)) em = JSON.parse(readFileSync(emPath, 'utf8')) } catch {}
  const p0 = em && em.pages && em.pages[0]
  chk('enhance picks sharpest neighbor frame (frame 3, not dwell 2)', !!p0 && p0.source_frame === 3 && p0.candidates >= 2, p0 ? `picked=${p0.source_frame} cand=${p0.candidates} score=${p0.score}` : '')
  chk('enhance manifest generative_ai=false + output 2x', !!em && em.generative_ai === false && !!p0 && p0.size[0] === 1000 && p0.size[1] === 420, em ? `genAI=${em.generative_ai} size=${p0 ? p0.size : ''}` : '')
  const enhFile = emPath ? join(dirname(emPath), p0.file) : ''
  chk('enhanced PNG written', !!enhFile && existsSync(enhFile), enhFile)
  const rVid = await call('capture_table', { runDir, profileFile: profilePath, outDir: join(tmp, 'out'), upscale: 1.0 })
  let jVid = null
  try { const m = /RESULT_JSON:(\{.*\})/s.exec(rVid); if (m) jVid = JSON.parse(m[1]) } catch {}
  chk('capture_table auto-uses enhanced frames -> quality_pass=true rows=3', !!jVid && jVid.quality_pass === true && jVid.rows === 3 && jVid.frames_source === 'enhanced' && existsSync(jVid.json || ''), jVid ? `rows=${jVid.rows} quality=${jVid.quality_pass} src=${jVid.frames_source}` : rVid.slice(0, 200))
}

// 3) single image text OCR
const imgAny = join(tmp, 'text_probe.png')
{
  const sc = `from PIL import Image, ImageDraw, ImageFont\ni=Image.new('RGB',(360,90),'white')\nd=ImageDraw.Draw(i)\ntry:\n f=ImageFont.truetype(r'C:\\\\Windows\\\\Fonts\\\\arial.ttf',28)\nexcept Exception:\n f=ImageFont.load_default()\nd.text((20,20),'HELLO 12345',fill='black',font=f)\ni.save(r'${imgAny}')\n`
  const p = join(tmp, 'mktext.py'); writeFileSync(p, sc, 'utf8')
  spawnSync(PY_OK ? PY : 'python', ['-X', 'utf8', p], { encoding: 'utf8', timeout: 30000 })
}
const rText = await call('capture_text', { input: imgAny, upscale: 2.0 })
chk('capture_text returns RESULT_JSON blocks', rText.includes('RESULT_JSON') && rText.includes('"blocks"'), rText.slice(0, 200))
let jT = null
try { const m = /RESULT_JSON:(\{.*\})/s.exec(rText); if (m) jT = JSON.parse(m[1]) } catch {}
chk('capture_text finds text HELLO/12345', !!jT && /HELLO|12345/.test(jT.preview || ''), jT ? jT.preview : '')

console.log(`\nSMOKE RESULT: ${pass} PASS / ${fail} FAIL`)
try { rmSync(tmp, { recursive: true, force: true }) } catch {}
process.exit(fail === 0 ? 0 : 9)
