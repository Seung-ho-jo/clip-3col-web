(() => {
  const $ = (id) => document.getElementById(id);
  const EXAMPLE = { result: "example/sample_3col.jpg", orig: "example/sample.jpg" };
  // 한 페이지에서 여러 기사를 다룬다. 기사마다 원본·편집 결과·띄어쓰기 선택을 따로 기억한다.
  const state = { images: { ...EXAMPLE }, tab: "result", busy: false, ready: false, articles: [], cur: null, seq: 0, urls: [] };
  const worker = new Worker("worker.js?v=" + Date.now(), { type: "module" });  // 예전 worker.js 가 캐시에 남지 않게
  const current = () => state.articles.find((a) => a.id === state.cur) || null;

  function setStatus(text, mode) {
    $("status").className = "status " + (mode || "");
    $("status-text").textContent = text;
  }
  function setBusy(b) {
    state.busy = b;
    const a = current();
    $("ed-apply").disabled = b;
    $("rebuild").disabled = b || !a || !a.out || !a.out.joins.length;
    for (const x of document.querySelectorAll(".alist .x")) x.disabled = b && x.dataset.id === state.running;
  }
  function blobUrl(bytes, type) {
    const u = URL.createObjectURL(new Blob([bytes], { type }));
    state.urls.push(u);
    return u;
  }
  function showTab(name) {
    state.tab = name;
    for (const [id, key] of [["t-result", "result"], ["t-annot", "annotated"], ["t-detect", "detect"], ["t-orig", "orig"]]) {
      $(id).setAttribute("aria-selected", String(key === name));
      $(id).disabled = !state.images[key];
    }
    const a = current();
    $("t-edit").setAttribute("aria-selected", String(name === "edit"));
    $("t-edit").disabled = !(a && a.out && a.mode === "edit");
    $("editor").hidden = name !== "edit";
    $("view").hidden = name === "edit";
    if (name !== "edit") $("view").src = state.images[name] || state.images.result || state.images.orig;
  }
  $("t-result").onclick = () => showTab("result");
  $("t-annot").onclick = () => showTab("annotated");
  $("t-detect").onclick = () => showTab("detect");
  $("t-orig").onclick = () => showTab("orig");
  $("t-edit").onclick = () => showTab("edit");
  showTab("result");

  function renderJoins(a) {
    const box = $("joins");
    box.replaceChildren();
    const joins = a && a.out ? a.out.joins : [];
    $("join-panel").hidden = !joins.length;
    for (const j of joins) {
      if (!(j.line in a.joins)) a.joins[j.line] = j.space;
      const row = document.createElement("div");
      row.className = "join";
      const l = document.createElement("img"); l.className = "l"; l.alt = j.line + " 줄 끝"; l.src = blobUrl(j.left, "image/png");
      const r = document.createElement("img"); r.alt = j.next + " 줄 시작"; r.src = blobUrl(j.right, "image/png");
      const seg = document.createElement("div"); seg.className = "seg";
      for (const [label, val] of [["붙임", false], ["띄움", true]]) {
        const b = document.createElement("button"); b.type = "button"; b.textContent = label;
        b.setAttribute("aria-pressed", String(a.joins[j.line] === val));
        b.onclick = () => {
          a.joins[j.line] = val; persist(a);
          for (const x of seg.children) x.setAttribute("aria-pressed", String(x === b));
          $("rebuild").disabled = state.busy;
        };
        seg.append(b);
      }
      const id = document.createElement("span"); id.className = "id"; id.textContent = j.line + " → " + j.next;
      row.append(l, seg, r, id);
      box.append(row);
    }
  }

  // ── 기사 목록 ─────────────────────────────────────────────
  const SECTION = "식품/유통업계 관련 뉴스";
  const colsText = (a) => (a.cols > 0 ? ` · ${a.cols}단` : "");
  function labelOf(a) {
    if (a.status === "wait") return ["대기", "ex"];
    if (a.status === "run") return ["처리 중", "run"];
    if (a.mode === "asis") return a.unsure || a.error ? ["원본 그대로 · 확인 필요", "bad"] : ["원본 그대로" + colsText(a), "ok"];
    return a.out && a.out.ok ? ["3단 편집", "ok"] : ["3단 편집 · 확인 필요", "bad"];
  }
  // 검증은 숫자 대신, 문제가 있을 때만 무엇을 봐야 하는지 알린다
  function warningOf(a) {
    if (!a || a.status === "wait" || a.status === "run") return "";
    if (a.error) return `3단으로 짜지 못해 원본 그대로 넣습니다. (${a.error})`;
    if (a.mode === "asis") return a.unsure ? "본문 단을 잘 찾지 못해 원본 그대로 두었습니다. 4단 이상 지면이면 '3단으로 편집'을 눌러 보세요." : "";
    if (a.out.ok) return "";
    const v = a.out.summary, n = [v.missing && `빠진 글자 ${v.missing}곳`, v.duplicated && `겹친 글자 ${v.duplicated}곳`].filter(Boolean).join(", ");
    return `원본과 비교해 주세요: ${n || "그림에 가려진 글자가 있을 수 있습니다"}. 틀린 곳은 '영역 고치기'에서 고칠 수 있습니다.`;
  }
  let dragId = null;
  function renderList() {
    if (dragId) return;  // 끄는 중에는 줄을 다시 그리지 않는다 (놓으면 그린다)
    const ul = $("alist"), info = $("info");
    // 고치던 칸의 커서·한글 조합이 끊기지 않게, 정보 칸은 떼지 않고 그 둘레만 다시 그린다
    if (!current()) { $("info-home").append(info); ul.replaceChildren(); }
    else { if (info.parentNode !== ul) ul.append(info); for (const x of [...ul.children]) if (x !== info) x.remove(); }
    let after = false;
    const put = (li) => (after || info.parentNode !== ul ? ul.append(li) : ul.insertBefore(li, info));
    const n = state.articles.length;
    $("count").textContent = n + "개";
    $("list-empty").hidden = n > 0;
    $("list-note").hidden = $("clear-all").hidden = !n;
    updateWord();
    if (n) { const g = document.createElement("li"); g.className = "grp"; g.textContent = "▶ " + SECTION; put(g); }
    state.articles.forEach((a, i) => {
      const li = document.createElement("li");
      li.setAttribute("aria-current", String(a.id === state.cur));
      li.tabIndex = 0; li.draggable = true; li.dataset.id = a.id;
      const no = document.createElement("span"); no.className = "no"; no.textContent = i + 1;
      const th = document.createElement("img"); th.alt = ""; th.src = (a.mode === "edit" && a.thumb) || a.origUrl; th.draggable = false;
      const tx = document.createElement("div"); tx.style.minWidth = "0";
      const nm = document.createElement("span"); nm.className = "nm"; nm.style.display = "block"; nm.textContent = a.title || a.name; nm.title = a.file.name;
      const [label, cls] = labelOf(a);
      const st = document.createElement("span"); st.className = "st " + cls; st.textContent = label;
      const src = document.createElement("span"); src.className = "src"; src.textContent = sourceOf(a);
      nm.dataset.nm = src.dataset.src = a.id;
      const sub = document.createElement("span"); sub.className = "meta"; sub.append(src, st); tx.append(nm, sub);
      const ops = document.createElement("div"); ops.className = "ops";
      const btn = (text, title, off, fn, cls2) => {
        const b = document.createElement("button"); b.type = "button"; b.textContent = text; b.disabled = off; if (cls2) b.className = cls2;
        b.title = title; b.setAttribute("aria-label", a.name + " " + title); b.dataset.id = a.id;
        b.onclick = (e) => { e.stopPropagation(); fn(); };
        ops.append(b);
      };
      btn("▲", "위로", i === 0, () => move(a.id, i - 1));
      btn("▼", "아래로", i === n - 1, () => move(a.id, i + 1));
      btn("×", "목록에서 빼기", state.running === a.id, () => removeArticle(a.id), "x");
      li.onclick = () => select(a.id);
      li.onkeydown = (e) => { if (e.target === li && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); select(a.id); } };
      const below = (e) => { const b = li.getBoundingClientRect(); return e.clientY > b.top + b.height / 2; };
      const unmark = () => li.classList.remove("over-top", "over-bot");
      li.ondragstart = (e) => { dragId = a.id; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", a.name); li.classList.add("drag"); };
      li.ondragend = () => { dragId = null; renderList(); };
      li.ondragover = (e) => { if (!dragId) return; e.preventDefault(); unmark(); li.classList.add(below(e) ? "over-bot" : "over-top"); };
      li.ondragleave = unmark;
      li.ondrop = (e) => {
        if (!dragId) return;
        e.preventDefault();
        const id = dragId, from = state.articles.findIndex((x) => x.id === id);
        let to = i + (below(e) ? 1 : 0); if (from < to) to--;
        dragId = null; move(id, to);
      };
      li.append(no, th, tx, ops);
      put(li);
      if (a.id === state.cur) after = true;
    });
  }
  function move(id, to) {
    const from = state.articles.findIndex((a) => a.id === id);
    if (from < 0 || to < 0 || to >= state.articles.length) return;
    state.articles.splice(to, 0, ...state.articles.splice(from, 1));
    persistMeta(); renderList();
  }
  const sourceOf = (a) => [a.press, a.place, a.date].filter(Boolean).join(", ") || (reading(a) ? "제목·매체 읽는 중" : "매체·날짜 없음");

  // ── 제목·매체·날짜 읽기 (tesseract, 이 브라우저 안에서) ─────────────
  const reading = (a) => a.status !== "done" || !!a.read;
  let ocr = null, ocrRun = false;
  async function recognize(png, psm) {
    if (!ocr) {
      const base = new URL("ocr/", location.href).href;
      ocr = Tesseract.createWorker("kor", 1, { workerPath: base + "worker.min.js", corePath: base + "tesseract-core-simd-lstm.wasm.js", langPath: base, workerBlobURL: false });
      ocr.catch(() => { ocr = null; });
    }
    const w = await ocr;
    await w.setParameters({ tessedit_pageseg_mode: psm });
    return (await w.recognize(new Blob([png], { type: "image/png" }), {}, { text: true, blocks: true })).data;
  }
  async function readNext() {
    if (ocrRun) return;
    const a = state.articles.find((x) => x.status === "done" && x.read);
    if (!a) return;
    ocrRun = true;
    try {
      const got = await ReadInfo.read(a.read, recognize, a.known);
      if (!got.place && a.cols <= 1 && !a.unsure) got.place = "온라인뉴스";
      for (const k of ["title", "press", "place", "date"]) if (got[k] && !a.touched[k] && !a.known[k]) a[k] = got[k];  // 사람이 고친 칸은 그대로 둔다
      a.readNote = got.title && got.press && got.date ? "" : "읽지 못한 칸은 직접 적어 주세요.";
    } catch (e) { a.readNote = "글자를 읽지 못했습니다. 직접 적어 주세요."; console.warn(e); }
    a.read = null; ocrRun = false;
    persist(a); renderList(); if (state.cur === a.id) { fillInfo(); $("cur-name").textContent = a.title || a.name; }
    readNext();
  }

  // ── 브라우저 안 저장 (IndexedDB): 새로고침해도 목록·편집 결과·순서가 남는다 ──
  const dbReady = new Promise((ok) => {
    try {
      const q = indexedDB.open("clip3col", 1);
      q.onupgradeneeded = () => { q.result.createObjectStore("articles", { keyPath: "id" }); q.result.createObjectStore("meta"); };
      q.onsuccess = () => ok(q.result);
      q.onerror = () => ok(null);
    } catch { ok(null); }
  });
  async function dbRun(store, mode, fn) {
    const db = await dbReady;
    if (!db) throw new Error("no storage");
    return new Promise((ok, no) => {
      const t = db.transaction(store, mode), q = fn(t.objectStore(store));
      t.oncomplete = () => ok(q && q.result); t.onerror = t.onabort = () => no(t.error);
    });
  }
  const storeFail = () => { $("list-note").textContent = "브라우저에 저장하지 못했습니다. 새로고침하면 목록이 사라지니 먼저 파일로 저장해 두세요."; };
  function persist(a) {
    if (!state.articles.includes(a)) return;
    const { id, file, name, status, error, joins, out, autoLayout, detect, ...rest } = a;
    const { mode, cols, char_h, unsure, title, press, place, date, read, readNote, touched, known } = rest;
    dbRun("articles", "readwrite", (s) => s.put({ id, file, name, status: status === "run" ? "wait" : status, error, joins, out, autoLayout, detect,
      mode, cols, char_h, unsure, title, press, place, date, read, readNote, touched, known })).catch(storeFail);
  }
  function persistMeta() {
    dbRun("meta", "readwrite", (s) => s.put({ order: state.articles.map((a) => a.id), cur: state.cur }, "list")).catch(storeFail);
  }
  const jpgUrl = (bytes) => URL.createObjectURL(new Blob([bytes], { type: "image/jpeg" }));
  async function restoreList() {
    try {
      const rows = await dbRun("articles", "readonly", (s) => s.getAll());
      const meta = (await dbRun("meta", "readonly", (s) => s.get("list"))) || { order: [] };
      if (!rows.length) return;
      const pos = (id) => { const i = meta.order.indexOf(id); return i < 0 ? 1e9 : i; };
      rows.sort((x, y) => pos(x.id) - pos(y.id));
      for (const a of rows) { a.origUrl = URL.createObjectURL(a.file); a.thumb = a.out ? jpgUrl(a.out.result) : null; a.loaded = false; fresh(a); if (!["wait", "done"].includes(a.status)) a.status = a.out ? "done" : "wait"; }
      state.articles = [...rows, ...state.articles];
      if (!state.cur) state.cur = rows.some((a) => a.id === meta.cur) ? meta.cur : rows[0].id;
      renderList(); select(state.cur); pump(); readNext();
    } catch { storeFail(); }
  }
  // 새로고침으로 되살린 기사는 다시 짜기 직전에 원본과 영역 정보를 편집 프로그램에 넘긴다
  async function ensureLoaded(a) {
    if (a.loaded) return;
    const buf = new Uint8Array(await a.file.arrayBuffer());
    worker.postMessage({ type: "restore", key: a.id, bytes: buf, name: a.file.name, json: a.out.layout_json }, [buf.buffer]);
    a.loaded = true;
  }

  // 기사마다 있어야 하는 값 (예전 버전에서 저장한 목록에도 채운다)
  function fresh(a) {
    const base = { mode: a.out ? "edit" : "auto", title: a.name, press: "", place: "", date: "", read: null, readNote: "", touched: {}, known: {} };
    for (const k in base) if (a[k] === undefined) a[k] = base[k];
    return a;
  }
  function addFiles(files) {
    const imgs = [...files].filter((f) => f.type.startsWith("image/"));
    if (!imgs.length) { setStatus("이미지 파일(jpg, png)만 올릴 수 있습니다.", "fail"); return; }
    for (const f of imgs) {
      const a = { id: "a" + Date.now().toString(36) + "-" + (++state.seq), file: f, name: f.name.replace(/\.[^.]+$/, ""), status: "wait", joins: {},
                  origUrl: URL.createObjectURL(f), out: null };
      fresh(a);
      // 파일 이름에 적힌 매체·제목이 먼저, 없는 칸만 이미지에서 읽는다
      a.known = ReadInfo.fromName(f.name);
      for (const k of ["title", "press", "place", "date"]) if (a.known[k]) a[k] = a.known[k];
      state.articles.push(a);
      if (!state.cur) state.cur = a.id;
      persist(a);
    }
    persistMeta();
    renderList();
    select(state.cur);
    pump();
  }
  function removeArticle(id) {
    if (state.running === id) return;
    const i = state.articles.findIndex((a) => a.id === id);
    if (i < 0) return;
    const [a] = state.articles.splice(i, 1);
    URL.revokeObjectURL(a.origUrl); if (a.thumb) URL.revokeObjectURL(a.thumb);
    if (a.loaded) worker.postMessage({ type: "forget", key: id });
    dbRun("articles", "readwrite", (s) => s.delete(id)).catch(storeFail);
    if (state.cur === id) state.cur = (state.articles[i] || state.articles[i - 1] || {}).id || null;
    persistMeta(); renderList(); select(state.cur);
  }
  $("clear-all").onclick = () => {
    if (!confirm("목록의 기사와 편집 결과를 이 브라우저에서 모두 지울까요?")) return;
    for (const a of [...state.articles]) removeArticle(a.id);  // 편집 중인 기사는 남는다
  };
  async function pump() {
    if (state.busy || !state.ready) return;
    const a = state.articles.find((x) => x.status === "wait");
    if (!a) {
      // 여러 개를 차례로 짠 뒤에만 '모두 짰습니다'를 띄운다 (한 기사 다시 짜기 결과 메시지는 그대로 둔다)
      if (state.queueRan) {
        state.queueRan = false;
        const done = state.articles.filter((x) => x.status === "done").length;
        if (state.articles.length > 1) setStatus(`모두 끝났습니다 (${done}/${state.articles.length}개).`, "done");
      }
      return;
    }
    state.queueRan = true;
    a.status = "run"; state.running = a.id; setBusy(true); renderList();
    const left = state.articles.filter((x) => x.status === "wait").length;
    setStatus(`${a.name} 처리 중${left ? ` (남은 ${left}개)` : ""} · 보통 10~40초`, "busy");
    const buf = new Uint8Array(await a.file.arrayBuffer());
    worker.postMessage({ type: "process", key: a.id, bytes: buf, name: a.file.name, mode: a.mode === "auto" ? "auto" : "edit" }, [buf.buffer]);
  }

  // 고른 기사를 오른쪽에 보인다 (기사가 없으면 예시).
  function select(id) {
    if (state.cur !== id) { state.cur = id; persistMeta(); renderList(); }
    for (const u of state.urls) URL.revokeObjectURL(u);
    state.urls = [];
    const a = current();
    for (const li of $("alist").children) if (li.dataset.id) li.setAttribute("aria-current", String(li.dataset.id === id));
    fillInfo();
    const warn = warningOf(a); $("warn").hidden = !warn; $("warn").textContent = warn;
    $("save-png").disabled = !(a && a.status === "done");
    $("mode").hidden = !(a && a.status === "done");
    if (a) for (const m of ["edit", "asis"]) $("m-" + m).setAttribute("aria-pressed", String(a.mode === m));
    if (!a) {
      state.images = { ...EXAMPLE };
      $("cur-name").textContent = "예시 지면";
      renderJoins(null);
      showTab("result");
      return;
    }
    $("cur-name").textContent = a.title || a.name;
    $("cur-name").title = a.file.name;
    state.images = { orig: a.origUrl };
    if (a.out && a.mode === "edit") {
      const o = a.out;
      state.images.result = blobUrl(o.result, "image/jpeg");
      state.images.annotated = blobUrl(o.annotated, "image/jpeg");
      if (a.detect) state.images.detect = blobUrl(a.detect, "image/jpeg");
      loadEditor(a);
    }
    renderJoins(a.mode === "edit" ? a : null);
    setBusy(state.busy);
    let tab = state.tab;
    const edited = a.out && a.mode === "edit";
    if (!edited && tab !== "orig") tab = "orig";
    else if (edited && tab === "orig" && state.lastSelected !== id) tab = "result";
    state.lastSelected = id;
    showTab(tab);
  }

  worker.onmessage = (ev) => {
    const m = ev.data;
    const a = m.key ? state.articles.find((x) => x.id === m.key) : null;
    if (m.type === "progress") return setProgress(m.value);
    if (m.kind === "word") return wordDone(m);
    if (m.type === "status") {
      // 첫 준비 단계(Python 내려받기 등)와 기사 편집 중 메시지만 보인다
      const r = state.articles.find((x) => x.id === state.running);
      if (!state.ready || r) setStatus((r ? r.name + ": " : "") + m.text, "busy");
    }
    else if (m.type === "ready") {
      state.ready = true; $("prog").hidden = true; updateWord();
      setStatus("준비됐습니다. 기사 이미지를 올려 주세요.", "done");
      setBusy(false); pump();
    } else if (m.type === "result") {
      state.running = null; setBusy(false);
      if (a) {
        a.status = "done"; a.error = "";
        if (m.data.asis) {  // 3단 이하 → 원본 그대로
          Object.assign(a, { mode: "asis", cols: m.data.cols, char_h: m.data.char_h, unsure: m.data.unsure });
          a.read = m.data.read;
          persist(a); renderList(); if (state.cur === a.id) select(a.id);
          pump(); readNext(); return;
        }
        a.mode = "edit"; a.out = m.data; a.loaded = true; a.cols = m.data.cols; a.char_h = m.data.char_h;
        if (m.kind === "process" && !a.wasRead) a.read = m.data.read;
        delete m.data.read;
        if (m.kind === "process") { a.autoLayout = m.data.layout_json; a.detect = m.data.detect; a.joins = {}; }
        if (a.thumb) URL.revokeObjectURL(a.thumb);
        a.thumb = URL.createObjectURL(new Blob([m.data.result], { type: "image/jpeg" }));
        if (m.kind === "process" && state.cur === a.id && state.tab === "orig") state.tab = "result";
        persist(a); renderList();
        if (state.cur === a.id) select(a.id);
        setStatus(`${a.name}: ${m.data.ok ? "다 짰습니다." : "다 짰습니다. 원본과 비교해 주세요."}`, m.data.ok ? "done" : "fail");
      }
      pump(); readNext();
    } else if (m.type === "error") {
      state.running = null; setBusy(false);
      if (a) {
        if (!a.out) { Object.assign(a, { status: "done", mode: "asis", error: m.message.trim().split("\n").pop() }); if (a.cols === undefined) a.cols = 0; persist(a); }
        renderList(); if (state.cur === a.id) select(a.id);
      }
      setStatus((a ? a.name + ": " : "") + "처리하지 못했습니다 — " + m.message, "fail");
      pump();
    }
  };
  function setProgress(v) {
    const p = Math.round(v * 100);
    $("prog-bar").style.width = p + "%"; $("prog").setAttribute("aria-valuenow", p);
    if (!state.ready) $("status-text").textContent = $("status-text").textContent.replace(/ \d+%$/, "") + ` ${p}%`;
  }

  // ── 워드로 모으기 ─────────────────────────────────────────
  let wordBusy = false;
  function updateWord() {
    const done = state.articles.filter((a) => a.status === "done").length, left = state.articles.length - done;
    $("save-word").disabled = wordBusy || !state.ready || !done;
    $("save-word").textContent = done ? `워드 저장 (${done}개)` : "워드 저장";
    if (!wordBusy) $("word-note").textContent = done && left ? `아직 처리 중인 기사 ${left}개는 빠집니다.` : "";
  }
  $("save-word").onclick = async () => {
    const list = state.articles.filter((a) => a.status === "done");
    if (!list.length || wordBusy) return;
    wordBusy = true; updateWord();
    $("word-note").textContent = "워드 파일을 만드는 중" + (state.busy ? " (지금 처리 중인 기사가 끝나면 만듭니다)" : "");
    const articles = await Promise.all(list.map(async (a) => ({
      data: a.mode === "edit" ? a.out.result_png : new Uint8Array(await a.file.arrayBuffer()),
      char_h: a.mode === "edit" ? a.out.char_h : a.char_h || 20, asis: a.mode !== "edit", cols: a.mode === "edit" ? 3 : a.cols || 0,
      title: a.title || a.name, press: a.press, place: a.place, date: a.date,
    })));
    const t = new Date();  // 저장하는 당일. 다른 날짜가 필요하면 워드에서 고친다
    state.wordDate = [t.getFullYear(), String(t.getMonth() + 1).padStart(2, "0"), String(t.getDate()).padStart(2, "0")].join("-");
    worker.postMessage({ type: "word", articles, date: state.wordDate });
  };
  function wordDone(m) {
    wordBusy = false; updateWord();
    if (m.type === "error") { $("word-note").textContent = "워드 파일을 만들지 못했습니다: " + m.message; return; }
    const name = `뉴스클리핑_${state.wordDate.slice(2).replaceAll("-", "")}.docx`;
    save(name, new Blob([m.data], { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" }));
    const blank = state.articles.filter((a) => !a.press).length;
    $("word-note").textContent = name + " 파일을 내려받았습니다." + (blank ? ` 목차에 매체가 비어 있는 기사가 ${blank}개 있습니다.` : "");
  }

  // ── 목차 정보·편집 방식 ─────────────────────────────────────
  const FIELDS = ["title", "press", "place", "date"];
  function fillInfo() {
    const a = current(); if (!a) return;
    for (const f of FIELDS) if (document.activeElement !== $("f-" + f) || $("f-" + f).dataset.id !== a.id) { $("f-" + f).value = a[f]; $("f-" + f).dataset.id = a.id; }
    $("info-note").textContent = reading(a) ? "빈칸을 이미지에서 읽는 중입니다." : a.readNote || "목차에 들어갈 내용입니다. 틀린 글자는 고쳐 주세요.";
  }
  for (const f of FIELDS) $("f-" + f).addEventListener("input", () => {
    const a = current(); if (!a) return;
    a[f] = $("f-" + f).value.replace(/\s*\n\s*/g, " "); a.touched[f] = true;
    if (f === "title") { $("cur-name").textContent = a.title || a.name; document.querySelector(`[data-nm="${a.id}"]`).textContent = a.title || a.name; }
    document.querySelector(`[data-src="${a.id}"]`).textContent = sourceOf(a);
    persist(a);
  });
  $("m-asis").onclick = () => {
    const a = current(); if (!a || a.mode === "asis") return;
    a.mode = "asis"; if (a.cols === undefined) { a.cols = 0; a.char_h = a.out ? a.out.char_h : 20; }
    persist(a); renderList(); select(a.id);
  };
  $("m-edit").onclick = () => {
    const a = current(); if (!a || a.mode === "edit") return;
    a.mode = "edit"; a.error = "";
    if (!a.out) { a.status = "wait"; a.wasRead = !a.error && !a.read; }  // 아직 짠 적이 없으면 차례에 넣는다
    persist(a); renderList(); select(a.id); pump();
  };

  worker.onerror = (e) => { setStatus("프로그램을 불러오지 못했습니다: " + (e.message || "알 수 없는 오류"), "fail"); };
  worker.postMessage({ type: "init" });
  restoreList();

  const drop = $("drop"), input = $("file");
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => { if (input.files.length) addFiles(input.files); input.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); if (!dragId) addFiles(e.dataTransfer.files || []); });
  $("rebuild").onclick = async () => {
    const a = current();
    if (state.busy || !a || !a.out) return;
    setBusy(true);
    setStatus(`${a.name}: 바꾼 띄어쓰기로 다시 짜는 중`, "busy");
    await ensureLoaded(a);
    worker.postMessage({ type: "rebuild", key: a.id, joins: { ...a.joins } });
  };

  // ── 영역 고치기 ─────────────────────────────────────────────
  const ROLES = [
    ["title", "제목", "#d0312d"], ["header", "매체명·날짜", "#7b3fa0"],
    ["text", "본문", "#1d57b8"], ["wrap", "사진 옆 본문", "#e07b00"],
    ["subtitle", "부제·요약", "#0e8a8a"], ["series", "문패", "#0e8a8a"], ["byline", "기자명", "#0e8a8a"],
    ["graphic", "도표", "#1d7a46"], ["photo", "사진", "#5a8f1d"], ["portrait", "인물(뺌)", "#8a8f1d"],
    ["footer", "크기 표기(뺌)", "#888888"],
  ];
  const COLOR = Object.fromEntries(ROLES.map(([k, , c]) => [k, c]));
  const ed = { boxes: [], sel: -1, drag: null, newMode: false, img: null, scale: 1, base: null };

  function roleOf(f) {
    if (f.type === "text") return f.wrap ? "wrap" : "text";
    if (f.type === "image") return f.kind || "photo";
    return ["subtitle", "series", "byline"].includes(f.label) ? f.label : "subtitle";
  }
  function layoutToBoxes(L) {
    const out = [];
    if (L.header) out.push({ role: "header", r: [...L.header] });
    if (L.title) out.push({ role: "title", r: [...L.title] });
    if (L.footer) out.push({ role: "footer", r: [...L.footer] });
    L.flow.forEach((f, i) => out.push({ role: roleOf(f), r: [...f.rect], order: i, src: f }));
    return out;
  }
  function boxesToLayout() {
    const L = { ...ed.base, header: null, title: null, footer: null, flow: [] };
    const flowBoxes = [];
    for (const b of ed.boxes) {
      const r = b.r.map(Math.round);
      if (b.role === "header" || b.role === "title" || b.role === "footer") { if (!L[b.role]) L[b.role] = r; continue; }
      flowBoxes.push(b);
    }
    flowBoxes.sort((a, b) => a.order - b.order);
    for (const b of flowBoxes) {
      const r = b.r.map(Math.round);
      if (b.role === "text" || b.role === "wrap") L.flow.push({ type: "text", rect: r, wrap: b.role === "wrap" });
      else if (["graphic", "photo", "portrait"].includes(b.role)) L.flow.push({ type: "image", rect: r, kind: b.role });
      else L.flow.push({ type: "block", rect: r, label: b.role });
    }
    return L;
  }
  // 새 상자의 읽는 순서: 같은 단(가로 위치가 겹치는 본문)에서 위에서부터 들어갈 자리
  function orderFor(r) {
    const flow = ed.boxes.filter((b) => b.order !== undefined).sort((a, b) => a.order - b.order);
    const cx = (r[0] + r[2]) / 2;
    let at = null;
    for (const b of flow) {
      const sameCol = b.r[0] <= cx && cx <= b.r[2];
      if (sameCol && b.r[1] > r[1]) { at = b.order; break; }
    }
    if (at === null) {
      const left = flow.filter((b) => (b.r[0] + b.r[2]) / 2 <= cx);
      at = left.length ? left[left.length - 1].order + 0.5 : (flow.length ? flow[0].order - 0.5 : 0);
    } else at -= 0.5;
    return at;
  }
  function renumber() {
    ed.boxes.filter((b) => b.order !== undefined).sort((a, b) => a.order - b.order).forEach((b, i) => (b.order = i));
  }

  const cv = $("edit-canvas"), cx2 = cv.getContext("2d");
  function draw() {
    if (!ed.img) return;
    cx2.clearRect(0, 0, cv.width, cv.height);
    cx2.drawImage(ed.img, 0, 0);
    const lw = Math.max(2, Math.round(2 / ed.scale));
    ed.boxes.forEach((b, i) => {
      const [x0, y0, x1, y1] = b.r, c = COLOR[b.role] || "#333";
      cx2.lineWidth = i === ed.sel ? lw * 2 : lw;
      cx2.strokeStyle = c; cx2.fillStyle = c + (i === ed.sel ? "33" : "14");
      cx2.fillRect(x0, y0, x1 - x0, y1 - y0); cx2.strokeRect(x0, y0, x1 - x0, y1 - y0);
      const label = (b.order !== undefined ? b.order + 1 + " " : "") + ROLES.find((r) => r[0] === b.role)[1];
      cx2.font = `${Math.round(14 / ed.scale)}px sans-serif`;
      const tw = cx2.measureText(label).width + 8 / ed.scale;
      cx2.fillStyle = c; cx2.fillRect(x0, y0, tw, 18 / ed.scale);
      cx2.fillStyle = "#fff"; cx2.fillText(label, x0 + 4 / ed.scale, y0 + 14 / ed.scale);
      if (i === ed.sel) {
        const h = 7 / ed.scale;
        for (const [hx, hy] of [[x0, y0], [x1, y0], [x0, y1], [x1, y1]]) { cx2.fillStyle = c; cx2.fillRect(hx - h, hy - h, 2 * h, 2 * h); }
      }
    });
    if (ed.drag && ed.drag.mode === "new") {
      const [a, b] = [ed.drag.start, ed.drag.cur];
      cx2.setLineDash([8 / ed.scale, 6 / ed.scale]); cx2.strokeStyle = "#1d57b8"; cx2.lineWidth = lw;
      cx2.strokeRect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1]));
      cx2.setLineDash([]);
    }
    $("ed-del").disabled = ed.sel < 0;
    for (const btn of $("edit-types").children) btn.setAttribute("aria-pressed", String(ed.sel >= 0 && btn.dataset.role === ed.boxes[ed.sel].role));
  }
  function pt(ev) {
    const rc = cv.getBoundingClientRect();
    return [(ev.clientX - rc.left) * (cv.width / rc.width), (ev.clientY - rc.top) * (cv.height / rc.height)];
  }
  cv.addEventListener("pointerdown", (ev) => {
    const p = pt(ev), tol = 10 / ed.scale;
    cv.setPointerCapture(ev.pointerId);
    if (ed.newMode) { ed.drag = { mode: "new", start: p, cur: p }; return; }
    if (ed.sel >= 0) {
      const r = ed.boxes[ed.sel].r;
      const corners = [[0, 1], [2, 1], [0, 3], [2, 3]];
      for (const [ix, iy] of corners) {
        if (Math.abs(p[0] - r[ix]) < tol && Math.abs(p[1] - r[iy]) < tol) { ed.drag = { mode: "resize", ix, iy, p0: p, r0: [...r] }; return; }
      }
    }
    const hits = ed.boxes.map((b, i) => [i, b]).filter(([, b]) => b.r[0] <= p[0] && p[0] <= b.r[2] && b.r[1] <= p[1] && p[1] <= b.r[3]);
    hits.sort((a, b) => (a[1].r[2] - a[1].r[0]) * (a[1].r[3] - a[1].r[1]) - (b[1].r[2] - b[1].r[0]) * (b[1].r[3] - b[1].r[1]));
    ed.sel = hits.length ? hits[0][0] : -1;
    if (ed.sel >= 0) ed.drag = { mode: "move", p0: p, r0: [...ed.boxes[ed.sel].r] };
    draw();
  });
  cv.addEventListener("pointermove", (ev) => {
    if (!ed.drag) return;
    const p = pt(ev), d = ed.drag;
    if (d.mode === "new") d.cur = p;
    else {
      const b = ed.boxes[ed.sel], dx = p[0] - d.p0[0], dy = p[1] - d.p0[1];
      if (d.mode === "move") b.r = [d.r0[0] + dx, d.r0[1] + dy, d.r0[2] + dx, d.r0[3] + dy];
      else { b.r = [...d.r0]; b.r[d.ix] += dx; b.r[d.iy] += dy; }
      b.r = [Math.min(b.r[0], b.r[2]), Math.min(b.r[1], b.r[3]), Math.max(b.r[0], b.r[2]), Math.max(b.r[1], b.r[3])];
      b.r = [Math.max(0, b.r[0]), Math.max(0, b.r[1]), Math.min(cv.width, b.r[2]), Math.min(cv.height, b.r[3])];
    }
    draw();
  });
  cv.addEventListener("pointerup", () => {
    const d = ed.drag; ed.drag = null;
    if (d && d.mode === "new") {
      const r = [Math.min(d.start[0], d.cur[0]), Math.min(d.start[1], d.cur[1]), Math.max(d.start[0], d.cur[0]), Math.max(d.start[1], d.cur[1])];
      if (r[2] - r[0] > 6 && r[3] - r[1] > 6) {
        ed.boxes.push({ role: "text", r, order: orderFor(r) }); renumber();
        ed.sel = ed.boxes.length - 1;
      }
      ed.newMode = false; $("ed-new").setAttribute("aria-pressed", "false");
    }
    draw();
  });
  for (const [k, name, c] of ROLES) {
    const b = document.createElement("button"); b.type = "button"; b.dataset.role = k;
    const sw = document.createElement("span"); sw.className = "sw"; sw.style.background = c;
    b.append(sw, name);
    b.onclick = () => {
      if (ed.sel < 0) return;
      const box = ed.boxes[ed.sel], special = ["header", "title", "footer"];
      if (special.includes(k)) { ed.boxes.forEach((o, i) => { if (i !== ed.sel && o.role === k) o.role = "subtitle"; }); delete box.order; }
      else if (box.order === undefined) box.order = orderFor(box.r);
      box.role = k; renumber(); draw();
    };
    $("edit-types").append(b);
  }
  $("ed-new").onclick = () => { ed.newMode = !ed.newMode; $("ed-new").setAttribute("aria-pressed", String(ed.newMode)); };
  $("ed-del").onclick = () => { if (ed.sel >= 0) { ed.boxes.splice(ed.sel, 1); ed.sel = -1; renumber(); draw(); } };
  document.addEventListener("keydown", (e) => {
    if ($("editor").hidden || ed.sel < 0 || !["Delete", "Backspace"].includes(e.key)) return;
    if (e.target.closest && e.target.closest("input,textarea")) return;
    e.preventDefault(); $("ed-del").onclick();
  });
  $("ed-reset").onclick = () => { if (ed.auto) { ed.boxes = layoutToBoxes(ed.auto); ed.sel = -1; draw(); } };
  $("ed-apply").onclick = async () => {
    const a = current();
    if (state.busy || !ed.base || !a) return;
    setBusy(true);
    setStatus(`${a.name}: 고친 영역으로 다시 짜는 중`, "busy");
    const json = JSON.stringify(boxesToLayout());  // 기다리는 사이 다른 기사를 골라도 이 기사의 상자를 쓴다
    await ensureLoaded(a);
    worker.postMessage({ type: "relayout", key: a.id, json });
  };
  function loadEditor(a) {
    const L = JSON.parse(a.out.layout_json);
    ed.base = L;
    ed.auto = JSON.parse(a.autoLayout);
    ed.boxes = layoutToBoxes(L); ed.sel = -1;
    if (!state.images.orig) return;
    const im = new Image();
    im.onload = () => { ed.img = im; cv.width = im.naturalWidth; cv.height = im.naturalHeight; ed.scale = Math.min(1, 900 / im.naturalWidth); draw(); };
    im.src = state.images.orig;
  }


  // 저장: 일반 웹페이지에서는 브라우저 다운로드로 저장한다
  async function save(filename, data) {
    const blob = data instanceof Blob ? data : new Blob([data], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    
  }
  $("save-png").onclick = async () => {
    const a = current(); if (!a || a.status !== "done") return;
    let png = a.file, name = a.name + ".png";
    if (a.mode === "edit") { png = new Blob([a.out.result_png], { type: "image/png" }); name = a.name + "_3단.png"; }
    else if (a.file.type !== "image/png") {
      const im = await createImageBitmap(a.file), c = document.createElement("canvas");
      c.width = im.width; c.height = im.height; c.getContext("2d").drawImage(im, 0, 0);
      png = await new Promise((ok) => c.toBlob(ok, "image/png"));
    }
    save(name, png);
    $("word-note").textContent = name + " 파일을 내려받았습니다.";
  };
})();
