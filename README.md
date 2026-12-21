<div align="center">

![Face Tracker for Adobe Premiere Pro](assets/banner.jpg)

# Face Tracker for Adobe Premiere Pro

**After Effects–style Face Lock & Motion Stabilization, right inside Premiere Pro — 100% local, offline, and free.**

[![Latest Release](https://img.shields.io/github/v/release/APROYX/premiere-face-tracker?style=for-the-badge&color=2563eb&label=Download%20Latest)](https://github.com/APROYX/premiere-face-tracker/releases/latest)
[![Premiere Pro](https://img.shields.io/badge/Premiere%20Pro-2020%2B%20(CEP)-9999ff?style=for-the-badge&logo=adobepremierepro&logoColor=white)](https://github.com/APROYX/premiere-face-tracker/releases/latest)
[![100% Local](https://img.shields.io/badge/AI%20Engine-MediaPipe%20Local-38bdf8?style=for-the-badge)](https://github.com/APROYX/premiere-face-tracker)
[![Windows EXE](https://img.shields.io/badge/Windows-EXE%20Installer-34d399?style=for-the-badge)](https://github.com/APROYX/premiere-face-tracker/releases/latest)
[![macOS PKG](https://img.shields.io/badge/macOS-Apple%20Silicon%20%26%20Intel%20PKG-a78bfa?style=for-the-badge&logo=apple&logoColor=white)](https://github.com/APROYX/premiere-face-tracker/releases/latest)

<br/>

**[Download Windows (`FaceTracker-Setup.exe`) & macOS (`.pkg`) Installers](https://github.com/APROYX/premiere-face-tracker/releases/latest)**

</div>

---

## Before & After

<div align="center">
  <img src="assets/stabilize-visual.jpg" alt="Before and After Face Lock Stabilization" width="100%" />
</div>

Face Tracker uses **MediaPipe Face Landmarker (468 landmarks)** locally on your CPU to lock onto the **Eyes + Nose Bridge** (unaffected by talking or blinking), smooths out micro-jitter with **zero-phase Gaussian smoothing** (no tracking lag), and writes native **Motion → Position** keyframes directly onto your Premiere Pro timeline.

---

## Plugin Interface

<div align="center">
  <img src="assets/panel-preview.png" alt="Face Tracker v2.0 Premiere Pro Panel UI" width="92%" />
</div>

*Left: Nested Sequence with 48 cuts + **Select Face** portrait picker (click any detected person to lock onto them). Right: Custom Target Pad with pinned clip selection.*

---

## Multi-Person Face Detection & Picker

Working with a 2-person podcast, interview, or wide cafe shot?
1. Click **Scan Faces** in the **Select Face** section — the plugin runs a fast multi-tile wide-shot scan across your clip (even catching smaller faces in wide frames).
2. Click the circular portrait thumbnail of the exact person you want (`Face 1`, `Face 2`, etc., or leave on `Auto`).
3. Click **Track & Stabilize** — Face Tracker locks onto your chosen person using **position + appearance matching** and a smart wide-shot ROI fallback so it stays glued to them without jumping to anyone else.

---

## Key Features

- **Face Scanner & Portrait Picker** — click **Scan Faces** to detect everyone in close-up or wide multi-person shots, preview cropped portrait thumbnails (`Face 1`, `Face 2`, ...), and click the exact person to track.
- **Wide-Shot Multi-Tile + Smart ROI Tracking** — automatically switches to high-res overlapping tiles & centered ROI tracking when faces are small in medium/wide 2-person frames.
- **1-Click Windows `.exe` Installer** — bundles the standalone tracking engine (`FaceTracker-Setup.exe`). No Python, no FFmpeg, no admin rights, and **0 API tokens** required on any Windows PC.
- **Visual Pro UI** — clear icon diagrams for **Lock Target** (`Start / AE Lock`, `Center`, `Upper 1/3 Reels`, `Custom` interactive drag pad) and face wireframes for **Track Point** (`Eyes + Bridge`, `Nose Tip`, `Face Box`).
- **Auto-Select + Sticky Lock** — automatically detects your selected clip or nest on the timeline and keeps it selected while you tweak settings (with an optional **Pin** toggle). No manual Refresh button.
- **Nested Sequence Support** — select a Nested Sequence containing dozens of cuts (e.g. 50 edited clips) and track **every cut inside in one go** with zero cross-cut smoothing bleed or keyframe drift.
- **Auto-Split Scene Cuts** — even on flattened single-file videos with hard cuts baked in, detects shot boundaries automatically so smoothing and face continuity reset cleanly per cut.
- **Scale & Aspect-Ratio Accurate** — reads your clip's Motion Scale, Rotation, and Sequence resolution (e.g. 4K 16:9 scaled inside a 9:16 Reels/Shorts sequence).

---

## Installation

### Windows — Standalone `.exe` Installer (No Python Needed)
1. Download **`FaceTracker-Setup.exe`** from the **[Latest Release](https://github.com/APROYX/premiere-face-tracker/releases/latest)**.
2. Double-click `FaceTracker-Setup.exe` and click **Install Plugin**.
3. Restart Adobe Premiere Pro and open **Window → Extensions → Face Tracker**.

### macOS — Standalone `.pkg` Installer (No Python Needed)
1. Download the `.pkg` for your Mac from the **[Latest Release](https://github.com/APROYX/premiere-face-tracker/releases/latest)**:
   - **Apple Silicon (M1 / M2 / M3 / M4):** `FaceTracker-macOS-AppleSilicon.pkg`
   - **Intel Mac:** `FaceTracker-macOS-Intel.pkg`
2. **Right-click → Open** the `.pkg` *(if macOS Gatekeeper asks, go to System Settings → Privacy & Security → Open Anyway)* and complete the installer.
3. Restart Adobe Premiere Pro and open **Window → Extensions → Face Tracker**.

### From Source (Developers — Windows & macOS)
Requires Python 3.10+ (`pip install mediapipe opencv-python numpy`):
```bash
git clone https://github.com/APROYX/premiere-face-tracker.git
cd premiere-face-tracker
# Windows:
powershell -ExecutionPolicy Bypass -File ".\install.ps1"
# macOS:
chmod +x install_mac.command && ./install_mac.command
```

### Build the Standalone `.exe` Yourself
Requires `pyinstaller` (`pip install pyinstaller`) and Windows .NET Framework (`csc.exe`, built into Windows):
```powershell
powershell -ExecutionPolicy Bypass -File ".\installer\build_installer.ps1"
```
Outputs `dist\FaceTracker-Setup.exe`.

---

## Quick Usage

1. Open **Window → Extensions → Face Tracker** in Premiere Pro.
2. Click any video clip, multi-selection, or **Nested Sequence** on your timeline — the panel detects it automatically.
3. Choose your **Lock Target**, **Track Point**, and **Smoothness** (`0` = hard lock, `25` = balanced, `60+` = smooth cinematic follow).
4. Click **Track & Stabilize**.
5. Click the **Reset** button anytime to clear Position keyframes and return to center.
