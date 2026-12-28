# -*- coding: utf-8 -*-
"""ce_capture.py — generic scroll-capture: screenshots + synchronized video + manifest.
Profile/config (CLI args) drive target window title, scroll point ratio, flags.
Usage: python ce_capture.py --tag run1 --window-title "My App" --out-dir ./runs [--pages 30]
       [--scroll 3] [--scroll-ratio-y 0.32] [--compare-top-ratio 0.58] [--top 1]
       [--exit-mode minimize|close|none] [--require-title keyword]
Requires: pywin32, Pillow, numpy, opencv-python.
Does not OCR / does not delete any original file; end releases foreground (minimize default)."""
import os, sys, time, json, threading, argparse


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', default='run')
    ap.add_argument('--window-title', required=True, help='visible window title substring')
    ap.add_argument('--require-title', default='', help='optional extra substring required in window title')
    ap.add_argument('--out-dir', default=os.path.join(os.getcwd(), 'capture_runs'))
    ap.add_argument('--pages', type=int, default=30)
    ap.add_argument('--scroll', type=int, default=3)
    ap.add_argument('--scroll-ratio-y', type=float, default=0.32)
    ap.add_argument('--compare-top-ratio', type=float, default=0.58)
    ap.add_argument('--same-top-thr', type=float, default=0.995)
    ap.add_argument('--top', type=int, default=1, help='scroll to top first (1/0)')
    ap.add_argument('--exit-mode', choices=['minimize', 'close', 'none'], default='minimize')
    args = ap.parse_args()

    import win32gui, win32api
    from PIL import ImageGrab, ImageChops
    import numpy as np
    import cv2

    def find():
        hits = []
        def cb(h, _):
            if win32gui.IsWindowVisible(h) and args.window_title in win32gui.GetWindowText(h):
                if not args.require_title or args.require_title in win32gui.GetWindowText(h):
                    hits.append(h)
        win32gui.EnumWindows(cb, None)
        return hits

    def wheel(x, y, notches):
        win32api.SetCursorPos((int(x), int(y)))
        time.sleep(0.1)
        for _ in range(abs(int(notches))):
            win32api.mouse_event(0x0800, 0, 0, -120 if notches > 0 else 120, 0)
            time.sleep(0.07)

    def grab(bbox):
        return ImageGrab.grab(bbox=bbox, all_screens=True)

    def same_top(a, b, thr):
        w, h = a.size
        box = (0, 0, w, int(h * args.compare_top_ratio))
        diff = ImageChops.difference(a.crop(box).convert('L'), b.crop(box).convert('L'))
        hist = diff.histogram()
        tot = sum(hist)
        return sum(hist[:8]) / max(tot, 1) > thr

    hits = find()
    if not hits:
        print('NO_WINDOW')
        return 2
    h = hits[0]
    l, t, r, b = win32gui.GetWindowRect(h)
    if l < -1000 or t < -1000:
        win32gui.ShowWindow(h, 9)
        time.sleep(0.8)
    try:
        win32api.keybd_event(0x12, 0, 0, 0)
        win32gui.SetForegroundWindow(h)
        win32api.keybd_event(0x12, 0, 2, 0)
    except Exception:
        pass
    time.sleep(0.4)
    fg = win32gui.GetForegroundWindow() == h
    title = win32gui.GetWindowText(h)
    l, t, r, b = win32gui.GetWindowRect(h)
    bbox = (l, t, r, b)
    W, H = r - l, b - t
    print(f'foreground={fg} title={title} rect={bbox} size={W}x{H}')

    outdir = os.path.join(args.out_dir, args.tag)
    shot_dir = os.path.join(outdir, 'shots')
    os.makedirs(shot_dir, exist_ok=True)
    manifest = {'tag': args.tag, 'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'title': title,
                'rect': list(bbox), 'size': [W, H], 'scroll': args.scroll,
                'scroll_ratio_y': args.scroll_ratio_y, 'compare_top_ratio': args.compare_top_ratio,
                'tool': 'ce_capture.py', 'pages': []}

    vw = cv2.VideoWriter(os.path.join(outdir, 'video.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), 8.0, (W, H))
    st = {'frame': -1, 'ts': 0.0}
    stop = threading.Event()
    lock = threading.Lock()

    def rec():
        while not stop.is_set():
            t0 = time.time()
            try:
                img = grab(bbox)
                frame = cv2.cvtColor(np.array(img.convert('RGB')), cv2.COLOR_RGB2BGR)
                with lock:
                    vw.write(frame)
                    st['frame'] += 1
                    st['ts'] = t0
            except Exception as e:
                print('rec err', e)
            dt = time.time() - t0
            time.sleep(max(0.0, 0.12 - dt))

    th = threading.Thread(target=rec, daemon=True)
    rec_start = time.time()
    th.start()
    time.sleep(0.5)

    cx, cy = (l + r) // 2, t + int((b - t) * args.scroll_ratio_y)
    if args.top:
        wheel(cx, cy, -30)
        time.sleep(0.9)
        print('scrolled to top')

    prev = None
    status = 'PAGES_DONE'
    try:
        for i in range(1, args.pages + 1):
            ts = time.time()
            img = grab(bbox)
            p = os.path.join(shot_dir, f'{args.tag}_p{i:03d}.png')
            img.save(p)
            with lock:
                fi = st['frame']
            manifest['pages'].append({'page': i, 'file': os.path.relpath(p, outdir).replace('\\', '/'),
                                      'ts': round(ts, 3), 'video_frame': fi, 'stalled_retry': 0})
            print(f'  p{i:03d} saved frame={fi} foreground={win32gui.GetForegroundWindow() == h}')
            cur = img
            if prev is not None and same_top(prev, img, args.same_top_thr):
                retried = False
                for k in range(2):
                    print(f'  p{i:03d} same as prev (retry {k + 1}/2)')
                    time.sleep(0.4)
                    wheel(cx, cy, args.scroll)
                    time.sleep(0.7)
                    img2 = grab(bbox)
                    if not same_top(prev, img2, args.same_top_thr):
                        img2.save(p)
                        with lock:
                            manifest['pages'][-1]['video_frame'] = st['frame']
                        manifest['pages'][-1]['stalled_retry'] = k + 1
                        manifest['pages'][-1]['ts'] = round(time.time(), 3)
                        cur = img2
                        retried = True
                        print(f'  p{i:03d} moved after retry, continue')
                        break
                if not retried:
                    manifest['pages'][-1]['note'] = 'stalled_or_bottom'
                    status = 'STALLED_OR_BOTTOM'
                    print(f'  p{i:03d} STALLED_OR_BOTTOM (retry2 same)')
                    break
            prev = cur
            wheel(cx, cy, args.scroll)
            time.sleep(0.55)
    finally:
        stop.set()
        th.join(timeout=5)
        vw.release()
        try:
            cv2.destroyAllWindows()
        except Exception:
            pass

    vpath = os.path.join(outdir, 'video.mp4')
    manifest['status'] = status
    manifest['ended'] = time.strftime('%Y-%m-%d %H:%M:%S')
    manifest['video'] = {'file': 'video.mp4', 'frames_written': st['frame'] + 1,
                         'seconds': round(time.time() - rec_start, 1)}
    with open(os.path.join(outdir, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"DONE pages={len(manifest['pages'])} status={status} frames={st['frame'] + 1} "
          f"video_bytes={os.path.getsize(vpath) if os.path.exists(vpath) else 0}")

    closed = False
    if args.exit_mode == 'close':
        try:
            win32gui.PostMessage(h, 0x0010, 0, 0)
        except Exception as e:
            print('close err', e)
        time.sleep(1.5)
        still = find()
        if not still:
            closed = True
            print('window closed')
    if not closed and args.exit_mode != 'none':
        try:
            win32gui.ShowWindow(h, 6)
            print('window minimized')
        except Exception as e:
            print('minimize err', e)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except Exception as e:
        print('CAPTURE_ERROR', e)
        sys.exit(9)
