// One camera per Streamlit component. Only a click can open or resume it.
const cameras = new WeakMap();
const GAP = 700, OPEN_TIMEOUT = 15000, PREVIEW_TIMEOUT = 60000, ACK_TIMEOUT = 30000;

function jpeg(video) {
  const width = video.videoWidth, height = video.videoHeight;
  if (!width || !height || video.readyState < 2) throw new Error("No frame");
  const scale = Math.min(1, 1024 / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  // Match the server's 1 MiB limit even on noisy, high-detail camera input.
  const prefix = "data:image/jpeg;base64,";
  const maxLength = prefix.length + Math.floor(1024 * 1024 / 3) * 4;
  let url = canvas.toDataURL("image/jpeg", 0.88);
  if (url.length > maxLength) url = canvas.toDataURL("image/jpeg", 0.7);
  if (!url.startsWith(prefix) || url.length <= prefix.length || url.length > maxLength) {
    throw new Error("Invalid JPEG");
  }
  return url;
}

function stopTracks(stream) {
  for (const track of stream?.getTracks() ?? []) {
    track.onended = null;
    track.stop();
  }
}

function camera(root, initial) {
  const {token, limit} = initial;
  let ack = initial.ack, pending = 0, nextShot = 0, facing = "environment";
  let stream, opening = false, scanning = false, finished = false;
  let generation = 0, shotTimer, watchTimer, ackTimer, deadline, send;
  const video = root.querySelector("video");
  const note = root.querySelector(".note");
  const start = root.querySelector(".start");
  const scan = root.querySelector(".scan");
  const flip = root.querySelector(".flip");
  const stop = root.querySelector(".stop");
  const progress = () => ack + " of " + limit + " frames checked.";
  const connected = () => root.isConnected !== false && video.isConnected !== false &&
    !document.hidden && navigator.onLine !== false;

  function show(message) {
    note.textContent = message;
    video.hidden = !stream;
    start.hidden = !!(opening || stream || pending || finished);
    stop.hidden = !opening && !stream;
    flip.hidden = scan.hidden = !stream || opening || scanning;
  }

  // Invalidate all previous getUserMedia, play and timer callbacks.
  function release() {
    generation++;
    clearTimeout(shotTimer);
    clearTimeout(watchTimer);
    opening = scanning = false;
    video.onerror = null;
    stopTracks(stream);
    stream = null;
    video.srcObject = null;
  }

  function pause(message) {
    release();
    show(message + (pending ? " Waiting for the last frame." : " " + progress()));
  }

  function finish(message) {
    finished = true;
    clearTimeout(ackTimer);
    release();
    show(message);
  }

  function watch(id) {
    if (id !== generation) return;
    if (!connected()) return pause("Camera paused.");
    if (!scanning && performance.now() >= deadline) {
      return pause(opening ? "Camera timed out. Check permission and retry." : "Preview timed out.");
    }
    watchTimer = setTimeout(() => watch(id), 500);
  }

  function shoot(id) {
    if (id !== generation || !scanning || pending || finished) return;
    if (!connected()) return pause("Camera paused.");
    const delay = nextShot - performance.now();
    if (delay > 0) {
      shotTimer = setTimeout(() => shoot(id), Math.ceil(delay));
      return;
    }
    let image;
    try { image = jpeg(video); }
    catch { return pause("Couldn’t read a frame. Restart the camera."); }
    nextShot = performance.now() + GAP;
    const sequence = ack + 1;
    pending = sequence;
    if (sequence === limit) release();
    show("Checking frame " + sequence + " of " + limit + "…");
    // Keep the outstanding sequence even if the user stops while it is in flight.
    const failed = () => {
      if (!finished && pending === sequence) finish("Frame not confirmed. Restart the scan.");
    };
    ackTimer = setTimeout(failed, ACK_TIMEOUT);
    try {
      Promise.resolve(send("sample", {token, sequence, image})).catch(failed);
    } catch { failed(); }
  }

  async function open() {
    if (finished || opening || scanning || pending) return;
    release();
    if (!connected()) return show("Camera paused. Return to this page to start.");
    const id = generation;
    opening = true;
    show("Opening the camera…");
    deadline = performance.now() + OPEN_TIMEOUT;
    watch(id);
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {facingMode: {ideal: facing}, width: {ideal: 1280}, height: {ideal: 960}}
      });
      if (id !== generation) return stopTracks(media);
      stream = media;
      if (!connected()) return pause("Camera paused.");
      const interrupted = () => {
        if (id === generation) pause("Camera disconnected. Start again.");
      };
      for (const track of stream.getTracks()) track.onended = interrupted;
      video.onerror = interrupted;
      video.style.transform = facing === "user" ? "scaleX(-1)" : "";
      video.srcObject = media;
      video.hidden = false;
      await video.play();
      if (id !== generation) return;
      if (!connected()) return pause("Camera paused.");
      opening = false;
      deadline = performance.now() + PREVIEW_TIMEOUT;
      show("Preview only. " + progress() + " Frame the class, then begin the scan.");
    } catch {
      if (id === generation) pause("Camera unavailable. Check permission and try again.");
    }
  }

  function update(data, trigger) {
    if (finished || data.ack < ack) return;
    send = trigger;
    if (data.error) return finish(data.error);
    if (data.done || ack === limit) return finish("Scan complete. Review the results.");
    if (!pending || data.ack !== pending) return;
    ack = pending;
    pending = 0;
    clearTimeout(ackTimer);
    if (ack === limit) return finish("Scan complete. Review the results.");
    if (!scanning) return show("Camera stopped. " + progress());
    show(progress() + " Keep the camera steady.");
    shoot(generation);
  }

  function suspend() {
    if (opening || stream) pause("Camera paused.");
  }
  const visibility = () => { if (document.hidden) suspend(); };
  start.onclick = () => { if (!stream) return open(); };
  scan.onclick = () => {
    if (!stream || opening || scanning || pending || finished) return;
    scanning = true;
    shoot(generation);
  };
  flip.onclick = () => {
    if (!stream || opening || scanning) return;
    facing = facing === "environment" ? "user" : "environment";
    return open();
  };
  stop.onclick = () => pause("Camera stopped.");
  show(progress() + " Start the camera to preview the class.");
  document.addEventListener("visibilitychange", visibility);
  window.addEventListener("pagehide", suspend);
  window.addEventListener("offline", suspend);
  return {
    token, video, update,
    destroy() {
      finished = true;
      clearTimeout(ackTimer);
      release();
      start.onclick = scan.onclick = flip.onclick = stop.onclick = null;
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", suspend);
      window.removeEventListener("offline", suspend);
    }
  };
}

export default function ({parentElement: root, data, setTriggerValue}) {
  let instance = cameras.get(root);
  if (!instance || instance.token !== data.token || instance.video !== root.querySelector("video")) {
    instance?.destroy();
    instance = camera(root, data);
    cameras.set(root, instance);
  }
  instance.update(data, setTriggerValue);
  // A render can run the previous cleanup immediately before the next update.
  // Only the last render may close the camera, never an earlier acknowledgement.
  const cleanup = () => queueMicrotask(() => {
    if (cameras.get(root) === instance && instance.cleanup === cleanup) {
      instance.destroy();
      cameras.delete(root);
    }
  });
  instance.cleanup = cleanup;
  return cleanup;
}
