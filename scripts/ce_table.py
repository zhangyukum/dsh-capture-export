# -*- coding: utf-8 -*-
"""ce_table.py — generic table OCR from a capture run using a profile JSON.
Usage: python ce_table.py --run-dir <dir with manifest.json> --profile profile.json [--out-dir DIR] [--upscale 2.0] [--roi x1,y1,x2,y2]
Profile schema:
{
  "roi": [x1,y1,x2,y2],
  "columns": [
    {"name":"序号","x_center":22.5,"pattern":"\\d{1,3}"},
    {"name":"代码","x_center":65.5,"pattern":"\\d{6}"},
    ...
  ],
  "header_keywords": ["序号","名称"],
  "skip_keywords": ["序号","名称"],
  "index_col": 0,
  "index_pattern": "\\d{1,3}",
  "unique_key": 1,
  "require_contiguous_from_1": true,
  "allow_empty": false
}
Depends on: Pillow + rapidocr (+ onnxruntime). No foreground use / no file deletion."""
import os, sys, json, re, argparse, csv as _csv
from collections import defaultdict


def group_rows(boxes, y_tol_ratio=0.6, min_tol=5):
    boxes = sorted(boxes, key=lambda b: b['y'])
    rows, cur = [], []
    for b in boxes:
        if not cur:
            cur = [b]
            continue
        cy = sum(x['y'] for x in cur) / len(cur)
        if abs(b['y'] - cy) <= max(min_tol, b['h'] * y_tol_ratio):
            cur.append(b)
        else:
            rows.append(cur)
            cur = [b]
    if cur:
        rows.append(cur)
    for r in rows:
        r.sort(key=lambda x: x['x1'])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--profile', default='')
    ap.add_argument('--profile-json', default='')
    ap.add_argument('--out-dir', default='')
    ap.add_argument('--upscale', type=float, default=1.0)
    ap.add_argument('--roi', default='', help='optional override x1,y1,x2,y2 (must match profile centers)')
    ap.add_argument('--max-pages', type=int, default=0)
    ap.add_argument('--enhanced-dir', default='', help='optional dir with enhance_manifest.json + enhanced PNGs')
    ap.add_argument('--no-enhanced', action='store_true', help='ignore <run_dir>/enhanced even if present')
    args = ap.parse_args()

    if args.profile_json:
        prof = json.loads(args.profile_json)
    elif args.profile:
        prof = json.load(open(args.profile, encoding='utf-8'))
    else:
        print('NEED_PROFILE'); return 2

    from PIL import Image
    from rapidocr import RapidOCR

    roi = tuple(int(x) for x in (args.roi.split(',') if args.roi else prof.get('roi', [0, 0, 0, 0])))
    cols = prof.get('columns') or []
    if not cols:
        print('PROFILE_NO_COLUMNS'); return 2
    col_names = [str(c.get('name') or f'col{i}') for i, c in enumerate(cols)]
    w_roi = roi[2] - roi[0]
    col_centers = []
    for c in cols:
        if c.get('x_center') is not None:
            col_centers.append(float(c['x_center']))
        elif c.get('x_ratio') is not None:
            col_centers.append(float(c['x_ratio']) * w_roi)
        else:
            print('PROFILE_COLUMN_NO_X', c.get('name'))
            return 2
    header_keywords = prof.get('header_keywords') or []
    skip_keywords = prof.get('skip_keywords') or []
    index_col = int(prof.get('index_col', 0))
    index_pattern = prof.get('index_pattern', r'\d{1,3}')
    unique_key = prof.get('unique_key')
    require_contiguous = bool(prof.get('require_contiguous_from_1', True))
    allow_empty = bool(prof.get('allow_empty', False))
    low_conf_thr = float(prof.get('low_conf_threshold', 0.85))

    run_dir = args.run_dir
    up = max(1.0, float(args.upscale))
    out_dir = args.out_dir or os.path.join(os.getcwd(), 'capture_out')
    os.makedirs(out_dir, exist_ok=True)
    man = json.load(open(os.path.join(run_dir, 'manifest.json'), encoding='utf-8'))
    tag = man.get('tag') or 'run'
    pages = man.get('pages') or []
    if args.max_pages:
        pages = pages[:args.max_pages]
    enh_dir = args.enhanced_dir
    if not enh_dir and not args.no_enhanced:
        cand = os.path.join(run_dir, 'enhanced')
        if os.path.exists(os.path.join(cand, 'enhance_manifest.json')):
            enh_dir = cand
    enh_map = {}
    enh_up = 1.0
    if enh_dir:
        em_path = os.path.join(enh_dir, 'enhance_manifest.json')
        if os.path.exists(em_path):
            try:
                em = json.load(open(em_path, encoding='utf-8'))
                enh_map = {int(p['page']): p['file'] for p in em.get('pages', []) if p.get('file')}
                enh_up = float(em.get('upscale') or 1.0)
            except Exception:
                enh_map = {}

    eng = RapidOCR()
    records = defaultdict(list)
    page_summary = []
    low_blocks = []
    conflicts = []
    no_serial_rows = 0

    for pg in pages:
        if pg.get('note') == 'stalled_or_bottom':
            continue
        img_path = os.path.join(run_dir, pg['file'])
        if pg.get('page') in enh_map:
            img_path = os.path.join(enh_dir, enh_map[pg.get('page')])
        im0 = Image.open(img_path).convert('RGB')
        sx = sy = 1.0
        orig_size = man.get('size')
        if isinstance(orig_size, list) and len(orig_size) == 2 and orig_size[0] and orig_size[1]:
            sx = im0.width / float(orig_size[0])
            sy = im0.height / float(orig_size[1])
        elif pg.get('page') in enh_map:
            sx = sy = enh_up
        box = (int(roi[0] * sx), int(roi[1] * sy), int(roi[2] * sx), int(roi[3] * sy))
        im = im0.crop(box)
        if up > 1.0:
            im = im.resize((int(im.width * up), int(im.height * up)), Image.LANCZOS)
        res = eng(im)
        boxes = []
        for box, txt, sc in zip(res.boxes, res.txts, res.scores):
            xs = [float(p[0]) / (up * sx) for p in box]
            ys = [float(p[1]) / (up * sy) for p in box]
            b = {'t': str(txt).strip(), 'x1': min(xs), 'x2': max(xs), 'y': (min(ys) + max(ys)) / 2,
                 'h': max(ys) - min(ys), 's': float(sc)}
            boxes.append(b)
            if b['s'] < low_conf_thr:
                low_blocks.append({'page': pg.get('page'), 'text': b['t'], 's': round(b['s'], 3)})
        rows = group_rows(boxes)
        hdr = None
        for r in rows:
            joined = ''.join(x['t'].strip() for x in r)
            if header_keywords and all(k in joined for k in header_keywords):
                hdr = r
                break
        if hdr is None:
            page_summary.append({'page': pg.get('page'), 'header': False, 'rows': len(rows)})
            continue
        serials = []
        for r in rows:
            joined_r = ''.join(x['t'].strip() for x in r)
            if r is hdr or (skip_keywords and any(k in joined_r for k in skip_keywords)):
                continue
            cells = [x['t'].strip() for x in r]
            if not cells:
                continue
            serial = None
            for c in cells:
                if re.fullmatch(index_pattern, c or ''):
                    serial = int(c)
                    break
            if serial is None:
                no_serial_rows += 1
                continue
            serials.append(serial)
            slots = [[] for _ in cols]
            for x in r:
                cx = (x['x1'] + x['x2']) / 2
                j = min(range(len(col_centers)), key=lambda k: abs(cx - col_centers[k]))
                slots[j].append(x)
            vals = []
            for arr in slots:
                arr.sort(key=lambda z: z['x1'])
                vals.append(' '.join(z['t'].strip() for z in arr))
            if index_col < len(vals):
                vals[index_col] = str(serial)
            score = sum(x['s'] for x in r) / max(1, len(r))
            records[serial].append({'vals': vals, 'score': score, 'page': pg.get('page')})
        page_summary.append({'page': pg.get('page'), 'header': True, 'rows': len(rows),
                             'serials': serials, 'low_conf': sum(1 for b in boxes if b['s'] < low_conf_thr)})

    final = {}
    for serial, cands in sorted(records.items()):
        cands.sort(key=lambda c: (-c['score'], -sum(1 for v in c['vals'] if v)))
        best = cands[0]
        final[serial] = best
        if len(cands) > 1:
            uniq = {tuple(c['vals']) for c in cands}
            if len(uniq) > 1:
                conflicts.append({'serial': serial, 'n': len(cands), 'n_variants': len(uniq),
                                  'picked_page': best['page'], 'picked_score': round(best['score'], 3)})
    max_serial = max(records) if records else 0
    missing = [i for i in range(1, max_serial + 1) if i not in records] if require_contiguous else []

    csv_path = os.path.join(out_dir, tag + '.csv')
    ordered = sorted(final)
    rows_out = []
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = _csv.writer(f)
        w.writerow(col_names)
        for serial in ordered:
            vals = final[serial]['vals']
            vals = (vals + [''] * len(cols))[:len(cols)]
            rows_out.append(vals)
            w.writerow(vals)
    json_path = os.path.join(out_dir, tag + '.json')
    json.dump({'columns': col_names, 'rows': [dict(zip(col_names, r)) for r in rows_out]},
              open(json_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    # quality gate: per-column pattern checks + optional unique key + emptiness + contiguous serials
    fmt_bad = []
    for ci, c in enumerate(cols):
        pat = c.get('pattern')
        if not pat:
            continue
        bad = [(r[index_col] if index_col < len(r) else '', r[ci]) for r in rows_out if not re.fullmatch(pat, r[ci] or '')]
        if bad:
            fmt_bad.append({'col': col_names[ci], 'count': len(bad), 'samples': bad[:5]})
    dup_key = []
    if unique_key is not None and int(unique_key) < len(cols):
        seen = {}
        for r in rows_out:
            k = r[int(unique_key)]
            seen[k] = seen.get(k, 0) + 1
        dup_key = [k for k, n in seen.items() if n > 1 and k]
    empty_cells = [(r[index_col], i) for r in rows_out for i, c in enumerate(r) if not (c or '').strip()]
    total_fmt = sum(x['count'] for x in fmt_bad)
    quality_pass = bool(rows_out) and not missing and total_fmt == 0 and len(dup_key) == 0 \
        and (allow_empty or len(empty_cells) == 0) and (not require_contiguous or ordered[0] == 1)

    qual = {'tag': tag, 'run_dir': run_dir, 'roi': list(roi), 'upscale': up,
            'columns': col_names, 'pages_used': len(page_summary), 'page_summary': page_summary,
            'unique_serials': len(records), 'serial_min': min(records) if records else None,
            'serial_max': max_serial, 'missing': missing, 'no_serial_rows': no_serial_rows,
            'low_conf_blocks': len(low_blocks), 'low_conf_samples': low_blocks[:30],
            'conflicts': conflicts, 'format_errors': fmt_bad, 'duplicate_keys': dup_key[:10],
            'empty_cells': len(empty_cells), 'quality_pass': quality_pass, 'csv': csv_path}
    qpath = os.path.join(out_dir, tag + '_quality.json')
    json.dump(qual, open(qpath, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    summary = {'ok': True, 'tag': tag, 'csv': csv_path, 'json': json_path, 'quality_json': qpath,
               'enhanced_pages': len(enh_map), 'frames_source': 'enhanced' if enh_map else 'shots',
               'rows': len(rows_out), 'cols': len(cols),
               'serial_min': min(records) if records else None, 'serial_max': max_serial,
               'missing_count': len(missing), 'missing': missing[:30],
               'low_conf': len(low_blocks), 'conflicts': len(conflicts),
               'format_errors': total_fmt, 'duplicate_keys': len(dup_key),
               'empty_cells': len(empty_cells), 'quality_pass': quality_pass, 'upscale': up}
    print('RESULT_JSON:' + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except Exception as e:
        print('TABLE_ERROR', e)
        sys.exit(9)
