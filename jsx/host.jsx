// Premiere Pro ExtendScript host for Face Tracker CEP Panel v2.0
// Supports single clips, multi-selection, AND Nested Sequences (automatically unwraps all cuts inside).

var FaceTrackerHost = (function () {
    function jsonEscape(str) {
        return String(str)
            .replace(/\\/g, "\\\\")
            .replace(/"/g, '\\"')
            .replace(/\r/g, "\\r")
            .replace(/\n/g, "\\n")
            .replace(/\t/g, "\\t");
    }

    function toJSON(val) {
        if (val === null || val === undefined) return "null";
        var t = typeof val;
        if (t === "number") return isFinite(val) ? String(val) : "null";
        if (t === "boolean") return val ? "true" : "false";
        if (t === "string") return '"' + jsonEscape(val) + '"';
        if (val instanceof Array) {
            var arr = [];
            for (var i = 0; i < val.length; i++) arr.push(toJSON(val[i]));
            return "[" + arr.join(",") + "]";
        }
        var pairs = [];
        for (var k in val) {
            if (val.hasOwnProperty(k)) {
                pairs.push('"' + jsonEscape(k) + '":' + toJSON(val[k]));
            }
        }
        return "{" + pairs.join(",") + "}";
    }

    function findMotionComponent(clip) {
        if (!clip || !clip.components) return null;
        for (var i = 0; i < clip.components.numItems; i++) {
            var c = clip.components[i];
            if (c.matchName === "AE.ADBE Motion" || c.displayName === "Motion") {
                return c;
            }
        }
        return null;
    }

    function findProp(comp, matchName, displayName) {
        if (!comp || !comp.properties) return null;
        for (var i = 0; i < comp.properties.numItems; i++) {
            var p = comp.properties[i];
            if (p.matchName === matchName || p.displayName === displayName) {
                return p;
            }
        }
        return null;
    }

    function findSequenceById(seqId) {
        if (!app.project || !app.project.sequences) return null;
        for (var i = 0; i < app.project.sequences.numSequences; i++) {
            var s = app.project.sequences[i];
            if (s.sequenceID === seqId) return s;
        }
        return null;
    }

    function findNestedSequence(projItem) {
        if (!projItem || !app.project || !app.project.sequences) return null;
        var isSeq = false;
        try { isSeq = projItem.isSequence(); } catch (e) {}
        if (!isSeq) return null;

        var targetNodeId = "";
        try { targetNodeId = projItem.nodeId; } catch (e) {}

        for (var i = 0; i < app.project.sequences.numSequences; i++) {
            var s = app.project.sequences[i];
            try {
                if (s.projectItem && targetNodeId && s.projectItem.nodeId === targetNodeId) {
                    return s;
                }
            } catch (e) {}
        }
        // Fallback by name
        for (var j = 0; j < app.project.sequences.numSequences; j++) {
            var s2 = app.project.sequences[j];
            if (s2.name === projItem.name) return s2;
        }
        return null;
    }

    function getSeqMeta(seq) {
        var seqW = seq.frameSizeHorizontal || 1920;
        var seqH = seq.frameSizeVertical || 1080;
        var fps = 30.0;
        try {
            var settings = seq.getSettings();
            if (settings && settings.videoFrameRate && settings.videoFrameRate.seconds > 0) {
                fps = 1.0 / settings.videoFrameRate.seconds;
            }
        } catch (e) {}
        return { seqW: seqW, seqH: seqH, fps: fps };
    }

    function readLeafClip(seq, seqMeta, trackIndex, clipIndex, clip, effIn, effOut, fromNestName) {
        var projItem = clip.projectItem;
        if (!projItem) return null;
        var mediaPath = "";
        try { mediaPath = projItem.getMediaPath(); } catch (e) {}
        if (!mediaPath) return null;

        var motion = findMotionComponent(clip);
        var posProp = findProp(motion, "ADBE Position", "Position");
        var scaleProp = findProp(motion, "ADBE Scale", "Scale");
        var scaleWProp = findProp(motion, "ADBE Scale Width", "Scale Width");
        var uniformProp = findProp(motion, "ADBE Uniform Scale", "Uniform Scale");
        var rotProp = findProp(motion, "ADBE Rotation", "Rotation");

        var initPos = [0.5, 0.5];
        var scaleY = 100.0;
        var scaleX = 100.0;
        var rotation = 0.0;

        try {
            if (posProp) {
                var pv = posProp.getValue();
                if (pv && pv.length >= 2) initPos = [pv[0], pv[1]];
            }
            if (scaleProp) {
                scaleY = Number(scaleProp.getValue()) || 100.0;
                scaleX = scaleY;
            }
            if (uniformProp && !uniformProp.getValue() && scaleWProp) {
                scaleX = Number(scaleWProp.getValue()) || scaleY;
            }
            if (rotProp) {
                rotation = Number(rotProp.getValue()) || 0.0;
            }
        } catch (e) {}

        var inSec = (effIn !== null && effIn !== undefined) ? effIn : clip.inPoint.seconds;
        var outSec = (effOut !== null && effOut !== undefined) ? effOut : clip.outPoint.seconds;

        return {
            seqId: seq.sequenceID,
            seqName: seq.name,
            trackIndex: trackIndex,
            clipIndex: clipIndex,
            name: clip.name,
            fromNest: fromNestName || "",
            mediaPath: mediaPath,
            inSec: inSec,
            outSec: outSec,
            startSec: clip.start.seconds,
            endSec: clip.end.seconds,
            durationSec: Math.max(0.01, outSec - inSec),
            seqW: seqMeta.seqW,
            seqH: seqMeta.seqH,
            fps: seqMeta.fps,
            initPosX: initPos[0],
            initPosY: initPos[1],
            scaleX: scaleX,
            scaleY: scaleY,
            rotation: rotation
        };
    }

    function collectFromNestedSequence(nestedSeq, winStart, winEnd, nestLabel, outClips, depth) {
        if (!nestedSeq || depth > 4) return;
        var meta = getSeqMeta(nestedSeq);
        var collected = [];

        for (var t = 0; t < nestedSeq.videoTracks.numTracks; t++) {
            var track = nestedSeq.videoTracks[t];
            var muted = false;
            try { muted = track.isMuted(); } catch (e) {}
            if (muted) continue;

            for (var c = 0; c < track.clips.numItems; c++) {
                var inner = track.clips[c];
                if (!inner || !inner.projectItem) continue;

                var cStart = inner.start.seconds;
                var cEnd = inner.end.seconds;
                if (cEnd <= winStart + 0.001 || cStart >= winEnd - 0.001) continue;

                var visStart = Math.max(cStart, winStart);
                var visEnd = Math.min(cEnd, winEnd);
                var span = Math.max(0.0001, cEnd - cStart);
                var speed = (inner.outPoint.seconds - inner.inPoint.seconds) / span;
                var effIn = inner.inPoint.seconds + (visStart - cStart) * speed;
                var effOut = inner.inPoint.seconds + (visEnd - cStart) * speed;

                var subNest = findNestedSequence(inner.projectItem);
                if (subNest) {
                    collectFromNestedSequence(subNest, effIn, effOut, nestLabel + " > " + inner.name, collected, depth + 1);
                } else {
                    var leaf = readLeafClip(nestedSeq, meta, t, c, inner, effIn, effOut, nestLabel);
                    if (leaf) collected.push(leaf);
                }
            }
        }

        // Sort chronologically so tracking walks cut-by-cut in timeline order
        collected.sort(function (a, b) {
            if (Math.abs(a.startSec - b.startSec) > 0.001) return a.startSec - b.startSec;
            return a.trackIndex - b.trackIndex;
        });

        for (var i = 0; i < collected.length; i++) {
            outClips.push(collected[i]);
        }
    }

    return {
        getSelection: function () {
            try {
                var seq = app.project ? app.project.activeSequence : null;
                if (!seq) return toJSON({ ok: false, empty: true, error: "No active sequence open." });

                var selected = [];
                for (var t = 0; t < seq.videoTracks.numTracks; t++) {
                    var track = seq.videoTracks[t];
                    for (var c = 0; c < track.clips.numItems; c++) {
                        var clip = track.clips[c];
                        if (clip.isSelected()) {
                            selected.push({ trackIndex: t, clipIndex: c, clip: clip });
                        }
                    }
                }

                if (selected.length === 0) {
                    return toJSON({ ok: false, empty: true, error: "Select a clip or nest on the timeline." });
                }

                var meta = getSeqMeta(seq);
                var clips = [];
                var nestCount = 0;
                var label = "";
                var fpParts = [seq.sequenceID];

                for (var i = 0; i < selected.length; i++) {
                    var entry = selected[i];
                    var cl = entry.clip;
                    var mp = "";
                    try { if (cl.projectItem) mp = cl.projectItem.getMediaPath(); } catch (e) {}
                    fpParts.push(
                        entry.trackIndex + ":" + entry.clipIndex + ":" +
                        cl.name + ":" +
                        cl.start.seconds.toFixed(3) + ":" +
                        cl.inPoint.seconds.toFixed(3) + ":" +
                        cl.outPoint.seconds.toFixed(3) + ":" + mp
                    );

                    var nested = findNestedSequence(cl.projectItem);
                    if (nested) {
                        nestCount++;
                        if (!label) label = cl.name;
                        collectFromNestedSequence(
                            nested,
                            cl.inPoint.seconds,
                            cl.outPoint.seconds,
                            cl.name,
                            clips,
                            0
                        );
                    } else {
                        if (!label) label = cl.name;
                        var leaf = readLeafClip(seq, meta, entry.trackIndex, entry.clipIndex, cl, null, null, "");
                        if (leaf) clips.push(leaf);
                    }
                }

                if (clips.length === 0) {
                    return toJSON({
                        ok: false,
                        empty: false,
                        error: "Selected item has no trackable video media (titles/adjustment layers cannot be tracked)."
                    });
                }

                return toJSON({
                    ok: true,
                    fingerprint: fpParts.join("|"),
                    selectedCount: selected.length,
                    nestCount: nestCount,
                    label: selected.length === 1 ? label : (selected.length + " timeline items"),
                    clips: clips
                });
            } catch (e) {
                return toJSON({ ok: false, error: "ExtendScript error: " + e.toString() });
            }
        },

        applyKeyframesFromFile: function (seqId, trackIndex, clipIndex, jsonFilePath) {
            try {
                var seq = findSequenceById(seqId) || (app.project ? app.project.activeSequence : null);
                if (!seq) return toJSON({ ok: false, error: "Target sequence not found." });

                var track = seq.videoTracks[trackIndex];
                if (!track) return toJSON({ ok: false, error: "Video track not found." });

                var clip = track.clips[clipIndex];
                if (!clip) return toJSON({ ok: false, error: "Clip not found on track." });

                var motion = findMotionComponent(clip);
                var posProp = findProp(motion, "ADBE Position", "Position");
                if (!posProp) return toJSON({ ok: false, error: "Motion -> Position property not found." });

                var f = new File(jsonFilePath);
                if (!f.exists) return toJSON({ ok: false, error: "Keyframe file missing." });
                f.encoding = "UTF-8";
                f.open("r");
                var raw = f.read();
                f.close();

                var data = eval("(" + raw + ")");
                var keys = data.keyframes;
                if (!keys || keys.length === 0) {
                    return toJSON({ ok: true, count: 0, skipped: true });
                }

                if (posProp.isTimeVarying()) {
                    posProp.setTimeVarying(false);
                }
                posProp.setTimeVarying(true);

                var count = keys.length;
                for (var i = 0; i < count; i++) {
                    var k = keys[i];
                    var t = Number(k[0]);
                    var x = Number(k[1]);
                    var y = Number(k[2]);
                    var isLast = (i === count - 1);
                    posProp.addKey(t);
                    posProp.setValueAtKey(t, [x, y], isLast);
                }

                return toJSON({ ok: true, count: count, cuts: data.cuts || 0 });
            } catch (e) {
                return toJSON({ ok: false, error: "Failed applying keyframes: " + e.toString() });
            }
        },

        clearClipKeyframes: function (targetsJson) {
            try {
                var targets = eval("(" + targetsJson + ")");
                var cleared = 0;
                for (var i = 0; i < targets.length; i++) {
                    var item = targets[i];
                    var seq = findSequenceById(item.seqId) || (app.project ? app.project.activeSequence : null);
                    if (!seq) continue;
                    var track = seq.videoTracks[item.trackIndex];
                    if (!track) continue;
                    var clip = track.clips[item.clipIndex];
                    if (!clip) continue;
                    var motion = findMotionComponent(clip);
                    var posProp = findProp(motion, "ADBE Position", "Position");
                    if (posProp) {
                        if (posProp.isTimeVarying()) {
                            posProp.setTimeVarying(false);
                        }
                        posProp.setValue([0.5, 0.5], true);
                        cleared++;
                    }
                }
                return toJSON({ ok: true, cleared: cleared });
            } catch (e) {
                return toJSON({ ok: false, error: "Clear failed: " + e.toString() });
            }
        }
    };
})();
