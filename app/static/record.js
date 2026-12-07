// Recording page: record with the browser's MediaRecorder (or pick a file),
// upload it, and open the feedback page when the pipeline is done.

const box = document.getElementById("recorder");
const readingId = box.dataset.readingId;
const startButton = document.getElementById("start");
const stopButton = document.getElementById("stop");
const submitButton = document.getElementById("submit");
const fileInput = document.getElementById("file");
const playback = document.getElementById("playback");
const timer = document.getElementById("timer");
const statusLine = document.getElementById("status");
const errorLine = document.getElementById("error");

let recorder = null;
let recording = null;   // the recorded Blob, once stopped
let timerId = null;

function showError(message) {
  errorLine.textContent = message;
  errorLine.hidden = false;
}

function extensionFor(mimeType) {
  if (mimeType.includes("webm")) return ".webm";
  if (mimeType.includes("ogg")) return ".ogg";
  if (mimeType.includes("mp4")) return ".m4a";
  return ".audio";
}

startButton.addEventListener("click", async () => {
  errorLine.hidden = true;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (err) {
    showError("Couldn't use the microphone: " + err.message);
    return;
  }
  const chunks = [];
  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (event) => chunks.push(event.data);
  recorder.onstop = () => {
    recording = new Blob(chunks, { type: recorder.mimeType });
    stream.getTracks().forEach((track) => track.stop());
    playback.src = URL.createObjectURL(recording);
    playback.hidden = false;
    submitButton.disabled = false;
  };
  recorder.start();

  const startedAt = Date.now();
  timerId = setInterval(() => {
    const seconds = Math.floor((Date.now() - startedAt) / 1000);
    timer.textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }, 500);
  startButton.disabled = true;
  stopButton.disabled = false;
  submitButton.disabled = true;
});

stopButton.addEventListener("click", () => {
  recorder.stop();
  clearInterval(timerId);
  startButton.disabled = false;
  startButton.textContent = "● Record again";
  stopButton.disabled = true;
});

fileInput.addEventListener("change", () => {
  submitButton.disabled = fileInput.files.length === 0 && recording === null;
});

submitButton.addEventListener("click", async () => {
  const form = new FormData();
  if (fileInput.files.length > 0) {
    form.append("audio", fileInput.files[0]);
  } else if (recording) {
    form.append("audio", recording, "recording" + extensionFor(recording.type));
  } else {
    return;
  }

  submitButton.disabled = true;
  startButton.disabled = true;
  errorLine.hidden = true;
  statusLine.textContent = "Transcribing and checking your explanation… this can take up to a minute.";

  try {
    const response = await fetch(`/readings/${readingId}/attempts`, { method: "POST", body: form });
    // A crash on the server returns plain text, not JSON: still show a clear message.
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || data.detail ||
        `The server had a problem (HTTP ${response.status}). Please try again in a minute.`);
    }
    window.location.href = data.url;
  } catch (err) {
    statusLine.textContent = "";
    showError(err.message.startsWith("Failed to fetch")
      ? "Couldn't reach the Retell server. Is it still running?"
      : err.message);
    submitButton.disabled = false;
    startButton.disabled = false;
  }
});
