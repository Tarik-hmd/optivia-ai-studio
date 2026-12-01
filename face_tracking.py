"""Lightweight face-guided crop; coordinates are normalized to source width."""
import math
import statistics
import logging

log = logging.getLogger(__name__)


def crop_filter(points, mode, width=1080, height=1920):
    base = f'scale={width}:{height}:force_original_aspect_ratio=increase:force_divisible_by=2,'
    if not points or mode == 'center':
        return base + f'crop={width}:{height},setsar=1'
    if mode == 'smart':
        expr = f'{statistics.median(x for _, x in points):.5f}'
    else:
        expr = f'{points[-1][1]:.5f}'
        for (t0, x0), (t1, x1) in reversed(list(zip(points, points[1:]))):
            if t1 <= t0:
                continue
            expr = f'if(lt(t,{t1:.4f}),{x0:.5f}+({x1-x0:.5f})*clip((t-{t0:.4f})/{t1-t0:.4f},0,1),{expr})'
    return base + f"crop={width}:{height}:x='clip(iw*({expr})-ow/2,0,iw-ow)':y='(ih-oh)/2',setsar=1"


def detect_track(path, start, end):
    import cv2
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    if detector.empty():
        raise RuntimeError('Face detector unavailable')
    cap = cv2.VideoCapture(str(path))
    points = []
    previous = None
    try:
        if not cap.isOpened():
            return []
        duration = end - start
        interval = max(0.75, duration / 79)
        for i in range(min(80, math.ceil(duration / interval))):
            t = i * interval
            cap.set(cv2.CAP_PROP_POS_MSEC, (start+t)*1000)
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            if w <= h * 9/16:
                return []
            scale = min(1, 640/w)
            frame = cv2.resize(frame, (max(1,int(w*scale)), max(1,int(h*scale))))
            gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
            faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(30,30))
            if len(faces):
                fw = frame.shape[1]
                def score(face):
                    x,y,a,b = face
                    center = (x+a/2)/fw
                    return a*b / (1 + 4*abs(center-previous)) if previous is not None else a*b
                x,y,a,b = max(faces, key=score)
                target = (x+a/2)/fw
                previous = target if previous is None else previous + .45*(target-previous)
            if previous is not None:
                points.append((t, previous))
        if points and points[0][0] > 0:
            points.insert(0,(0,points[0][1]))
        return points
    finally:
        cap.release()


def build_crop_filter(path, start, end, mode, width=1080, height=1920):
    if mode == 'center':
        return crop_filter([], mode, width, height)
    try:
        return crop_filter(detect_track(path,start,end), mode, width, height)
    except Exception:
        log.warning('Face detection failed; using center crop', exc_info=True)
        return crop_filter([], 'center', width, height)
