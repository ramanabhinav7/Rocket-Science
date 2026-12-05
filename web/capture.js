// Camera preview, microphone recording and the frame picker (LLD 12.1).
// The camera stream is video only. The microphone is opened only while recording, so the phone's
// own voice is never recorded and Android does not duck speech while the camera is on.

export const SHARP_MIN = 60; // Laplacian variance on a 320 px grey frame; tune on the demo phone.

const SAMPLE_MS = 300;
const DIFF_KEEP = 6; // mean grey difference that makes a frame "different"
const MAX_FRAMES = 5;
const MAX_WORKING_FRAMES = 8;
const MAX_RECORD_MS = 20000;
const MIN_RECORD_MS = 700;
const FRAME_MAX_SIDE = 1280;
const JPEG_QUALITY = 0.8;
const SMALL_SIDE = 320;
const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'];

let videoStream = null;
let rec = null;

const small = document.createElement('canvas');
const smallCtx = small.getContext('2d', { willReadFrequently: true });
const lastCanvas = document.createElement('canvas'); // full-size copy of the latest acceptable frame

export async function startCamera(videoEl, facing = 'environment') {
  stopCamera(videoEl);
  videoStream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode: { ideal: facing }, width: { ideal: 1280 } },
    audio: false,
  });
  videoEl.muted = true;
  videoEl.playsInline = true;
  videoEl.srcObject = videoStream;
  await videoEl.play().catch(() => {});
}

export function stopCamera(videoEl) {
  if (videoStream) videoStream.getTracks().forEach((track) => track.stop());
  videoStream = null;
  if (videoEl) videoEl.srcObject = null;
}

export function pickAudioMime() {
  if (!('MediaRecorder' in window)) return null;
  for (const mime of MIME_CANDIDATES) {
    if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return '';
}

export function isRecording() {
  return rec !== null;
}

// Starts the microphone and the frame sampler. onUpdate({frames, ms}) reports progress;
// onAutoStop() fires at 20 s so the caller can finish the turn.
export async function startRecording(videoEl, { onUpdate, onAutoStop } = {}) {
  if (rec) return;
  const mime = pickAudioMime();
  if (mime === null) throw new Error('no_media_recorder');
  const mic = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true },
  });
  const recorder = new MediaRecorder(mic, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  recorder.ondataavailable = (e) => {
    if (e.data && e.data.size) chunks.push(e.data);
  };
  recorder.start();
  rec = {
    recorder,
    mic,
    chunks,
    video: videoEl,
    startedAt: performance.now(),
    kept: [],
    last: null,
    tick: 0,
    pending: [],
    onUpdate,
  };
  rec.timer = setInterval(sampleFrame, SAMPLE_MS);
  rec.autoTimer = setTimeout(() => onAutoStop && onAutoStop(), MAX_RECORD_MS);
  sampleFrame();
}

// Stops recording. Resolves to {tooShort: true}, or {audio, mime, filename, frames, durationMs}.
export async function stopRecording() {
  if (!rec) return null;
  const r = rec;
  rec = null;
  clearInterval(r.timer);
  clearTimeout(r.autoTimer);
  const durationMs = performance.now() - r.startedAt;

  // Always add the latest acceptable frame, so a steady screen still gives 2 frames.
  if (r.last && !r.kept.some((k) => k.tick === r.last.tick)) {
    const item = { sharp: r.last.sharp, tick: r.last.tick, blob: null };
    r.kept.push(item);
    r.pending.push(toJpeg(lastCanvas).then((blob) => (item.blob = blob)));
  } else if (!r.kept.length && videoReady(r.video)) {
    // Nothing passed the sharpness check (dark or shaky): send the current frame anyway.
    const item = { sharp: 0, tick: r.tick + 1, blob: null };
    r.kept.push(item);
    r.pending.push(toJpeg(drawFull(r.video, document.createElement('canvas'))).then((blob) => (item.blob = blob)));
  }

  const audio = await new Promise((resolve) => {
    const build = () => resolve(new Blob(r.chunks, { type: baseMime(r.recorder.mimeType || (r.chunks[0] && r.chunks[0].type)) }));
    if (r.recorder.state === 'inactive') build();
    else {
      r.recorder.onstop = build;
      r.recorder.stop();
    }
  });
  r.mic.getTracks().forEach((track) => track.stop());
  await Promise.all(r.pending);

  if (durationMs < MIN_RECORD_MS) return { tooShort: true };

  const frames = r.kept
    .filter((k) => k.blob)
    .sort((a, b) => b.sharp - a.sharp)
    .slice(0, MAX_FRAMES)
    .sort((a, b) => a.tick - b.tick)
    .map((k) => k.blob);
  const mime = audio.type || 'audio/webm';
  return {
    audio,
    mime,
    filename: mime.includes('mp4') ? 'clip.mp4' : 'clip.webm',
    frames,
    durationMs,
  };
}

function baseMime(mime) {
  return String(mime || 'audio/webm').split(';')[0];
}

function videoReady(v) {
  return v && v.readyState >= 2 && v.videoWidth > 0 && v.videoHeight > 0;
}

function sampleFrame() {
  if (!rec || !videoReady(rec.video)) return;
  const r = rec;
  r.tick += 1;
  const grey = greyFrame(r.video);
  const sharp = laplacianVariance(grey);
  if (sharp >= SHARP_MIN) {
    drawFull(r.video, lastCanvas);
    r.last = { grey, sharp, tick: r.tick };
    const prev = r.kept[r.kept.length - 1];
    if (!prev || meanDiff(grey, prev.grey) > DIFF_KEEP) {
      const item = { grey, sharp, tick: r.tick, blob: null };
      r.kept.push(item);
      r.pending.push(toJpeg(drawFull(r.video, document.createElement('canvas'))).then((blob) => (item.blob = blob)));
      if (r.kept.length > MAX_WORKING_FRAMES) dropLeastSharp(r.kept);
    }
  }
  if (r.onUpdate) r.onUpdate({ frames: Math.min(r.kept.length + (r.last && !r.kept.some((k) => k.tick === r.last.tick) ? 1 : 0), MAX_FRAMES), ms: performance.now() - r.startedAt });
}

// Keep the newest kept frame (it is the reference for "different"); drop the blurriest of the rest.
function dropLeastSharp(kept) {
  let worst = 0;
  for (let i = 1; i < kept.length - 1; i += 1) if (kept[i].sharp < kept[worst].sharp) worst = i;
  kept.splice(worst, 1);
}

function greyFrame(video) {
  const scale = SMALL_SIDE / Math.max(video.videoWidth, video.videoHeight);
  const w = Math.max(16, Math.round(video.videoWidth * scale));
  const h = Math.max(16, Math.round(video.videoHeight * scale));
  if (small.width !== w || small.height !== h) {
    small.width = w;
    small.height = h;
  }
  smallCtx.drawImage(video, 0, 0, w, h);
  const data = smallCtx.getImageData(0, 0, w, h).data;
  const g = new Float32Array(w * h);
  for (let i = 0, j = 0; i < g.length; i += 1, j += 4) {
    g[i] = 0.299 * data[j] + 0.587 * data[j + 1] + 0.114 * data[j + 2];
  }
  return { g, w, h };
}

function laplacianVariance({ g, w, h }) {
  let sum = 0;
  let sumSq = 0;
  let n = 0;
  for (let y = 1; y < h - 1; y += 1) {
    for (let x = 1; x < w - 1; x += 1) {
      const i = y * w + x;
      const v = 4 * g[i] - g[i - 1] - g[i + 1] - g[i - w] - g[i + w];
      sum += v;
      sumSq += v * v;
      n += 1;
    }
  }
  if (!n) return 0;
  const mean = sum / n;
  return sumSq / n - mean * mean;
}

function meanDiff(a, b) {
  if (!a || !b || a.g.length !== b.g.length) return Infinity;
  let s = 0;
  for (let i = 0; i < a.g.length; i += 1) s += Math.abs(a.g[i] - b.g[i]);
  return s / a.g.length;
}

function drawFull(video, canvas) {
  const scale = Math.min(1, FRAME_MAX_SIDE / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas;
}

function toJpeg(canvas) {
  return new Promise((resolve) => canvas.toBlob((blob) => resolve(blob), 'image/jpeg', JPEG_QUALITY));
}
