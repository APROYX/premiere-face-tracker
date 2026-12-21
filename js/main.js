(function () {
  const path = require("path");
  const os = require("os");
  const fs = require("fs");
  const { spawn } = require("child_process");

  const cep = window.__adobe_cep__;

  function evalScript(script) {
    return new Promise((resolve, reject) => {
      if (!cep) {
        reject(new Error("CEP runtime not available."));
        return;
      }
      cep.evalScript(script, (result) => {
        if (result === "EvalScript error.") {
          reject(new Error("ExtendScript execution error."));
          return;
        }
        try {
          resolve(JSON.parse(result));
        } catch (e) {
          resolve({ ok: false, error: "Invalid host response: " + result });
        }
      });
    });
  }

  function getExtensionDir() {
    if (cep && cep.getSystemPath) {
      let extPath = cep.getSystemPath("extension");
      if (extPath.startsWith("file:///")) {
        extPath = decodeURIComponent(extPath.replace("file:///", ""));
        if (process.platform !== "win32" && !extPath.startsWith("/")) {
          extPath = "/" + extPath;
        }
      }
      return path.normalize(extPath);
    }
    return path.resolve(__dirname, "..");
  }

  // State
  const state = {
    targetMode: "start",
    anchor: "eyes_nose",
    axes: "xy",
    step: 1,
    facePick: "largest",
    pinned: false,
    selection: null, // Sticky remembered selection { fingerprint, label, nestCount, clips }
    scannedFaces: [], // Detected faces for current selection
    selectedFaceId: null, // null = Auto, or numeric face id from scannedFaces
    busy: false,
    cancelled: false,
    activeChild: null
  };

  // DOM refs
  const elSelCard = document.getElementById("selCard");
  const elClipName = document.getElementById("clipName");
  const elClipBadge = document.getElementById("clipBadge");
  const elClipMeta = document.getElementById("clipMeta");
  const elBtnReloadClip = document.getElementById("btnReloadClip");
  const elBtnPin = document.getElementById("btnPin");
  const elBtnScanFaces = document.getElementById("btnScanFaces");
  const elBtnScanLabel = document.getElementById("btnScanLabel");
  const elFacePickerRow = document.getElementById("facePickerRow");

  const elTargetHint = document.getElementById("targetHint");
  const elCustomPadWrap = document.getElementById("customPadWrap");
  const elTargetPad = document.getElementById("targetPad");
  const elTargetDot = document.getElementById("targetDot");
  const elTargetX = document.getElementById("targetX");
  const elTargetY = document.getElementById("targetY");

  const elAnchorHint = document.getElementById("anchorHint");
  const elSmoothness = document.getElementById("smoothness");
  const elSmoothVal = document.getElementById("smoothVal");
  const elSplitCuts = document.getElementById("splitCuts");

  const elBtnTrack = document.getElementById("btnTrack");
  const elBtnTrackLabel = document.getElementById("btnTrackLabel");
  const elBtnClear = document.getElementById("btnClear");
  const elProgressBar = document.getElementById("progressBar");
  const elStatus = document.getElementById("status");

  const TARGET_HINTS = {
    start: "Keep Start Framing",
    center: "Center (50%, 50%)",
    upper: "Upper Third (50%, 38%)",
    custom: "Custom Position"
  };

  const ANCHOR_HINTS = {
    eyes_nose: "Eyes + Nose Bridge",
    nose: "Nose Tip",
    face_center: "Full Face Center"
  };

  function setStatus(msg, cls) {
    elStatus.textContent = msg;
    elStatus.className = "status" + (cls ? " " + cls : "");
  }

  function setProgress(pct) {
    elProgressBar.style.width = Math.max(0, Math.min(100, pct)) + "%";
  }

  function setBusy(busy) {
    state.busy = busy;
    elBtnClear.disabled = busy;
    elBtnPin.disabled = busy;
    elBtnReloadClip.disabled = busy;
    elBtnScanFaces.disabled = busy;
    elBtnTrack.classList.toggle("cancel", busy);
    elBtnTrackLabel.textContent = busy ? "Cancel" : "Track & Stabilize";
  }

  function resetFacePicker() {
    state.scannedFaces = [];
    state.selectedFaceId = null;
    elFacePickerRow.innerHTML =
      '<div class="face-empty">Click <b>Scan Faces</b> to detect people in this clip &amp; pick who to track (or leave on Auto).</div>';
  }

  function renderFacePicker() {
    if (!state.scannedFaces || state.scannedFaces.length === 0) {
      elFacePickerRow.innerHTML =
        '<div class="face-empty">No faces detected in sampled frames. Try another clip or leave on Auto.</div>';
      return;
    }

    elFacePickerRow.innerHTML = "";

    // Auto chip
    const autoBtn = document.createElement("button");
    autoBtn.type = "button";
    autoBtn.className = "face-chip" + (state.selectedFaceId === null ? " active" : "");
    autoBtn.title = "Automatic (uses Multi-Face Priority setting)";
    autoBtn.innerHTML =
      '<div class="face-avatar"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#93c5fd" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M9 10h.01M15 10h.01M9.5 15a3.5 3.5 0 0 0 5 0"/></svg></div>' +
      '<span class="flbl">Auto</span>';
    autoBtn.addEventListener("click", () => {
      state.selectedFaceId = null;
      renderFacePicker();
      setStatus("Face target: Auto (Multi-Face Priority).");
    });
    elFacePickerRow.appendChild(autoBtn);

    // Detected face thumbnails
    state.scannedFaces.forEach((face) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "face-chip" + (state.selectedFaceId === face.id ? " active" : "");
      btn.title = `Lock tracking onto ${face.label}`;
      const imgHtml = face.thumb
        ? `<img class="face-avatar" src="${face.thumb}" alt="${face.label}">`
        : `<div class="face-avatar">${face.id}</div>`;
      btn.innerHTML = `${imgHtml}<span class="flbl">${face.label}</span>`;
      btn.addEventListener("click", () => {
        state.selectedFaceId = face.id;
        renderFacePicker();
        setStatus(`Selected ${face.label} to track.`, "ok");
      });
      elFacePickerRow.appendChild(btn);
    });
  }

  // Visual icon card handlers: Lock Target
  document.querySelectorAll("#targetGrid .icon-card").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#targetGrid .icon-card").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.targetMode = btn.dataset.target;
      elTargetHint.textContent = TARGET_HINTS[state.targetMode] || "";
      elCustomPadWrap.classList.toggle("hidden", state.targetMode !== "custom");
    });
  });

  // Visual icon card handlers: Track Point
  document.querySelectorAll("#anchorGrid .icon-card").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#anchorGrid .icon-card").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.anchor = btn.dataset.anchor;
      elAnchorHint.textContent = ANCHOR_HINTS[state.anchor] || "";
    });
  });

  // Segmented pill handlers
  document.querySelectorAll(".seg").forEach((group) => {
    const key = group.dataset.seg;
    group.querySelectorAll("button").forEach((btn) => {
      btn.addEventListener("click", () => {
        group.querySelectorAll("button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state[key] = key === "step" ? Number(btn.dataset.val) : btn.dataset.val;
      });
    });
  });

  // Interactive Custom Target Pad
  function updateTargetDot() {
    const x = Math.max(0, Math.min(100, Number(elTargetX.value) || 50));
    const y = Math.max(0, Math.min(100, Number(elTargetY.value) || 40));
    elTargetDot.style.left = x + "%";
    elTargetDot.style.top = y + "%";
  }

  function pickFromPadEvent(e) {
    const rect = elTargetPad.getBoundingClientRect();
    const x = Math.round(Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100)));
    const y = Math.round(Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100)));
    elTargetX.value = x;
    elTargetY.value = y;
    updateTargetDot();
  }

  let draggingPad = false;
  elTargetPad.addEventListener("mousedown", (e) => {
    draggingPad = true;
    pickFromPadEvent(e);
  });
  window.addEventListener("mousemove", (e) => {
    if (draggingPad) pickFromPadEvent(e);
  });
  window.addEventListener("mouseup", () => {
    draggingPad = false;
  });
  elTargetX.addEventListener("input", updateTargetDot);
  elTargetY.addEventListener("input", updateTargetDot);
  updateTargetDot();

  // Smoothness readout
  elSmoothness.addEventListener("input", () => {
    elSmoothVal.textContent = elSmoothness.value;
  });

  // Pin toggle
  elBtnPin.addEventListener("click", () => {
    state.pinned = !state.pinned;
    elBtnPin.classList.toggle("pinned", state.pinned);
    elBtnPin.title = state.pinned
      ? "Selection pinned (click to unpin)"
      : "Pin current selection so it won't change when clicking other clips";
  });

  // Manual Reload Clip button (loads active timeline selection cleanly without resetting UI settings)
  elBtnReloadClip.addEventListener("click", async () => {
    if (state.busy) return;
    state.pinned = false;
    elBtnPin.classList.remove("pinned");
    setProgress(0);
    setStatus("Reading timeline selection...");
    try {
      const res = await evalScript("FaceTrackerHost.getSelection()");
      if (res && res.ok && res.clips && res.clips.length > 0) {
        state.selection = res;
        resetFacePicker();
        renderSelection(res);
        setStatus(`Loaded: ${res.label} (${res.clips.length} clip${res.clips.length === 1 ? "" : "s"}).`);
      } else {
        state.selection = null;
        resetFacePicker();
        renderSelection(null);
        setStatus((res && res.error) || "Select a clip or nest on the timeline.", "err");
      }
    } catch (e) {
      setStatus(e.message, "err");
    }
  });

  // Render selection card
  function renderSelection(sel) {
    if (!sel || !sel.clips || sel.clips.length === 0) {
      elSelCard.className = "sel-card";
      elClipName.textContent = "Select a clip or nest";
      elClipBadge.classList.add("hidden");
      elClipMeta.textContent = "Auto-detects your timeline selection";
      return;
    }

    const isNest = sel.nestCount > 0;
    elSelCard.className = "sel-card active" + (isNest ? " nest" : "");
    elClipName.textContent = sel.label;
    elClipBadge.classList.remove("hidden");
    elClipBadge.className = "sel-badge" + (isNest ? " nest" : "");

    const totalDur = sel.clips.reduce((acc, c) => acc + c.durationSec, 0);
    const first = sel.clips[0];

    if (isNest) {
      elClipBadge.textContent = `NEST · ${sel.clips.length} CUT${sel.clips.length > 1 ? "S" : ""}`;
      elClipMeta.textContent = `${totalDur.toFixed(1)}s total · ${first.seqW}x${first.seqH} @ ${first.fps.toFixed(2)}fps`;
    } else if (sel.clips.length === 1) {
      elClipBadge.textContent = "CLIP";
      elClipMeta.textContent =
        `${first.durationSec.toFixed(2)}s · ${first.seqW}x${first.seqH} @ ${first.fps.toFixed(2)}fps · Scale ${first.scaleX.toFixed(0)}%`;
    } else {
      elClipBadge.textContent = `${sel.clips.length} CLIPS`;
      elClipMeta.textContent = `${totalDur.toFixed(1)}s total · ${first.seqW}x${first.seqH} @ ${first.fps.toFixed(2)}fps`;
    }
  }

  // Background auto-selection polling (sticky: keeps last valid selection if timeline is deselected!)
  let polling = false;
  async function pollSelection() {
    if (state.busy || state.pinned || polling || !cep) return;
    polling = true;
    try {
      const res = await evalScript("FaceTrackerHost.getSelection()");
      if (res && res.ok && res.clips && res.clips.length > 0) {
        if (!state.selection || state.selection.fingerprint !== res.fingerprint || state.selection.clips.length !== res.clips.length) {
          const hadPrev = Boolean(state.selection);
          state.selection = res;
          resetFacePicker();
          renderSelection(res);
          if (hadPrev) {
            setProgress(0);
            setStatus(`Selected: ${res.label}. Ready to track.`);
          }
        }
      }
      // NOTE: If res.empty is true (user clicked empty space or inside panel),
      // we intentionally KEEP state.selection sticky so their clip stays selected!
    } catch (_) {
      // Silent during idle poll
    } finally {
      polling = false;
    }
  }

  setInterval(pollSelection, 750);
  pollSelection();

  // Resolve tracker binary: standalone face_tracker(.exe) (bundled) OR python face_tracker.py (dev)
  function getTrackerCommand(args) {
    const extDir = getExtensionDir();
    const isWin = process.platform === "win32";
    const binName = isWin ? "face_tracker.exe" : "face_tracker";
    const onedirBin = path.join(extDir, "tracker", "face_tracker", binName);
    if (fs.existsSync(onedirBin)) {
      return { cmd: onedirBin, args: args };
    }
    const flatBin = path.join(extDir, "tracker", binName);
    if (fs.existsSync(flatBin)) {
      return { cmd: flatBin, args: args };
    }
    const pyScript = path.join(extDir, "tracker", "face_tracker.py");
    return { cmd: isWin ? "python" : "python3", args: [pyScript, ...args] };
  }

  function runScanFacesForClip(clip, outJsonPath) {
    return new Promise((resolve, reject) => {
      const cliArgs = [
        "--video", clip.mediaPath,
        "--in-sec", String(clip.inSec),
        "--out-sec", String(clip.outSec),
        "--fps", String(clip.fps),
        "--anchor", state.anchor,
        "--scan-faces",
        "--output", outJsonPath
      ];
      const { cmd, args } = getTrackerCommand(cliArgs);
      const spawnOpts = { windowsHide: true };
      if (process.platform !== "win32") {
        spawnOpts.env = Object.assign({}, process.env, {
          PATH: "/opt/homebrew/bin:/usr/local/bin:" + (process.env.PATH || "/usr/bin:/bin")
        });
      }
      const child = spawn(cmd, args, spawnOpts);
      state.activeChild = child;
      let stderrBuf = "";

      child.stderr.on("data", (chunk) => { stderrBuf += chunk.toString(); });
      child.on("error", (err) => {
        state.activeChild = null;
        reject(new Error("Failed to launch face scanner: " + err.message));
      });
      child.on("close", (code) => {
        state.activeChild = null;
        if (code === 0) resolve();
        else {
          const msg = stderrBuf.trim().split(/\r?\n/).slice(-3).join(" | ");
          reject(new Error(msg || `Face scan exited with code ${code}`));
        }
      });
    });
  }

  elBtnScanFaces.addEventListener("click", async () => {
    if (state.busy) return;
    if (!state.pinned) {
      try {
        const latest = await evalScript("FaceTrackerHost.getSelection()");
        if (latest && latest.ok && latest.clips && latest.clips.length > 0) {
          if (!state.selection || state.selection.fingerprint !== latest.fingerprint) {
            state.selection = latest;
            renderSelection(latest);
          }
        }
      } catch (_) {}
    }
    const sel = state.selection;
    if (!sel || !sel.clips || sel.clips.length === 0) {
      setStatus("Select a video clip on the timeline first.", "err");
      return;
    }

    setBusy(true);
    elBtnScanLabel.textContent = "Scanning...";
    setProgress(25);
    setStatus(`Scanning ${sel.clips[0].name} for faces...`);

    const outPath = path.join(os.tmpdir(), `ppro_facescan_${Date.now()}.json`);
    try {
      await runScanFacesForClip(sel.clips[0], outPath);
      const data = JSON.parse(fs.readFileSync(outPath, "utf8"));
      state.scannedFaces = data.faces || [];
      state.selectedFaceId = state.scannedFaces.length === 1 ? state.scannedFaces[0].id : null;
      renderFacePicker();
      setProgress(100);
      if (state.scannedFaces.length === 0) {
        setStatus("No faces found in sampled frames.", "err");
      } else {
        setStatus(
          `Found ${state.scannedFaces.length} face${state.scannedFaces.length === 1 ? "" : "s"} — click one to lock onto them.`,
          "ok"
        );
      }
    } catch (e) {
      setStatus(e.message, "err");
    } finally {
      try { fs.unlinkSync(outPath); } catch (_) {}
      elBtnScanLabel.textContent = "Scan Faces";
      setBusy(false);
    }
  });

  function runTracker(clip, outJsonPath, targetFacePath, onProgress) {
    return new Promise((resolve, reject) => {
      const cliArgs = [
        "--video", clip.mediaPath,
        "--in-sec", String(clip.inSec),
        "--out-sec", String(clip.outSec),
        "--fps", String(clip.fps),
        "--seq-w", String(clip.seqW),
        "--seq-h", String(clip.seqH),
        "--init-x", String(clip.initPosX),
        "--init-y", String(clip.initPosY),
        "--scale-x", String(clip.scaleX),
        "--scale-y", String(clip.scaleY),
        "--rotation", String(clip.rotation),
        "--target-mode", state.targetMode,
        "--target-x", String(Number(elTargetX.value) / 100),
        "--target-y", String(Number(elTargetY.value) / 100),
        "--anchor", state.anchor,
        "--axes", state.axes,
        "--smoothness", String(elSmoothness.value),
        "--step", String(state.step),
        "--face-pick", state.facePick,
        "--output", outJsonPath
      ];

      if (elSplitCuts.checked) {
        cliArgs.push("--split-cuts");
      }
      if (targetFacePath) {
        cliArgs.push("--target-face-file", targetFacePath);
      }

      const { cmd, args } = getTrackerCommand(cliArgs);
      const spawnOpts = { windowsHide: true };
      if (process.platform !== "win32") {
        spawnOpts.env = Object.assign({}, process.env, {
          PATH: "/opt/homebrew/bin:/usr/local/bin:" + (process.env.PATH || "/usr/bin:/bin")
        });
      }
      const child = spawn(cmd, args, spawnOpts);
      state.activeChild = child;

      let stderrBuf = "";
      let stdoutBuf = "";

      child.stdout.on("data", (chunk) => {
        stdoutBuf += chunk.toString();
        const lines = stdoutBuf.split(/\r?\n/);
        stdoutBuf = lines.pop();
        for (const line of lines) {
          if (line.startsWith("PROGRESS:")) {
            const pct = parseFloat(line.slice(9));
            if (!isNaN(pct)) onProgress(pct);
          } else if (line.startsWith("STATUS:")) {
            setStatus(line.slice(7));
          }
        }
      });

      child.stderr.on("data", (chunk) => {
        stderrBuf += chunk.toString();
      });

      child.on("error", (err) => {
        state.activeChild = null;
        reject(new Error("Failed to launch tracker: " + err.message));
      });

      child.on("close", (code) => {
        state.activeChild = null;
        if (state.cancelled) {
          reject(new Error("Cancelled."));
        } else if (code === 0) {
          resolve();
        } else {
          const msg = stderrBuf.trim().split(/\r?\n/).slice(-3).join(" | ");
          reject(new Error(msg || `Tracker exited with code ${code}`));
        }
      });
    });
  }

  // Clear / Reset keyframes
  elBtnClear.addEventListener("click", async () => {
    if (!state.selection || !state.selection.clips.length) {
      setStatus("Select a clip or nest first.", "err");
      return;
    }
    setStatus("Resetting Position keyframes...");
    try {
      const targets = state.selection.clips.map((c) => ({
        seqId: c.seqId,
        trackIndex: c.trackIndex,
        clipIndex: c.clipIndex
      }));
      const escaped = JSON.stringify(targets).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
      const res = await evalScript(`FaceTrackerHost.clearClipKeyframes("${escaped}")`);
      if (res.ok) {
        setStatus(`Reset Position on ${res.cleared} clip(s).`, "ok");
        setProgress(0);
      } else {
        setStatus(res.error || "Reset failed.", "err");
      }
    } catch (e) {
      setStatus(e.message, "err");
    }
  });

  // Track & Stabilize
  elBtnTrack.addEventListener("click", async () => {
    if (state.busy) {
      state.cancelled = true;
      if (state.activeChild) {
        state.activeChild.kill();
        state.activeChild = null;
      }
      setBusy(false);
      setStatus("Cancelled.", "err");
      return;
    }

    // Grab latest selection if unpinned, otherwise use pinned/sticky selection
    if (!state.pinned) {
      try {
        const latest = await evalScript("FaceTrackerHost.getSelection()");
        if (latest && latest.ok && latest.clips && latest.clips.length > 0) {
          state.selection = latest;
          renderSelection(latest);
        }
      } catch (_) {}
    }

    const sel = state.selection;
    if (!sel || !sel.clips || sel.clips.length === 0) {
      setStatus("Select a video clip or nested sequence on the timeline first.", "err");
      return;
    }

    const clips = sel.clips;
    state.cancelled = false;
    setBusy(true);
    setProgress(0);

    try {
      let totalKeys = 0;
      let trackedClips = 0;
      let skippedClips = 0;

      // Write selected target face signature once if user picked a specific face
      let targetFacePath = "";
      if (state.selectedFaceId !== null) {
        const chosen = state.scannedFaces.find((f) => f.id === state.selectedFaceId);
        if (chosen) {
          targetFacePath = path.join(os.tmpdir(), `ppro_targetface_${Date.now()}.json`);
          fs.writeFileSync(
            targetFacePath,
            JSON.stringify({ x: chosen.x, y: chosen.y, hist: chosen.hist || [] }),
            "utf8"
          );
        }
      }

      try {
        for (let i = 0; i < clips.length; i++) {
          if (state.cancelled) break;
          const clip = clips[i];
          const prefix = clips.length > 1 ? `[${i + 1}/${clips.length}] ` : "";
          setStatus(`${prefix}Tracking ${clip.name}...`);

          const outPath = path.join(os.tmpdir(), `ppro_facetrack_${Date.now()}_${i}.json`);
          await runTracker(clip, outPath, targetFacePath, (pct) => {
            const overall = ((i + pct / 100) / clips.length) * 100;
            setProgress(overall);
            setStatus(`${prefix}Tracking ${clip.name} · ${Math.round(pct)}%`);
          });

          setStatus(`${prefix}Writing keyframes...`);
          const escapedPath = outPath.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
          const escapedSeqId = String(clip.seqId || "").replace(/\\/g, "\\\\").replace(/"/g, '\\"');
          const applyRes = await evalScript(
            `FaceTrackerHost.applyKeyframesFromFile("${escapedSeqId}", ${clip.trackIndex}, ${clip.clipIndex}, "${escapedPath}")`
          );

          try { fs.unlinkSync(outPath); } catch (_) {}

          if (!applyRes.ok) {
            throw new Error(`${prefix}${applyRes.error || "Failed applying keyframes."}`);
          }
          if (applyRes.skipped || applyRes.count === 0) {
            skippedClips++;
          } else {
            trackedClips++;
            totalKeys += applyRes.count;
          }
        }
      } finally {
        if (targetFacePath) {
          try { fs.unlinkSync(targetFacePath); } catch (_) {}
        }
      }

      if (!state.cancelled) {
        setProgress(100);
        const skipNote = skippedClips > 0 ? ` (${skippedClips} without face skipped)` : "";
        setStatus(
          `Done! ${totalKeys} keyframes across ${trackedClips} clip${trackedClips === 1 ? "" : "s"}${skipNote}.`,
          "ok"
        );
      }
    } catch (e) {
      if (!state.cancelled) {
        setStatus(e.message, "err");
      }
    } finally {
      setBusy(false);
    }
  });
})();
