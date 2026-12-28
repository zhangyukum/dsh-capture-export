# -*- coding: utf-8 -*-
"""ce_enhance.py — AI-style HD enhancement for a capture run (local, deterministic; no generative fabrication).

For each page in <run_dir>/manifest.json, picks the sharpest frame from the synchronized video around the
page's dwell frame, then applies local HD enhancement: CLAHE contrast (Y channel), Lanczos upscale,
and unsharp mask. Writes enhanced/<tag>_pNNN.png + enhance_manifest.json. Original shots/video are kept.

Usage: python ce_enhance.py --run-dir <dir with manifest.json> [--out-dir <run>/enhanced]
       [--upscale 2.0] [--window 3] [--sharpen 1.0] [--clahe 2.0]
Requires: opencv-python, numpy, Pillow. No foreground use / no file deletion / no network.
"""
import os, sys, json, argparse


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--out-dir', default='')
    ap.add_argument('--upscale', type=float, default=2.0)
    ap.add_argument('--window', type=int, default=3, help='candidate frames on each side of dwell frame')
    ap.add_argument('--sharpen', type=float, default=1.0, help='unsharp mask strength (0 disables)')
    ap.add_argument('--clahe', type=float, default=2.0, help='CLAHE clipLimit (<=0 disables)')
    args = ap.parse_args()

    import cv2
    import numpy as np
    from PIL import Image

    run_dir = args.run_dir
    mpath = os.path.join(run_dir, 'manifest.json')
    if not os.path.exists(mpath):
        print('NO_MANIFEST', mpath)
        return 2
    man = json.load(open(mpath, encoding='utf-8'))
    tag = man.get('tag') or 'run'
    pages = man.get('pages') or []
    if not pages:
        print('NO_PAGES')
        return 2
    out_dir = args.out_dir or os.path.join(run_dir, 'enhanced')
    os.makedirs(out_dir, exist_ok=True)
    video_rel = (man.get('video') or {}).get('file') or 'video.mp4'
    video_path = os.path.join(run_dir, video_rel)
    up = max(1.0, float(args.upscale))

    def enhance_frame(bgr):
        ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
        y, cr, cb = cv2.split(ycrcb)
        if args.clahe and args.clahe > 0:
            clahe = cv2.createCLAHE(clipLimit=float(args.clahe), tileGridSize=(8, 8))
            y = clahe.apply(y)
        ycrcb = cv2.merge([y, cr, cb])
        out = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2BGR)
        if up > 1.0:
            out = cv2.resize(out, (int(out.shape[1] * up), int(out.shape[0] * up)), interpolation=cv2.INTER_LANCZOS4)
        if args.sharpen and args.sharpen > 0:
            blur = cv2.GaussianBlur(out, (0, 0), 1.2)
            out = cv2.addWeighted(out, 1.0 + float(args.sharpen) * 0.6, blur, -float(args.sharpen) * 0.6, 0)
        return out

    def score_frame(bgr):
        g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(g, cv2.CV_64F).var())

    def save_bgr_png(bgr, path):
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        Image.fromarray(rgb).save(path, 'PNG')

    frames = []
    total = 0
    if os.path.exists(video_path):
        cap = cv2.VideoCapture(video_path)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        for i in range(total):
            ok, fr = cap.read()
            if not ok:
                break
            frames.append(fr)
        cap.release()
    total = len(frames)
    video_ok = total > 0

    out_pages = []
    used_video = 0
    used_shot = 0
    for idx, pg in enumerate(pages):
        if pg.get('note') == 'stalled_or_bottom':
            continue
        page_no = int(pg.get('page') or (idx + 1))
        shot_rel = pg.get('file') or ''
        shot_path = os.path.join(run_dir, shot_rel) if shot_rel else ''
        chosen = None
        chosen_frame = None
        cand_n = 0
        f = pg.get('video_frame')
        if video_ok and isinstance(f, (int, float)):
            f = int(f)
            lo = max(0, f - args.window)
            hi = min(total - 1, f + args.window)
            if idx > 0 and isinstance(pages[idx - 1].get('video_frame'), (int, float)):
                pf = int(pages[idx - 1]['video_frame'])
                lo = max(lo, (pf + f) // 2)
            if idx + 1 < len(pages) and isinstance(pages[idx + 1].get('video_frame'), (int, float)):
                nf = int(pages[idx + 1]['video_frame'])
                hi = min(hi, (f + nf + 1) // 2)
            hi = max(hi, min(total - 1, f))
            lo = min(lo, f)
            best_s = -1.0
            for k in range(lo, hi + 1):
                if k < 0 or k >= total:
                    continue
                s = score_frame(frames[k])
                cand_n += 1
                if s > best_s:
                    best_s = s
                    chosen = frames[k]
                    chosen_frame = k
        if chosen is not None:
            used_video += 1
            src = 'video'
        else:
            used_shot += 1
            src = 'shot'
            if shot_path and os.path.exists(shot_path):
                bgr = cv2.imread(shot_path)
                chosen = bgr
            if chosen is None:
                out_pages.append({'page': page_no, 'skipped': 'no_frame_and_no_shot'})
                continue
        enh = enhance_frame(chosen)
        out_name = f'{tag}_p{page_no:03d}.png'
        out_path = os.path.join(out_dir, out_name)
        save_bgr_png(enh, out_path)
        out_pages.append({'page': page_no, 'file': out_name, 'source': src,
                          'source_frame': chosen_frame, 'candidates': cand_n,
                          'score': round(score_frame(chosen), 2),
                          'size': [int(enh.shape[1]), int(enh.shape[0])],
                          'source_shot': shot_rel})

    em = {'tool': 'ce_enhance.py', 'tag': tag, 'run_dir': run_dir, 'source_video': video_path,
          'source_video_exists': video_ok, 'source_frames': total, 'upscale': up,
          'method': 'sharpest-frame selection + CLAHE contrast + Lanczos upscale + unsharp mask',
          'generative_ai': False, 'out_dir': out_dir, 'pages': out_pages,
          'summary': {'pages': len(out_pages), 'from_video': used_video, 'from_shot': used_shot}}
    em_path = os.path.join(out_dir, 'enhance_manifest.json')
    json.dump(em, open(em_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('RESULT_JSON:' + json.dumps({'ok': len(out_pages) > 0, 'tag': tag, 'pages': len(out_pages),
                                       'from_video': used_video, 'from_shot': used_shot,
                                       'upscale': up, 'out_dir': out_dir, 'manifest': em_path},
                                      ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except Exception as e:
        print('ENHANCE_ERROR', e)
        sys.exit(9)
