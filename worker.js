// Runs the clip_editor Python package inside the browser (Pyodide), off the page's main thread.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const PY_FILES = [
  "__init__.py", "imageops.py", "layout.py", "textflow.py", "title.py",
  "detect.py", "compose.py", "chartclean.py", "report.py", "readinfo.py", "logos.json", "stamp.json", "photobg.py", "docxout.py", "web.py",
];
const base = new URL("./", self.location.href).href;
let py = null;
let ready = null;

const status = (text, step) => self.postMessage({ type: "status", text, step });

function toPlain(proxy) {
  const out = proxy.toJs({ dict_converter: Object.fromEntries, create_pyproxies: false });
  proxy.destroy();
  return out;
}

function collectBuffers(obj, list = []) {
  if (obj instanceof Uint8Array) list.push(obj.buffer);
  else if (Array.isArray(obj)) obj.forEach((v) => collectBuffers(v, list));
  else if (obj && typeof obj === "object") Object.values(obj).forEach((v) => collectBuffers(v, list));
  return list;
}

// 처음 준비 진행률: pyodide/ 폴더 파일을 받은 만큼 센다 (압축 푼 크기 기준. 라이브러리를 바꾸면 합계도 고친다)
const TOTAL = 26940000;
let got = 0, lastPct = -1;
function progress(v) {
  const pct = Math.floor(v * 100);
  if (pct !== lastPct) { lastPct = pct; self.postMessage({ type: "progress", value: v }); }
}
const realFetch = self.fetch.bind(self);
self.fetch = async (input, opt) => {
  const url = typeof input === "string" ? input : input.url || String(input);
  if (new URL(url, base).origin !== self.location.origin) throw new Error("다른 주소로는 연결하지 않습니다");  // 이미지가 밖으로 나갈 길을 막는다
  const res = await realFetch(input, opt);
  if (!url.includes("/pyodide/") || !res.ok || !res.body) return res;
  const count = new TransformStream({ transform(chunk, c) { got += chunk.byteLength; progress(Math.min(0.92, 0.92 * got / TOTAL)); c.enqueue(chunk); } });
  return new Response(res.body.pipeThrough(count), { status: res.status, headers: res.headers });
};

async function init() {
  status("Python 실행기를 내려받는 중 (처음 한 번, 약 30MB)", 1);
  py = await loadPyodide({ indexURL: base + "pyodide/" });
  status("이미지 처리 도구를 불러오는 중", 2);
  await py.loadPackage(["numpy", "opencv-python", "pillow"]);
  status("편집 프로그램을 준비하는 중", 3);
  progress(0.95);
  py.FS.mkdirTree("/home/pyodide/clip_editor");
  for (const name of PY_FILES) {
    const res = await fetch(base + "py/clip_editor/" + name, { cache: "no-cache" });  // 고친 편집 코드를 바로 받도록
    if (!res.ok) throw new Error(name + " 파일을 불러오지 못했습니다 (" + res.status + ")");
    py.FS.writeFile("/home/pyodide/clip_editor/" + name, await res.text());
  }
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide'); import clip_editor.web");
  self.postMessage({ type: "ready" });
}

// 기사마다 key 를 붙여 보내고, 결과에도 같은 key 를 붙여 돌려준다 (한 페이지에 기사 여러 개).
self.onmessage = async (ev) => {
  const msg = ev.data;
  const key = msg.key || "0";
  try {
    if (msg.type === "init") {
      ready = ready || init();
      await ready;
      return;
    }
    await ready;
    const web = py.pyimport("clip_editor.web");
    let out;
    if (msg.type === "process") {
      status("지면을 분석하는 중", 4);
      out = toPlain(web.process(msg.bytes, msg.name, key, msg.mode || "edit"));
    } else if (msg.type === "relayout") {
      status("고친 영역으로 다시 짜는 중", 4);
      out = toPlain(web.rebuild_layout(msg.json, key));
    } else if (msg.type === "rebuild") {
      status("띄어쓰기를 반영해 다시 짜는 중", 4);
      const joins = py.toPy(msg.joins);
      out = toPlain(web.rebuild(joins, key));
      joins.destroy();
    } else if (msg.type === "word" || msg.type === "preview") {
      const arts = py.toPy(msg.articles);
      out = toPlain(web[msg.type](arts, msg.date));
      arts.destroy();
    } else if (msg.type === "restore") {
      web.restore(msg.bytes, msg.name, key, msg.json);
      web.destroy();
      return;
    } else if (msg.type === "forget") {
      web.forget(key);
      web.destroy();
      return;
    }
    web.destroy();
    self.postMessage({ type: "result", data: out, kind: msg.type, key: msg.key }, collectBuffers(out));
  } catch (err) {
    self.postMessage({ type: "error", message: String((err && err.message) || err), kind: msg.type, key: msg.key });
  }
};
