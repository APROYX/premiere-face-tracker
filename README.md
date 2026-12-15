# Face Tracker for Adobe Premiere Pro

A fast, **100% local & offline** Adobe Premiere Pro CEP plugin that tracks faces using **MediaPipe Face Landmarker (468 landmarks)** and writes native **Motion → Position** stabilization keyframes directly onto your timeline — just like After Effects' Stabilize Motion / Face Tracker, right inside Premiere Pro.

## Key Features

- **1-Click Windows `.exe` Installer** — bundles the standalone tracking engine (`FaceTracker-Setup.exe`). No Python, no FFmpeg, no admin rights, and **0 API tokens** required on any Windows PC.
- **Visual Pro UI** — clear SVG frame diagrams for **Lock Target** (`Start / AE Lock`, `Center`, `Upper 1/3 Reels`, `Custom` with interactive drag pad) and face wireframes for **Track Point** (`Eyes + Nose Bridge`, `Nose Tip`, `Face Box`).
- **Auto-Select + Sticky Lock** — automatically detects your selected clip or nest on the timeline and keeps it locked while you adjust settings (plus an optional Pin toggle). No manual Refresh button.
- **Nested Sequence Support** — select a Nested Sequence containing dozens of cuts (e.g. 50 edited clips) and track **every single cut inside in one go** with zero cross-cut smoothing bleed or keyframe mistakes.
- **Auto-Split Scene Cuts** — even on a single flattened video with hard cuts baked in, detects shot boundaries automatically so smoothing and face continuity reset cleanly per cut.
- **Zero-Phase Smoothing** — bidirectional Gaussian smoothing eliminates jitter with **zero tracking lag**.
- **Scale & Aspect-Ratio Accurate** — reads your clip's Motion Scale, Rotation, and Sequence resolution (e.g. 4K 16:9 scaled inside a 9:16 Reels/Shorts sequence).

## Installation (Windows)

### Option A: Standalone `.exe` Installer (Recommended — No Python Needed)
1. Download **`FaceTracker-Setup.exe`** from the [Latest Release](https://github.com/APROYX/premiere-face-tracker/releases/latest).
2. Double-click `FaceTracker-Setup.exe` and click **Install Plugin**.
3. Restart Adobe Premiere Pro and open **Window → Extensions → Face Tracker**.

### Option B: From Source (Developers)
Requires Python 3.10+ (`pip install mediapipe opencv-python numpy`):
```powershell
git clone https://github.com/APROYX/premiere-face-tracker.git
cd premiere-face-tracker
powershell -ExecutionPolicy Bypass -File ".\install.ps1"
```

### Build the Standalone `.exe` Yourself
Requires `pyinstaller` (`pip install pyinstaller`) and Windows .NET Framework (`csc.exe`, built into Windows):
```powershell
powershell -ExecutionPolicy Bypass -File ".\installer\build_installer.ps1"
```
Outputs `dist\FaceTracker-Setup.exe`.

## Usage

1. Open **Window → Extensions → Face Tracker** in Premiere Pro.
2. Click any video clip, multi-selection, or **Nested Sequence** on your timeline — the panel detects it automatically.
3. Pick your **Lock Target**, **Track Point**, and **Smoothness** (`0` = hard lock, `25` = balanced, `60+` = smooth follow).
4. Click **Track & Stabilize**.
5. Click the **Reset** icon button anytime to clear Position keyframes and return to center.
