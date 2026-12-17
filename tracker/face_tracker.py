#!/usr/bin/env python3
"""
Local MediaPipe Face Landmarker tracker for Adobe Premiere Pro.
- 100% local & offline (0 tokens)
- Zero-phase Gaussian smoothing (no tracking lag)
- Automatic hard scene-cut detection (never bleeds smoothing/keyframes across cuts)
- Works as Python script OR standalone PyInstaller EXE
"""

import argparse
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


def face_area(landmarks) -> float:
    xs = [lm.x for lm in landmarks]
    ys = [lm.y for lm in landmarks]
    return (max(xs) - min(xs)) * (max(ys) - min(ys))


def pick_face(face_list, pick_mode: str, anchor_mode: str, prev_xy):
    if len(face_list) == 1:
        return landmark_anchor(face_list[0], anchor_mode)

    candidates = []
    for lm in face_list:
        xy = landmark_anchor(lm, anchor_mode)
        area = face_area(lm)
        candidates.append((xy, area))

    if prev_xy is not None:
        nearest = min(
            candidates,
            key=lambda c: math.hypot(c[0][0] - prev_xy[0], c[0][1] - prev_xy[1]),
        )
        if math.hypot(nearest[0][0] - prev_xy[0], nearest[0][1] - prev_xy[1]) < 0.22:
            return nearest[0]

    if pick_mode == "center":
        best = min(candidates, key=lambda c: math.hypot(c[0][0] - 0.5, c[0][1] - 0.5))
    else:
        best = max(candidates, key=lambda c: c[1])
    return best[0]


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
    p.add_argument("--output", required=True)
    args = p.parse_args()

    model_path = find_model_path()

    src_w, src_h = probe_video_dimensions(args.video)
    duration = max(0.05, args.out_sec - args.in_sec)
    total_frames = max(1, int(round(duration * args.fps)))

    max_side = 640
    scale = min(1.0, max_side / max(src_w, src_h))
    proc_w = max(64, int(round(src_w * scale)) // 2 * 2)
    proc_h = max(64, int(round(src_h * scale)) // 2 * 2)

    base_options = mp_python.BaseOptions(model_asset_path=str(model_path))
    options = mp_vision.FaceLandmarkerOptions(
        base_options=base_options,
        running_mode=mp_vision.RunningMode.VIDEO,
        num_faces=4,
        min_face_detection_confidence=0.45,
        min_face_presence_confidence=0.45,
        min_tracking_confidence=0.45,
    )

    raw_x = []
    raw_y = []
    times = []
    cut_indices = [0]
    prev_xy = None
    prev_small = None
    prev_hist = None
    last_pct = -1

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

    with mp_vision.FaceLandmarker.create_from_options(options) as landmarker:
        for idx, rgb in frame_gen:
            if args.split_cuts:
                cur_small = cv2.resize(rgb, (64, 36))
                cur_hist = compute_frame_hist(rgb)
                if prev_small is not None and is_scene_cut(prev_small, cur_small, prev_hist, cur_hist):
                    cut_indices.append(idx)
                    prev_xy = None
                prev_small = cur_small
                prev_hist = cur_hist

            ts_ms = int(round((idx / args.fps) * 1000.0))
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
            result = landmarker.detect_for_video(mp_img, ts_ms)

            times.append(args.in_sec + idx / args.fps)
            if result.face_landmarks:
                fx, fy = pick_face(result.face_landmarks, args.face_pick, args.anchor, prev_xy)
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
