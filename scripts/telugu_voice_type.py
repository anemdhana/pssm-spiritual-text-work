from __future__ import annotations

"""telugu_voice_type.py — Live Telugu dictation, same recognizer as speechtyping.com.

speechtyping.com types Telugu by calling Google Chrome's Web Speech API
with language te-IN. This script opens that same recognizer, shows the
words as you speak, and saves them to a text file.

Needs:
    Google Chrome, a microphone, and an internet connection.
    No pip packages.

Usage:
    python scripts/telugu_voice_type.py
    python scripts/telugu_voice_type.py --out notes/today.txt
    python scripts/telugu_voice_type.py --out notes/today.txt --fresh

Speak a little slowly and clearly. Punctuation is a spoken command,
for example "కామా" or "పూర్తి స్టాప్". The Chrome window lists them.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PAGE = r"""<!DOCTYPE html>
<html lang="te">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>తెలుగు స్పీచ్ టు టెక్స్ట్</title>
<style>
  :root { color-scheme: light; }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: "Nirmala UI", "Noto Sans Telugu", "Segoe UI", sans-serif;
    background: #f4f7fb; color: #1c2430;
  }
  main { max-width: 920px; margin: 0 auto; padding: 28px 20px 48px; }
  h1 { font-size: 1.6rem; margin: 0 0 6px; }
  .sub { margin: 0 0 18px; color: #526072; line-height: 1.45; }
  .panel {
    background: #e7f4fb; border: 1px solid #c5e2f2; border-radius: 14px;
    padding: 18px; margin-bottom: 14px;
  }
  .row { display: flex; gap: 14px; align-items: center; }
  button.mic {
    width: 64px; height: 64px; border-radius: 50%; border: 0; cursor: pointer;
    background: #e23b3b; color: white; font-size: 28px; flex: 0 0 auto;
    box-shadow: 0 6px 16px rgba(226, 59, 59, .28);
  }
  button.mic.on { background: #d97706; box-shadow: 0 0 0 8px rgba(217, 119, 6, .18); }
  #status { font-size: 1.05rem; }
  label { display: block; font-size: .85rem; color: #526072; margin: 8px 0 6px; }
  #interim, #final {
    width: 100%; border: 1px solid #d5dee8; border-radius: 10px; padding: 12px 14px;
    font: inherit; font-size: 1.2rem; line-height: 1.65; background: white;
  }
  #interim { min-height: 64px; color: #5c6b7a; }
  #final { min-height: 280px; resize: vertical; }
  .tools { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  .tools button, .ghost {
    border: 1px solid #c9d4e0; background: white; border-radius: 8px;
    padding: 8px 12px; cursor: pointer; font: inherit;
  }
  details { margin-top: 16px; }
  summary { cursor: pointer; font-weight: 600; }
  ul.cmds { columns: 2; padding-left: 18px; margin: 10px 0 0; }
  ul.cmds li { break-inside: avoid; margin: 0 0 6px; }
  code { font-family: "Nirmala UI", Consolas, monospace; }
  .path { font-size: .85rem; color: #526072; margin-top: 8px; word-break: break-all; }
  @media (max-width: 700px) { ul.cmds { columns: 1; } }
</style>
</head>
<body>
<main>
  <h1>తెలుగు స్పీచ్ టు టెక్స్ట్</h1>
  <p class="sub">Chrome తెలుగు రికగ్నైజర్ (te-IN) — speechtyping.com వాడే అదే ఇంజన్. మైక్ నొక్కి, స్పష్టంగా మాట్లాడండి.</p>
  <div class="panel">
    <div class="row">
      <button class="mic" id="mic" type="button" aria-label="మైక్">🎤</button>
      <div id="status">మైక్ నొక్కండి, ఆపై తెలుగులో మాట్లాడండి.</div>
    </div>
  </div>
  <label for="interim">Buffer (ఇంకా ఖాయం కాని మాటలు)</label>
  <div id="interim" aria-live="polite"></div>
  <label for="final">Final text</label>
  <textarea id="final" spellcheck="false" placeholder="ఇక్కడ తెలుగు వస్తుంది…"></textarea>
  <div class="tools">
    <button type="button" id="copy">Copy</button>
    <button type="button" id="stop">Close</button>
  </div>
  <div class="path" id="path"></div>
  <details>
    <summary>విరామ చిహ్నాలు — మాట్లాడి చేర్చండి</summary>
    <ul class="cmds" id="cmds"></ul>
  </details>
</main>
<script>
const OUT_PATH = __OUT_JSON__;
const COMMANDS = [
  ["కొత్త పేరా", "\n\n"],
  ["new paragraph", "\n\n"],
  ["కొత్త వాక్యం", "\n"],
  ["new line", "\n"],
  ["ఆశ్చర్యార్థకం గుర్తును", "!"],
  ["బలంగా విసిరివేయు", "-"],
  ["పూర్తి స్టాప్", "."],
  ["పూర్ణ విరామం", "."],
  ["పూర్ణవిరామం", "."],
  ["ఫుల్ స్టాప్", "."],
  ["full stop", "."],
  ["ప్రశ్న గుర్తు", "?"],
  ["question mark", "?"],
  ["ప్రశ్నార్థకం", "?"],
  ["ఆశ్చర్యార్థకం", "!"],
  ["అల్పవిరామం", ","],
  ["సెమికోలన్", ";"],
  ["semicolon", ";"],
  ["అర్థ బిందువు", ";"],
  ["న్యూన బిందువు", ":"],
  ["మూడు చుక్కలు", "..."],
  ["హైఫన్", "-"],
  ["హైఫన్", "-"],
  ["hyphen", "-"],
  ["కోలన్", ":"],
  ["colon", ":"],
  ["గుదము", ":"],
  ["కామా", ","],
  ["comma", ","],
  ["శాతం", "%"],
  ["సమానం", "="],
  ["కూటకం", "+"],
  ["కూటక", "+"],
  ["తీసివేత", "-"],
];
const NUM = {
  "౧౦": "౧౦", "10": "౧౦", "పది": "౧౦",
  "౧": "౧", "1": "౧", "ఒకటి": "౧",
  "౨": "౨", "2": "౨", "రెండు": "౨",
  "౩": "౩", "3": "౩", "మూడు": "౩",
  "౪": "౪", "4": "౪", "నాలుగు": "౪", "నాల్గు": "౪",
  "౫": "౫", "5": "౫", "ఐదు": "౫",
  "౬": "౬", "6": "౬", "ఆరు": "౬",
  "౭": "౭", "7": "౭", "ఏడు": "౭",
  "౮": "౮", "8": "౮", "ఎనిమిది": "౮",
  "౯": "౯", "9": "౯", "తొమ్మిది": "౯",
};

const micBtn = document.getElementById("mic");
const statusEl = document.getElementById("status");
const interimEl = document.getElementById("interim");
const finalEl = document.getElementById("final");
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

document.getElementById("path").textContent = "సేవ్ అవుతోంది: " + OUT_PATH;

const cmdList = document.getElementById("cmds");
function showRepl(repl) {
  if (repl === "\n") return "కొత్త వాక్యం";
  if (repl === "\n\n") return "కొత్త పేరా";
  return repl;
}
for (const [phrase, repl] of COMMANDS) {
  const li = document.createElement("li");
  li.innerHTML = "<code>" + phrase + "</code> → " + showRepl(repl);
  cmdList.appendChild(li);
}
for (const key of ["౧", "౨", "౩", "౪", "౫", "౬", "౭", "౮", "౯", "౧౦"]) {
  const li = document.createElement("li");
  li.innerHTML = "<code>క్రమ సంఖ్య " + key + "</code> → " + key + ".";
  cmdList.appendChild(li);
}

function post(obj) {
  return fetch("/event", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(obj),
  }).catch(() => {});
}

let saveTimer = 0;
function publish() {
  post({kind: "text", text: finalEl.value});
}
finalEl.addEventListener("input", () => {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(publish, 250);
});

function applyCommands(raw) {
  let text = " " + raw.replace(/\s+/g, " ").trim() + " ";
  const phrases = COMMANDS.slice().sort((a, b) => b[0].length - a[0].length);
  for (const [phrase, repl] of phrases) {
    const esc = phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    text = text.replace(new RegExp(" " + esc + " ", "gi"), " " + repl + " ");
  }
  const numAlt = Object.keys(NUM).sort((a, b) => b.length - a.length).join("|");
  text = text.replace(new RegExp(" క్రమ సంఖ్య (" + numAlt + ") ", "g"), (_, n) => {
    return "\n" + (NUM[n] || n) + ". ";
  });
  return text
    .replace(/[ \t]+([,.;:?!%])/g, "$1")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n[ \t]+/g, "\n")
    .replace(/^[ \t]+|[ \t]+$/g, "");
}

function appendFinal(piece) {
  if (!piece) return;
  let next = finalEl.value;
  const stick = /^[,.;:?!%]/.test(piece);
  if (next && !/\s$/.test(next) && !piece.startsWith("\n") && !stick) next += " ";
  finalEl.value = next + piece;
  finalEl.scrollTop = finalEl.scrollHeight;
  publish();
}

let listening = false;
let rec = null;

function setStatus(text) { statusEl.textContent = text; }

function arm() {
  if (!SpeechRecognition) {
    setStatus("ఈ విండో Chrome కాదు. Google Chrome లో తెరవండి.");
    post({kind: "status", text: "Open this page in Google Chrome."});
    return;
  }
  rec = new SpeechRecognition();
  rec.lang = "te-IN";
  rec.continuous = true;
  rec.interimResults = true;
  rec.maxAlternatives = 1;

  rec.onstart = () => {
    listening = true;
    micBtn.classList.add("on");
    setStatus("వింటున్నాను… తెలుగులో మాట్లాడండి.");
  };

  rec.onresult = (event) => {
    let interim = "";
    const finals = [];
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const said = event.results[i][0].transcript;
      if (event.results[i].isFinal) finals.push(said);
      else interim += said;
    }
    interimEl.textContent = interim || "…";
    if (finals.length) {
      interimEl.textContent = "";
      appendFinal(applyCommands(finals.join(" ")));
    }
  };

  rec.onerror = (ev) => {
    if (ev.error === "not-allowed" || ev.error === "service-not-allowed") {
      listening = false;
      micBtn.classList.remove("on");
      setStatus("మైక్ అనుమతి ఇవ్వండి, తర్వాత మళ్ళీ మైక్ నొక్కండి.");
      post({kind: "status", text: "Microphone permission blocked. Allow the mic in Chrome and click the button again."});
      return;
    }
    if (ev.error === "network") {
      setStatus("ఇంటర్నెట్ కావాలి. Chrome వాయిస్‌ను గూగుల్‌కి పంపుతుంది.");
      post({kind: "status", text: "Network error. Check the internet connection."});
    }
  };

  rec.onend = () => {
    if (!listening) {
      micBtn.classList.remove("on");
      return;
    }
    setTimeout(() => {
      if (!listening) return;
      try { rec.start(); } catch (err) { /* already running */ }
    }, 250);
  };
}

function start() {
  if (!rec) arm();
  if (!rec) return;
  listening = true;
  try { rec.start(); }
  catch (err) { /* InvalidStateError if already started */ }
}

function stop() {
  listening = false;
  micBtn.classList.remove("on");
  setStatus("ఆగింది. మళ్ళీ మైక్ నొక్కండి.");
  if (rec) {
    try { rec.stop(); } catch (err) { /* already stopped */ }
  }
}

micBtn.addEventListener("click", () => listening ? stop() : start());
document.getElementById("stop").addEventListener("click", async () => {
  stop();
  await post({kind: "text", text: finalEl.value});
  await post({kind: "stop"});
});
document.getElementById("copy").addEventListener("click", async () => {
  await navigator.clipboard.writeText(finalEl.value);
  setStatus("కాపీ అయింది.");
});

arm();
fetch("/text").then((r) => r.text()).then((text) => {
  if (text && !finalEl.value) finalEl.value = text;
});
</script>
</body>
</html>
"""


STATE: dict = {
    "out_path": Path("telugu_transcript.txt"),
    "shown": "",
    "httpd": None,
    "chrome": None,
    "profile": None,
    "lock": threading.Lock(),
}


def find_chrome() -> str | None:
    found = shutil.which("chrome") or shutil.which("chrome.exe")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    roots = [
        os.environ.get("PROGRAMFILES", ""),
        os.environ.get("PROGRAMFILES(X86)", ""),
        local,
    ]
    for root in roots:
        if not root:
            continue
        candidate = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def prepare_output(path: Path, fresh: bool) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fresh or not path.exists():
        path.write_text("", encoding="utf-8", newline="\n")
        return ""
    return path.read_text(encoding="utf-8")


def save_text(text: str) -> None:
    path: Path = STATE["out_path"]
    with STATE["lock"]:
        path.write_text(text, encoding="utf-8", newline="\n")
        prev = STATE["shown"]
        if text.startswith(prev):
            delta = text[len(prev):]
            if delta:
                sys.stdout.write(delta)
                sys.stdout.flush()
        STATE["shown"] = text


def request_stop() -> None:
    httpd = STATE.get("httpd")
    if httpd is not None:
        threading.Thread(target=httpd.shutdown, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        route = self.path.split("?", 1)[0]
        if route == "/":
            page = PAGE.replace("__OUT_JSON__", json.dumps(str(STATE["out_path"]), ensure_ascii=False))
            self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            return
        if route == "/text":
            path: Path = STATE["out_path"]
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            self._send(200, text.encode("utf-8"), "text/plain; charset=utf-8")
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        route = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b""
        if route != "/event":
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError:
            data = {}
        kind = data.get("kind")
        if kind == "text":
            save_text(data.get("text") or "")
        elif kind == "status":
            msg = (data.get("text") or "").strip()
            if msg:
                print(f"\n[{msg}]", file=sys.stderr, flush=True)
        elif kind == "stop":
            self._send(204, b"", "text/plain; charset=utf-8")
            request_stop()
            return
        self._send(204, b"", "text/plain; charset=utf-8")


def open_chrome(url: str, chrome: str) -> None:
    profile = tempfile.mkdtemp(prefix="te-voice-")
    STATE["profile"] = profile
    cmd = [
        chrome,
        f"--app={url}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--use-fake-ui-for-media-stream",
    ]
    STATE["chrome"] = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def close_chrome() -> None:
    proc = STATE.get("chrome")
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    profile = STATE.get("profile")
    if profile:
        shutil.rmtree(profile, ignore_errors=True)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Listen in Telugu and type it, using Chrome's speech recognizer (te-IN)."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("telugu_transcript.txt"),
        help="Transcript file (default: telugu_transcript.txt)",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Overwrite the output file instead of continuing it",
    )
    parser.add_argument("--port", type=int, default=0, help="Local port, 0 picks a free one")
    args = parser.parse_args()

    chrome = find_chrome()
    if not chrome:
        print(
            "Google Chrome was not found.\n"
            "This is the same recognizer speechtyping.com uses, and it only runs in Chrome.\n"
            "Install Chrome from https://www.google.com/chrome/ and run this again.",
            file=sys.stderr,
        )
        return 1

    out = args.out.expanduser().resolve()
    STATE["out_path"] = out
    STATE["shown"] = prepare_output(out, args.fresh)

    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    STATE["httpd"] = httpd
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}/"

    print("Telugu voice typing")
    print("Engine: Google Chrome speech recognition, language te-IN")
    print("(the same recognizer speechtyping.com uses)")
    print(f"Saving to: {out}")
    print()
    print("A Chrome window will open. Click the mic, allow it if asked, then speak Telugu.")
    print("Say కామా, పూర్తి స్టాప్, కొత్త వాక్యం, or కొత్త పేరా for punctuation.")
    print("Press Ctrl+C here to stop.")
    print()

    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()
    open_chrome(url, chrome)
    try:
        while server_thread.is_alive():
            server_thread.join(timeout=0.3)
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        httpd.shutdown()
        server_thread.join(timeout=2)
    finally:
        httpd.server_close()
        close_chrome()
    print(f"\nSaved: {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
