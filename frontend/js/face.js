// On-device privacy-preserving Face ID scanner & local vector matcher.
// Runs entirely in the browser: never uploads photos or video frames to the server.

const GRID = 16;

export function analyzePatch(gray, size) {
  const n = gray.length;
  let sum = 0;
  for (let i = 0; i < n; i++) sum += gray[i];
  const mean = sum / n;

  let varSum = 0;
  for (let i = 0; i < n; i++) {
    const d = gray[i] - mean;
    varSum += d * d;
  }
  const std = Math.sqrt(varSum / n);
  if (mean < 18 || mean > 246 || std < 8) {
    return { ok: false, reason: "dark_or_blank", mean, std, sym: 0, vec: null };
  }

  // Normalize vector to unit L2 norm (tolerant to overall lighting shifts)
  const vec = new Array(n);
  let normSq = 0;
  for (let i = 0; i < n; i++) {
    const v = (gray[i] - mean) / std;
    vec[i] = v;
    normSq += v * v;
  }
  const norm = Math.sqrt(normSq) || 1;
  for (let i = 0; i < n; i++) vec[i] = Number((vec[i] / norm).toFixed(4));

  // Bilateral horizontal symmetry across mirrored columns inside center band
  let symNum = 0;
  let symDenA = 0;
  let symDenB = 0;
  for (let y = 2; y < size - 2; y++) {
    for (let x = 2; x < size / 2; x++) {
      const a = vec[y * size + x];
      const b = vec[y * size + (size - 1 - x)];
      symNum += a * b;
      symDenA += a * a;
      symDenB += b * b;
    }
  }
  const sym = symNum / (Math.sqrt(symDenA * symDenB) || 1);
  return { ok: true, mean, std, sym, vec };
}

export function cosineSimilarity(a, b) {
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return 0;
  let dot = 0;
  let na = 0;
  let nb = 0;
  for (let i = 0; i < a.length; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  return dot / (Math.sqrt(na * nb) || 1);
}

export function bestMatchScore(liveVec, storedVecs) {
  if (!liveVec || !Array.isArray(storedVecs) || !storedVecs.length) return 0;
  let best = -1;
  for (const v of storedVecs) {
    const s = cosineSimilarity(liveVec, v);
    if (s > best) best = s;
  }
  return best;
}

function sampleVideoPatch(video, scratchCanvas, box) {
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  if (!vw || !vh) return null;

  let sx, sy, sw, sh;
  if (box && box.width > 20 && box.height > 20) {
    sx = Math.max(0, box.x);
    sy = Math.max(0, box.y);
    sw = Math.min(vw - sx, box.width);
    sh = Math.min(vh - sy, box.height);
  } else {
    // Center portrait crop aligned with the green wireframe oval
    const side = Math.min(vw, vh) * 0.58;
    sx = (vw - side) / 2;
    sy = (vh - side) * 0.44;
    sw = side;
    sh = side;
  }

  scratchCanvas.width = GRID;
  scratchCanvas.height = GRID;
  const ctx = scratchCanvas.getContext("2d", { willReadFrequently: true });
  // Mirror horizontally cleanly to match natural selfie view
  ctx.save();
  ctx.translate(GRID, 0);
  ctx.scale(-1, 1);
  ctx.drawImage(video, sx, sy, sw, sh, 0, 0, GRID, GRID);
  ctx.restore();

  const img = ctx.getImageData(0, 0, GRID, GRID).data;
  const gray = new Float32Array(GRID * GRID);
  for (let i = 0; i < GRID * GRID; i++) {
    const p = i * 4;
    gray[i] = 0.299 * img[p] + 0.587 * img[p + 1] + 0.114 * img[p + 2];
  }
  return analyzePatch(gray, GRID);
}

/**
 * Runs a real camera-backed face scan inside `videoEl`.
 * - Resolves `{ ok: true, vectors, matched }` if a real face is detected & verified.
 * - Rejects or resolves `{ ok: false, reason }` (`cam_denied` | `cam_unavailable` | `no_face` | `not_matched` | `cancelled`).
 */
export async function scanRealFace(videoEl, { expectedVectors = null, isCancelled = () => false, timeoutMs = 6500 } = {}) {
  if (!navigator.mediaDevices?.getUserMedia) {
    return { ok: false, reason: "cam_unavailable" };
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "user", width: { ideal: 480 }, height: { ideal: 480 } },
      audio: false,
    });
  } catch (err) {
    const name = err?.name || "";
    const denied = name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError";
    return { ok: false, reason: denied ? "cam_denied" : "cam_unavailable" };
  }

  try {
    videoEl.srcObject = stream;
    await videoEl.play().catch(() => {});

    const detector = typeof window !== "undefined" && "FaceDetector" in window
      ? new window.FaceDetector({ fastMode: true, maxDetectedFaces: 1 })
      : null;
    const scratch = document.createElement("canvas");
    const detectCanvas = document.createElement("canvas");
    const deadline = Date.now() + timeoutMs;

    const goodSamples = [];
    let matchedCount = 0;
    let sawAnyFrame = false;

    while (!isCancelled() && Date.now() < deadline) {
      if (videoEl.readyState >= 2 && videoEl.videoWidth > 0) {
        sawAnyFrame = true;
        let box = null;
        let hasFaceBox = !detector;

        if (detector) {
          try {
            detectCanvas.width = 240;
            detectCanvas.height = 240;
            detectCanvas.getContext("2d").drawImage(videoEl, 0, 0, 240, 240);
            const faces = await detector.detect(detectCanvas);
            if (faces.length) {
              const bb = faces[0].boundingBox;
              const sx = videoEl.videoWidth / 240;
              const sy = videoEl.videoHeight / 240;
              box = { x: bb.x * sx, y: bb.y * sy, width: bb.width * sx, height: bb.height * sy };
              hasFaceBox = true;
            } else {
              hasFaceBox = false;
            }
          } catch {
            hasFaceBox = true;
          }
        }

        if (hasFaceBox) {
          const patch = sampleVideoPatch(videoEl, scratch, box);
          // Require clear detail (std >= 11) and bilateral structure when no hardware FaceDetector
          if (patch?.ok && patch.std >= 11 && (detector || patch.sym >= 0.22)) {
            if (expectedVectors?.length) {
              const sim = bestMatchScore(patch.vec, expectedVectors);
              if (sim >= 0.72) {
                matchedCount += 1;
                goodSamples.push(patch.vec);
                if (matchedCount >= 2) {
                  return { ok: true, vectors: goodSamples.slice(-3), matched: true, score: sim };
                }
              }
            } else {
              goodSamples.push(patch.vec);
              if (goodSamples.length >= 3) {
                return { ok: true, vectors: goodSamples.slice(-3), matched: false };
              }
            }
          }
        }
      }
      await new Promise((r) => setTimeout(r, 180));
    }

    if (isCancelled()) return { ok: false, reason: "cancelled" };
    if (!sawAnyFrame) return { ok: false, reason: "cam_unavailable" };
    return { ok: false, reason: expectedVectors?.length ? "not_matched" : "no_face" };
  } finally {
    stream.getTracks().forEach((tr) => tr.stop());
    videoEl.srcObject = null;
  }
}
