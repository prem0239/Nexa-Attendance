// Streamlit v2. Only an explicit click starts either permission request.
export default function ({parentElement, data, setTriggerValue}) {
  const root = parentElement;
  const el = selector => root.querySelector(selector);
  const start = el(".start"), capture = el(".capture"), swap = el(".swap");
  const video = el("video"), prompt = el(".prompt"), note = el(".note");
  if (data.mode === "support") {
    start.hidden = true;
    const policy = document.permissionsPolicy || document.featurePolicy;
    const allowed = feature => !policy?.allowsFeature || policy.allowsFeature(feature);
    const camera = navigator.mediaDevices?.getUserMedia && allowed("camera");
    const location = navigator.geolocation && allowed("geolocation");
    note.textContent = "Browser support · Camera " + (camera ? "available" : "unavailable") +
      " · Location " + (location ? "available" : "unavailable") +
      ". Device permissions are checked when you start.";
    return;
  }
  const live = data.mode === "motion", locationOnly = data.mode === "location";
  const defaultText = locationOnly ? "Use my location and start session"
    : live ? "Start live face check" : data.location ? "Use my location and scan" : "Open QR scanner";
  let stream, timer, timeout, detector, fix, facing = live ? "user" : "environment";
  let gone = false, done = false, generation = 0;
  let sequence = [];
  start.textContent = defaultText;
  const current = id => !gone && !done && id === generation;
  const stop = () => {
    generation++;
    clearTimeout(timer);
    clearTimeout(timeout);
    if (stream) stream.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    video.hidden = capture.hidden = swap.hidden = true;
    sequence = [];
    fix = null;
  };
  const reset = error => {
    stop();
    start.disabled = start.hidden = false;
    start.textContent = defaultText;
    prompt.textContent = "";
    note.textContent = error;
  };
  const emit = result => {
    if (done || gone) return;
    done = true;
    stop();
    start.hidden = true;
    prompt.textContent = "Checking…";
    note.textContent = "";
    setTriggerValue("capture", result);
  };
  const snapshot = () => {
    const canvas = document.createElement("canvas");
    const limit = live ? 720 : 1080;
    const scale = Math.min(1, limit / Math.max(video.videoWidth, video.videoHeight));
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    if (!canvas.width || !canvas.height) throw new Error("Camera unavailable");
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.9);
  };
  const position = () => new Promise((resolve, reject) => {
    if (!navigator.geolocation) return reject(new Error("Location unavailable"));
    navigator.geolocation.getCurrentPosition(pos => resolve({
      lat: pos.coords.latitude, lon: pos.coords.longitude,
      accuracy: pos.coords.accuracy, time: pos.timestamp
    }), reject, {enableHighAccuracy: true, maximumAge: 0, timeout: 14000});
  });
  const reading = () => fix ? {lat: fix.lat, lon: fix.lon, accuracy: fix.accuracy,
    age: Math.max(0, (Date.now() - fix.time) / 1000)} : null;
  const step = (index, id) => {
    if (!current(id)) return;
    prompt.textContent = data.prompts[index];
    note.textContent = "Step " + (index + 1) + " of 4 · Hold until the prompt changes";
    timer = setTimeout(() => {
      if (!current(id)) return;
      try { sequence.push(snapshot()); }
      catch { reset("Camera interrupted. Start again."); return; }
      if (index === 3) emit({frames: sequence});
      else step(index + 1, id);
    }, 1900);
  };
  const scan = async id => {
    if (!current(id) || !detector) return;
    try {
      const codes = await detector.detect(video);
      if (!current(id)) return;
      const valid = codes.find(c => /^NEXA3:[0-9A-F]{32}$/.test(c.rawValue));
      if (valid) { emit({code:valid.rawValue, location:reading()}); return; }
    } catch { return; } // The manual capture button still works.
    timer = setTimeout(() => scan(id), 300);
  };
  const open = async () => {
    stop();
    const id = generation;
    start.disabled = true;
    note.textContent = "";
    if (locationOnly || data.location) {
      prompt.textContent = "Waiting for a one-time location reading…";
      try {
        const result = await position();
        if (!current(id)) return;
        fix = result;
        if (locationOnly) { emit({location:reading()}); return; }
      } catch {
        if (current(id)) reset("Location unavailable. Allow precise location in your browser, or use teacher review.");
        return;
      }
    }
    prompt.textContent = "Opening the camera…";
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        video: {facingMode: {ideal:facing}, width:{ideal:1280}, height:{ideal:960}}, audio:false
      });
      if (!current(id)) { media.getTracks().forEach(track => track.stop()); return; }
      stream = media;
      video.srcObject = media;
      video.style.transform = facing === "user" ? "scaleX(-1)" : "";
      video.hidden = false;
      await video.play();
      if (!current(id)) return;
      start.hidden = false;
      start.disabled = false;
      start.textContent = "Stop camera";
      if (live) { step(0,id); return; }
      timeout = setTimeout(() => {
        if (current(id)) reset("Scanner paused. Open it again when the QR is visible.");
      }, data.location ? 27000 : 60000);
      prompt.textContent = "Center the teacher’s attendance QR";
      note.textContent = "Keep all four corners in view. Tap Scan QR if needed.";
      capture.hidden = swap.hidden = false;
      if ("BarcodeDetector" in window) {
        try { detector = new BarcodeDetector({formats:["qr_code"]}); scan(id); }
        catch { detector = null; }
      }
    } catch {
      if (current(id)) reset("Camera unavailable. Allow camera access, close other camera apps and retry.");
    }
  };
  start.onclick = () => {
    if (stream) reset("Camera stopped.");
    else return open();
  };
  swap.onclick = () => { facing = facing === "user" ? "environment" : "user"; return open(); };
  capture.onclick = () => {
    if (!stream || done) return;
    try { emit({frame:snapshot(), location:reading()}); }
    catch { reset("Couldn’t read the camera. Try again."); }
  };
  const suspend = () => {
    if (document.hidden && !done) reset("Camera paused. Restart when ready.");
  };
  document.addEventListener("visibilitychange", suspend);
  return () => { gone = true; stop(); document.removeEventListener("visibilitychange", suspend); };
}
