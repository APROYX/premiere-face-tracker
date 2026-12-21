#!/usr/bin/env python3
"""
Local MediaPipe Face Landmarker tracker for Adobe Premiere Pro.
- 100% local & offline (0 tokens)
- Zero-phase Gaussian smoothing (no tracking lag)
- Automatic hard scene-cut detection (never bleeds smoothing/keyframes across cuts)
- Works as Python script OR standalone PyInstaller EXE
"""

import argparse
import base64
import json
import math
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
os.environ.setdefault("GLOG_minloglevel", "3")

import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "face_landmarker/face_landmarker/float16/1/face_landmarker.task"
)

# Stable MediaPipe 468-landmark indices (immune to talking/mouth movement)
EYES_NOSE_IDS = (168, 6, 33, 133, 362, 263)
NOSE_TIP_ID = 1


def find_model_path() -> Path:
    candidates = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "models" / "face_landmarker.task")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "models" / "face_landmarker.task")
    script_dir = Path(__file__).resolve().parent
    candidates.append(script_dir / "models" / "face_landmarker.task")

    for c in candidates:
        if c.exists() and c.stat().st_size > 100_000:
            return c

    target = candidates[0]
    target.parent.mkdir(parents=True, exist_ok=True)
    print("STATUS:Downloading face_landmarker.task (one-time, ~3.7 MB)...", flush=True)
    urllib.request.urlretrieve(MODEL_URL, str(target))
    return target


def probe_video_dimensions(video_path: str) -> tuple[int, int]:
    """Get original video (width, height) accounting for display rotation."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            cmd = [
                ffprobe, "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height:stream_side_data=rotation",
                "-of", "json", video_path,
            ]
            out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True)
            info = json.loads(out)
            stream = info["streams"][0]
            w, h = int(stream["width"]), int(stream["height"])
            rot = 0
            for sd in stream.get("side_data_list", []):
                if "rotation" in sd:
                    rot = abs(int(sd["rotation"]))
            if rot in (90, 270):
                w, h = h, w
            return w, h
        except Exception:
            pass

    cap = cv2.VideoCapture(video_path)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1920
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1080
    cap.release()
    return w, h


def iter_frames_ffmpeg(video_path: str, in_sec: float, duration: float, fps: float, proc_w: int, proc_h: int):
    """Stream RGB24 frames from ffmpeg at target fps and scaled resolution."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None

    cmd = [
        ffmpeg,
        "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, in_sec):.6f}",
        "-t", f"{max(0.05, duration):.6f}",
        "-i", video_path,
        "-vf", f"fps={fps:.6f},scale={proc_w}:{proc_h}",
        "-pix_fmt", "rgb24",
        "-f", "rawvideo",
        "pipe:1",
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=creationflags)
    frame_bytes = proc_w * proc_h * 3
    idx = 0
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            frame = np.frombuffer(buf, dtype=np.uint8).reshape((proc_h, proc_w, 3))
            yield idx, frame
            idx += 1
    finally:
        proc.stdout.close()
        proc.wait()


def iter_frames_opencv(video_path: str, in_sec: float, out_sec: float, fps: float, proc_w: int, proc_h: int):
    """Built-in OpenCV frame reader (works on any PC with no FFmpeg installed)."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video file: {os.path.basename(video_path)}")

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    if src_fps <= 1.0 or src_fps > 240.0:
        src_fps = fps

    # Seek to in_sec cleanly (avoid unnecessary seek at 0.0 which can fail on some MXF/Long-GOP files)
    if in_sec > 0.02:
        ok_seek = cap.set(cv2.CAP_PROP_POS_MSEC, in_sec * 1000.0)
        if not ok_seek:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(in_sec * src_fps)))

    duration = max(0.05, out_sec - in_sec)
    target_frames = max(1, int(round(duration * fps)))
    same_fps = abs(src_fps - fps) <= 0.5
    idx = 0
    try:
        while idx < target_frames:
            if not same_fps and idx > 0:
                t_sec = in_sec + idx / fps
                if t_sec > out_sec + 1e-4:
                    break
                cap.set(cv2.CAP_PROP_POS_MSEC, t_sec * 1000.0)
            ok, bgr = cap.read()
            if not ok or bgr is None:
                break
            rgb = cv2.cvtColor(cv2.resize(bgr, (proc_w, proc_h)), cv2.COLOR_BGR2RGB)
            yield idx, rgb
            idx += 1
    finally:
        cap.release()


def compute_frame_hist(rgb: np.ndarray) -> np.ndarray:
    small = cv2.resize(rgb, (96, 54))
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)
    return hist.flatten()


def is_scene_cut(prev_small: np.ndarray, cur_small: np.ndarray, prev_hist: np.ndarray, cur_hist: np.ndarray) -> bool:
    corr = cv2.compareHist(prev_hist, cur_hist, cv2.HISTCMP_CORREL)
    mad = float(np.mean(np.abs(cur_small.astype(np.float32) - prev_small.astype(np.float32))))
    return (corr < 0.55 and mad > 24.0) or (corr < 0.30 and mad > 16.0)


def landmark_anchor(landmarks, mode: str) -> tuple[float, float]:
    if mode == "nose":
        lm = landmarks[NOSE_TIP_ID]
        return float(lm.x), float(lm.y)
    if mode == "face_center":
        xs = [lm.x for lm in landmarks]
        ys = [lm.y for lm in landmarks]
        return 0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys))
    xs = [landmarks[i].x for i in EYES_NOSE_IDS]
    ys = [landmarks[i].y for i in EYES_NOSE_IDS]
    return float(sum(xs) / len(xs)), float(sum(ys) / len(ys))


def face_bbox(landmarks) -> tuple[float, float, float, float]:
    xs = [lm.x for lm in landmarks]
    ys = [lm.y for lm in landmarks]
    return min(xs), min(ys), max(xs), max(ys)


def face_area(landmarks) -> float:
    x0, y0, x1, y1 = face_bbox(landmarks)
    return max(0.0, (x1 - x0) * (y1 - y0))


def extract_face_hist(rgb: np.ndarray, landmarks) -> np.ndarray:
    """Compact HSV histogram of face + hair/collar region for person matching."""
    h_img, w_img = rgb.shape[:2]
    x0, y0, x1, y1 = face_bbox(landmarks)
    bw, bh = max(0.02, x1 - x0), max(0.02, y1 - y0)
    px0 = max(0, int((x0 - bw * 0.25) * w_img))
    py0 = max(0, int((y0 - bh * 0.35) * h_img))
    px1 = min(w_img, int((x1 + bw * 0.25) * w_img))
    py1 = min(h_img, int((y1 + bh * 0.30) * h_img))
    crop = rgb[py0:py1, px0:px1]
    if crop.size == 0:
        return np.zeros(128, dtype=np.float32)
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)
    return hist.flatten().astype(np.float32)


def crop_face_thumb_b64(rgb: np.ndarray, landmarks, size: int = 96) -> str:
    """Square portrait thumbnail of a detected face as a base64 JPEG data URL."""
    h_img, w_img = rgb.shape[:2]
    x0, y0, x1, y1 = face_bbox(landmarks)
    cx = 0.5 * (x0 + x1) * w_img
    cy = 0.5 * (y0 + y1) * h_img
    side = max((x1 - x0) * w_img, (y1 - y0) * h_img) * 1.65
    half = max(16.0, side * 0.5)
    px0 = max(0, int(round(cx - half)))
    py0 = max(0, int(round(cy - half * 1.08)))
    px1 = min(w_img, int(round(cx + half)))
    py1 = min(h_img, int(round(cy + half * 0.92)))
    crop = rgb[py0:py1, px0:px1]
    if crop.size == 0:
        return ""
    thumb = cv2.resize(crop, (size, size), interpolation=cv2.INTER_AREA)
    bgr = cv2.cvtColor(thumb, cv2.COLOR_RGB2BGR)
    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
    if not ok:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def hist_similarity(h1: np.ndarray, h2: np.ndarray) -> float:
    if h1.size == 0 or h2.size == 0:
        return 0.0
    return float(cv2.compareHist(h1.astype(np.float32), h2.astype(np.float32), cv2.HISTCMP_CORREL))


def sample_frames_for_scan(video_path: str, in_sec: float, out_sec: float, proc_w: int, proc_h: int, count: int = 6):
    """Grab `count` evenly spaced RGB frames quickly for face scanning."""
    duration = max(0.05, out_sec - in_sec)
    if count <= 1 or duration < 0.25:
        sample_ts = [in_sec + duration * 0.5]
    else:
        sample_ts = [in_sec + duration * (i + 0.5) / count for i in range(count)]

    frames = []
    cap = cv2.VideoCapture(video_path)
    if cap.isOpened():
        src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        for t in sample_ts:
            if t > 0.02:
                ok_seek = cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
                if not ok_seek:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * src_fps)))
            ok, bgr = cap.read()
            if ok and bgr is not None:
                rgb = cv2.cvtColor(cv2.resize(bgr, (proc_w, proc_h)), cv2.COLOR_BGR2RGB)
                frames.append((t, rgb))
        cap.release()

    if not frames and shutil.which("ffmpeg"):
        ffmpeg = shutil.which("ffmpeg")
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        for t in sample_ts:
            cmd = [
                ffmpeg, "-hide_banner", "-loglevel", "error",
                "-ss", f"{max(0.0, t):.6f}", "-i", video_path,
                "-frames:v", "1", "-vf", f"scale={proc_w}:{proc_h}",
                "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
            ]
            out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, creationflags=creationflags)
            if len(out) >= proc_w * proc_h * 3:
                rgb = np.frombuffer(out[:proc_w * proc_h * 3], dtype=np.uint8).reshape((proc_h, proc_w, 3))
                frames.append((t, rgb))
    return frames


class _MappedLM:
    __slots__ = ("x", "y")
    def __init__(self, x: float, y: float):
        self.x = x
        self.y = y


WIDE_TILES = (
    (0.0, 0.0, 0.55, 0.88),
    (0.225, 0.0, 0.55, 0.88),
    (0.45, 0.0, 0.55, 0.88),
)


def detect_in_roi(landmarker_img, rgb: np.ndarray, tx: float, ty: float, tw: float, th: float):
    """Run FaceLandmarker on a normalized crop [tx..tx+tw, ty..ty+th] and map landmarks to full-frame coords."""
    h_img, w_img = rgb.shape[:2]
    x0 = max(0, int(round(tx * w_img)))
    y0 = max(0, int(round(ty * h_img)))
    x1 = min(w_img, int(round((tx + tw) * w_img)))
    y1 = min(h_img, int(round((ty + th) * h_img)))
    if x1 - x0 < 32 or y1 - y0 < 32:
        return []
    real_tx, real_ty = x0 / w_img, y0 / h_img
    real_tw, real_th = (x1 - x0) / w_img, (y1 - y0) / h_img
    crop = np.ascontiguousarray(rgb[y0:y1, x0:x1])
    res = landmarker_img.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop))
    mapped = []
    if res.face_landmarks:
        for flm in res.face_landmarks:
            mapped.append([_MappedLM(real_tx + lm.x * real_tw, real_ty + lm.y * real_th) for lm in flm])
    return mapped


def detect_faces_wide(landmarker_img, rgb: np.ndarray, anchor_mode: str, hint_xy=None):
    """Detect faces on both close-up and wide/medium shots via full-frame + smart ROI / overlapping tiles."""
    found = []

    def add_unique(flm_list):
        for flm in flm_list:
            fx, fy = landmark_anchor(flm, anchor_mode)
            dup = False
            for existing in found:
                ex, ey = landmark_anchor(existing, anchor_mode)
                if math.hypot(fx - ex, fy - ey) < 0.08:
                    dup = True
                    break
            if not dup:
                found.append(flm)

    # If we have a position hint during tracking, try a single fast centered ROI first
    if hint_xy is not None:
        hx, hy = hint_xy
        tw, th = 0.48, 0.72
        tx = max(0.0, min(1.0 - tw, hx - tw * 0.5))
        ty = max(0.0, min(1.0 - th, hy - th * 0.45))
        add_unique(detect_in_roi(landmarker_img, rgb, tx, ty, tw, th))
        if found:
            return found

    # Full-frame pass (close-ups & standard medium shots)
    res_full = landmarker_img.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb)))
    if res_full.face_landmarks:
        add_unique(res_full.face_landmarks)

    # Overlapping wide-shot tiles (catches smaller faces in 2-person / podcast / wide frames)
    for tx, ty, tw, th in WIDE_TILES:
        add_unique(detect_in_roi(landmarker_img, rgb, tx, ty, tw, th))

    return found


def run_scan_faces(args, model_path: Path, proc_w: int, proc_h: int):
    """Scan sampled frames, cluster unique people, and output clickable face thumbnails."""
    print("STATUS:Scanning clip for faces...", flush=True)
    samples = sample_frames_for_scan(args.video, args.in_sec, args.out_sec, proc_w, proc_h, count=6)
    if not samples:
        raise RuntimeError("Could not decode frames to scan faces.")

    base_options = mp_python.BaseOptions(model_asset_path=str(model_path))
    options = mp_vision.FaceLandmarkerOptions(
        base_options=base_options,
        running_mode=mp_vision.RunningMode.IMAGE,
        num_faces=6,
        min_face_detection_confidence=0.32,
        min_face_presence_confidence=0.32,
    )

    clusters = []
    with mp_vision.FaceLandmarker.create_from_options(options) as landmarker:
        for s_idx, (t_sec, rgb) in enumerate(samples):
            detected_faces = detect_faces_wide(landmarker, rgb, args.anchor)
            for lm in detected_faces:
                fx, fy = landmark_anchor(lm, args.anchor)
                area = face_area(lm)
                hist = extract_face_hist(rgb, lm)
                best_c = None
                best_score = -1.0
                for c in clusters:
                    dist = math.hypot(fx - c["x"], fy - c["y"])
                    corr = hist_similarity(hist, c["hist"])
                    same_spot = dist < 0.14
                    same_person = corr > 0.72 and dist < 0.32
                    if same_spot or same_person:
                        score = corr - dist
                        if score > best_score:
                            best_score = score
                            best_c = c
                if best_c is not None:
                    best_c["count"] += 1
                    if area > best_c["area"]:
                        best_c["area"] = area
                        best_c["x"] = fx
                        best_c["y"] = fy
                        best_c["hist"] = hist
                        best_c["thumb"] = crop_face_thumb_b64(rgb, lm)
                        best_c["time"] = t_sec
                else:
                    clusters.append({
                        "x": fx,
                        "y": fy,
                        "area": area,
                        "hist": hist,
                        "thumb": crop_face_thumb_b64(rgb, lm),
                        "time": t_sec,
                        "count": 1,
                    })
            print(f"PROGRESS:{int((s_idx + 1) * 100 / len(samples))}", flush=True)

    # Sort left-to-right so Face 1, Face 2, ... match the visual frame layout
    clusters.sort(key=lambda c: c["x"])
    faces_out = []
    for idx, c in enumerate(clusters[:6], start=1):
        faces_out.append({
            "id": idx,
            "label": f"Face {idx}",
            "x": round(c["x"], 4),
            "y": round(c["y"], 4),
            "time": round(c["time"], 3),
            "count": c["count"],
            "hist": [round(float(v), 5) for v in c["hist"].tolist()],
            "thumb": c["thumb"],
        })

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump({"ok": True, "faces": faces_out}, f)
    print("PROGRESS:100", flush=True)


def pick_face(face_list, rgb: np.ndarray, pick_mode: str, anchor_mode: str, prev_xy, target_face=None):
    candidates = []
    for lm in face_list:
        xy = landmark_anchor(lm, anchor_mode)
        area = face_area(lm)
        candidates.append((lm, xy, area))

    if target_face is not None:
        t_xy = (float(target_face["x"]), float(target_face["y"]))
        t_hist = np.array(target_face.get("hist", []), dtype=np.float32)

        # If we already have a frame-to-frame continuity lock, stay glued to that person
        if prev_xy is not None:
            scored = []
            for lm, xy, area in candidates:
                dist = math.hypot(xy[0] - prev_xy[0], xy[1] - prev_xy[1])
                if dist < 0.22:
                    corr = hist_similarity(extract_face_hist(rgb, lm), t_hist) if t_hist.size else 0.5
                    scored.append((corr * 0.35 - dist, xy))
            if scored:
                return max(scored, key=lambda s: s[0])[1]

        # Initial lock or re-acquire after cut/occlusion: match by appearance + position
        best_xy = None
        best_score = -999.0
        for lm, xy, area in candidates:
            dist = math.hypot(xy[0] - t_xy[0], xy[1] - t_xy[1])
            corr = hist_similarity(extract_face_hist(rgb, lm), t_hist) if t_hist.size else 0.0
            score = (0.60 * corr) + (0.40 * max(0.0, 1.0 - dist / 0.6))
            if score > best_score:
                best_score = score
                best_xy = xy

        # If only 1 face is visible and it looks completely different from the selected person, skip frame
        if len(candidates) == 1 and t_hist.size and best_score < 0.18:
            return None
        return best_xy

    if len(candidates) == 1:
        return candidates[0][1]

    if prev_xy is not None:
        nearest = min(
            candidates,
            key=lambda c: math.hypot(c[1][0] - prev_xy[0], c[1][1] - prev_xy[1]),
        )
        if math.hypot(nearest[1][0] - prev_xy[0], nearest[1][1] - prev_xy[1]) < 0.22:
            return nearest[1]

    if pick_mode == "center":
        best = min(candidates, key=lambda c: math.hypot(c[1][0] - 0.5, c[1][1] - 0.5))
    else:
        best = max(candidates, key=lambda c: c[2])
    return best[1]


def interpolate_gaps(arr: np.ndarray) -> np.ndarray:
    valid = ~np.isnan(arr)
    if not np.any(valid):
        return np.array([], dtype=np.float64)
    idx = np.arange(len(arr), dtype=np.float64)
    return np.interp(idx, idx[valid], arr[valid])


def gaussian_smooth_zero_phase(arr: np.ndarray, smoothness: float) -> np.ndarray:
    if smoothness <= 0.0 or len(arr) < 3:
        return arr
    sigma = (smoothness / 100.0) * 6.0
    if sigma < 0.25:
        return arr
    radius = max(1, int(math.ceil(3.0 * sigma)))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    kernel /= kernel.sum()
    padded = np.pad(arr, (radius, radius), mode="edge")
    return np.convolve(padded, kernel, mode="valid")


def main():
    p = argparse.ArgumentParser(description="MediaPipe Face Tracker for Premiere Pro")
    p.add_argument("--video", required=True)
    p.add_argument("--in-sec", type=float, required=True)
    p.add_argument("--out-sec", type=float, required=True)
    p.add_argument("--fps", type=float, default=30.0)
    p.add_argument("--seq-w", type=float, default=1920.0)
    p.add_argument("--seq-h", type=float, default=1080.0)
    p.add_argument("--init-x", type=float, default=0.5)
    p.add_argument("--init-y", type=float, default=0.5)
    p.add_argument("--scale-x", type=float, default=100.0)
    p.add_argument("--scale-y", type=float, default=100.0)
    p.add_argument("--rotation", type=float, default=0.0)
    p.add_argument("--target-mode", choices=["start", "center", "upper", "custom"], default="start")
    p.add_argument("--target-x", type=float, default=0.5)
    p.add_argument("--target-y", type=float, default=0.5)
    p.add_argument("--anchor", choices=["eyes_nose", "nose", "face_center"], default="eyes_nose")
    p.add_argument("--axes", choices=["xy", "x", "y"], default="xy")
    p.add_argument("--smoothness", type=float, default=25.0)
    p.add_argument("--step", type=int, default=1)
    p.add_argument("--face-pick", choices=["largest", "center"], default="largest")
    p.add_argument("--split-cuts", action="store_true", help="Detect hard scene cuts and isolate smoothing per shot")
    p.add_argument("--scan-faces", action="store_true", help="Scan clip for unique faces and output thumbnails JSON")
    p.add_argument("--target-face-file", default="", help="JSON file describing the specific user-selected face to track")
    p.add_argument("--output", required=True)
    args = p.parse_args()

    model_path = find_model_path()

    src_w, src_h = probe_video_dimensions(args.video)
    duration = max(0.05, args.out_sec - args.in_sec)
    total_frames = max(1, int(round(duration * args.fps)))

    max_side = 960
    scale = min(1.0, max_side / max(src_w, src_h))
    proc_w = max(64, int(round(src_w * scale)) // 2 * 2)
    proc_h = max(64, int(round(src_h * scale)) // 2 * 2)

    if args.scan_faces:
        run_scan_faces(args, model_path, proc_w, proc_h)
        return

    target_face = None
    if args.target_face_file and os.path.exists(args.target_face_file):
        with open(args.target_face_file, "r", encoding="utf-8") as tf:
            target_face = json.load(tf)

    base_options = mp_python.BaseOptions(model_asset_path=str(model_path))
    options = mp_vision.FaceLandmarkerOptions(
        base_options=base_options,
        running_mode=mp_vision.RunningMode.VIDEO,
        num_faces=6,
        min_face_detection_confidence=0.35,
        min_face_presence_confidence=0.35,
        min_tracking_confidence=0.35,
    )
    img_options = mp_vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=mp_vision.RunningMode.IMAGE,
        num_faces=6,
        min_face_detection_confidence=0.32,
        min_face_presence_confidence=0.32,
    )

    raw_x = []
    raw_y = []
    times = []
    cut_indices = [0]
    prev_xy = None
    prev_small = None
    prev_hist = None
    last_pct = -1
    wide_mode_active = False

    def iter_frames_auto():
        yielded = 0
        if shutil.which("ffmpeg"):
            for item in iter_frames_ffmpeg(args.video, args.in_sec, duration, args.fps, proc_w, proc_h):
                yielded += 1
                yield item
        if yielded == 0:
            for item in iter_frames_opencv(args.video, args.in_sec, args.out_sec, args.fps, proc_w, proc_h):
                yield item

    frame_gen = iter_frames_auto()

    with mp_vision.FaceLandmarker.create_from_options(options) as landmarker, \
         mp_vision.FaceLandmarker.create_from_options(img_options) as landmarker_img:
        for idx, rgb in frame_gen:
            if args.split_cuts:
                cur_small = cv2.resize(rgb, (64, 36))
                cur_hist = compute_frame_hist(rgb)
                if prev_small is not None and is_scene_cut(prev_small, cur_small, prev_hist, cur_hist):
                    cut_indices.append(idx)
                    prev_xy = None
                    wide_mode_active = False
                prev_small = cur_small
                prev_hist = cur_hist

            times.append(args.in_sec + idx / args.fps)
            picked = None

            # Fast full-frame VIDEO tracking first (unless we already know this shot needs wide-ROI tracking)
            if not wide_mode_active:
                ts_ms = int(round((idx / args.fps) * 1000.0))
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
                result = landmarker.detect_for_video(mp_img, ts_ms)
                if result.face_landmarks:
                    picked = pick_face(result.face_landmarks, rgb, args.face_pick, args.anchor, prev_xy, target_face)

            # Wide-shot ROI fallback (handles medium/wide 2-person shots where full-frame short-range misses)
            if picked is None:
                hint = prev_xy if prev_xy is not None else (
                    (float(target_face["x"]), float(target_face["y"])) if target_face is not None else None
                )
                wide_faces = detect_faces_wide(landmarker_img, rgb, args.anchor, hint_xy=hint)
                if wide_faces:
                    picked = pick_face(wide_faces, rgb, args.face_pick, args.anchor, prev_xy, target_face)
                    if picked is not None:
                        wide_mode_active = True

            if picked is not None:
                fx, fy = picked
                raw_x.append(fx)
                raw_y.append(fy)
                prev_xy = (fx, fy)
            else:
                raw_x.append(float("nan"))
                raw_y.append(float("nan"))

            pct = int(min(99, (idx + 1) * 100 / total_frames))
            if pct != last_pct and (pct % 2 == 0 or idx == total_frames - 1):
                print(f"PROGRESS:{pct}", flush=True)
                last_pct = pct

    n = len(times)
    if n == 0:
        raise RuntimeError("No video frames could be decoded from the clip.")

    raw_x_arr = np.array(raw_x, dtype=np.float64)
    raw_y_arr = np.array(raw_y, dtype=np.float64)
    detected_count = int(np.sum(~np.isnan(raw_x_arr)))
    if detected_count == 0:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump({"keyframes": [], "detected_frames": 0, "total_frames": n, "cuts": 0}, f)
        print("PROGRESS:100", flush=True)
        return

    cut_indices.append(n)

    sx = args.scale_x / 100.0
    sy = args.scale_y / 100.0
    rad = math.radians(args.rotation)
    cos_r = math.cos(rad)
    sin_r = math.sin(rad)

    def face_offset_seq_norm(fx: float, fy: float) -> tuple[float, float]:
        dx_src = (fx - 0.5) * src_w * sx
        dy_src = (fy - 0.5) * src_h * sy
        dx_rot = dx_src * cos_r - dy_src * sin_r
        dy_rot = dx_src * sin_r + dy_src * cos_r
        return dx_rot / args.seq_w, dy_rot / args.seq_h

    step = max(1, int(args.step))
    keyframes = []

    for seg_idx in range(len(cut_indices) - 1):
        s0 = cut_indices[seg_idx]
        s1 = cut_indices[seg_idx + 1]
        if s1 <= s0:
            continue

        seg_x = interpolate_gaps(raw_x_arr[s0:s1])
        seg_y = interpolate_gaps(raw_y_arr[s0:s1])
        if seg_x.size == 0:
            # Shot has no face: hold initial position cleanly at boundaries
            keyframes.append([round(times[s0], 6), round(args.init_x, 6), round(args.init_y, 6)])
            if s1 - 1 > s0:
                keyframes.append([round(times[s1 - 1], 6), round(args.init_x, 6), round(args.init_y, 6)])
            continue

        seg_x = gaussian_smooth_zero_phase(seg_x, args.smoothness)
        seg_y = gaussian_smooth_zero_phase(seg_y, args.smoothness)

        if args.target_mode == "start":
            ox0, oy0 = face_offset_seq_norm(seg_x[0], seg_y[0])
            target_x = args.init_x + ox0
            target_y = args.init_y + oy0
        elif args.target_mode == "center":
            target_x, target_y = 0.5, 0.5
        elif args.target_mode == "upper":
            target_x, target_y = 0.5, 0.38
        else:
            target_x, target_y = args.target_x, args.target_y

        seg_len = s1 - s0
        for local_i in range(0, seg_len, step):
            gi = s0 + local_i
            ox, oy = face_offset_seq_norm(seg_x[local_i], seg_y[local_i])
            px = target_x - ox if args.axes in ("xy", "x") else args.init_x
            py = target_y - oy if args.axes in ("xy", "y") else args.init_y
            keyframes.append([round(times[gi], 6), round(px, 6), round(py, 6)])

        # Always pin the exact last frame of each shot so cuts never drift
        if (seg_len - 1) % step != 0:
            gi = s1 - 1
            ox, oy = face_offset_seq_norm(seg_x[-1], seg_y[-1])
            px = target_x - ox if args.axes in ("xy", "x") else args.init_x
            py = target_y - oy if args.axes in ("xy", "y") else args.init_y
            keyframes.append([round(times[gi], 6), round(px, 6), round(py, 6)])

    payload = {
        "keyframes": keyframes,
        "detected_frames": detected_count,
        "total_frames": n,
        "cuts": max(0, len(cut_indices) - 2),
        "src_size": [src_w, src_h],
    }
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(payload, f)

    print("PROGRESS:100", flush=True)


if __name__ == "__main__":
    main()
