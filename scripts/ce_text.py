# -*- coding: utf-8 -*-
"""ce_text.py — single image high-definition OCR (RapidOCR, optional upscale).
Usage: python ce_text.py --input <image> [--upscale 2.0] [--out-json result.json]
Depends on: Pillow + rapidocr (+ onnxruntime)."""
import os, sys, json, argparse, time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True)
    ap.add_argument('--upscale', type=float, default=1.0)
    ap.add_argument('--out-json', default='')
    args = ap.parse_args()
    from PIL import Image
    from rapidocr import RapidOCR
    t0 = time.time()
    im = Image.open(args.input).convert('RGB')
    up = max(1.0, float(args.upscale))
    if up > 1.0:
        im = im.resize((int(im.width * up), int(im.height * up)), Image.LANCZOS)
    eng = RapidOCR()
    res = eng(im)
    blocks = []
    for box, txt, sc in zip(res.boxes, res.txts, res.scores):
        xs = [float(p[0]) / up for p in box]
        ys = [float(p[1]) / up for p in box]
        blocks.append({'text': str(txt).strip(), 'score': round(float(sc), 4),
                       'x1': round(min(xs), 1), 'y1': round(min(ys), 1),
                       'x2': round(max(xs), 1), 'y2': round(max(ys), 1)})
    avg = round(sum(b['score'] for b in blocks) / max(1, len(blocks)), 4) if blocks else 0.0
    low = [b for b in blocks if b['score'] < 0.85]
    out = {'input': args.input, 'upscale': up, 'blocks': len(blocks), 'avg_score': avg,
           'low_conf': len(low), 'seconds': round(time.time() - t0, 2), 'items': blocks,
           'text': '\n'.join(b['text'] for b in blocks)}
    if args.out_json:
        json.dump(out, open(args.out_json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    summary = {k: out[k] for k in ('input', 'upscale', 'blocks', 'avg_score', 'low_conf', 'seconds')}
    summary['preview'] = out['text'][:300]
    print('RESULT_JSON:' + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except Exception as e:
        print('TEXT_ERROR', e)
        sys.exit(9)
