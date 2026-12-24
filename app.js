(() => {
  const $ = (id) => document.getElementById(id);
  const EXAMPLE = { result: "example/sample_3col.jpg", orig: "example/sample.jpg" };
  // 한 페이지에서 여러 기사를 다룬다. 기사마다 원본·편집 결과·띄어쓰기 선택을 따로 기억한다.
  const state = { images: { ...EXAMPLE }, tab: "result", ready: false, articles: [], cur: null, seq: 0, urls: [] };
  // 편집 프로그램(워커)을 여러 개 띄워 기사를 동시에 짠다. 하나마다 메모리를 수백 MB 쓰므로 컴퓨터 사양에 맞춰 3개까지만.
  const stamp = Date.now();  // 예전 worker.js 가 캐시에 남지 않게
  const cores = navigator.hardwareConcurrency || 2, memory = navigator.deviceMemory || (matchMedia("(pointer: coarse)").matches ? 2 : 8);
  let most = Math.max(1, Math.min(3, cores - 1, memory >= 8 ? 3 : memory >= 4 ? 2 : 1));
  const pool = [];
  function addWorker() {
    const p = { w: new Worker("worker.js?v=" + stamp, { type: "module" }), ready: false, jobs: 0, main: !pool.length };
    pool.push(p);
    p.w.onmessage = (ev) => onMessage(p, ev.data);
    p.w.onerror = (e) => {
      if (p.main) setStatus("프로그램을 불러오지 못했습니다: " + (e.message || "알 수 없는 오류"), "fail");
      else retire(p);
    };
    p.w.postMessage({ type: "init" });
    return p;
  }
  // 덧붙인 워커가 탈이 나면(메모리 부족 등) 거두고, 하던 기사는 남은 워커가 다시 한다
  function retire(p) {
    const i = pool.indexOf(p); if (i < 0) return;
    pool.splice(i, 1); p.w.terminate(); most = Math.max(1, pool.length);
    for (const a of state.articles) if (a.slot === p) { a.slot = null; if (a.status === "run") a.status = "wait"; if (a.job) { a.job = false; setStatus(`${a.name}: 메모리가 모자라 멈췄습니다. 다시 눌러 주세요.`, "fail"); } }
    if (wordSlot === p) wordDone({ type: "error", message: "메모리가 모자랍니다. 다시 눌러 주세요." });
    refreshBusy(); renderList(); pump();
  }
  const working = (a) => !!a && (a.status === "run" || !!a.job);
  const freest = () => pool.filter((p) => p.ready).sort((x, y) => x.jobs - y.jobs)[0];
  let wordSlot = null, idle = 0;
  // 한동안 쓰지 않으면 덧붙인 워커를 거둬 메모리를 돌려준다 (필요하면 다시 띄운다)
  function restLater() {
    clearTimeout(idle);
    idle = setTimeout(() => {
      for (const p of pool.filter((x) => !x.main && x.ready && !x.jobs)) {
        pool.splice(pool.indexOf(p), 1); p.w.terminate();
        for (const a of state.articles) if (a.slot === p) a.slot = null;
      }
    }, 180000);
  }
  const current = () => state.articles.find((a) => a.id === state.cur) || null;

  function setStatus(text, mode) {
    $("status").className = "status " + (mode || "");
    $("status-text").textContent = text;
  }
  // 고른 기사를 짜는 중일 때만 그 기사의 단추를 막는다 (다른 기사는 계속 고칠 수 있다)
  function refreshBusy() {
    const a = current(), b = !state.ready || working(a);
    $("ed-apply").disabled = b;
    $("rebuild").disabled = b || !a || !a.out || !a.out.joins.length;
    for (const x of document.querySelectorAll(".alist .x")) x.disabled = working(state.articles.find((y) => y.id === x.dataset.id));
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
          refreshBusy();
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
    if (a.mode === "asis") return a.unsure || a.error ? ["원본 그대로 · 확인 필요", "bad"] : ["원본 그대로" + (a.why ? " · " + a.why : colsText(a)), "ok"];
    return a.out && a.out.ok ? ["3단 편집", "ok"] : ["3단 편집 · 확인 필요", "bad"];
  }
  // 검증은 숫자 대신, 문제가 있을 때만 무엇을 봐야 하는지 알린다
  function warningOf(a) {
    if (!a || a.status === "wait" || a.status === "run") return "";
    if (a.error) return `3단으로 짜지 못해 원본 그대로 넣습니다. (${a.error})`;
    if (a.mode === "asis") return a.unsure ? "본문 단을 잘 찾지 못해 원본 그대로 두었습니다. 3단으로 짜려면 '3단으로 편집'을 눌러 보세요." : "";
    if (a.out.ok) return "";
    const v = a.out.summary, n = [v.missing && `빠진 글자 ${v.missing}곳`, v.duplicated && `겹친 글자 ${v.duplicated}곳`].filter(Boolean).join(", ");
    return `원본과 비교해 주세요: ${n || "그림에 가려진 글자가 있을 수 있습니다"}. 틀린 곳은 '영역 고치기'에서 고칠 수 있습니다.`;
  }
  // 한 기사가 이미지 여러 장이면 뒤 장의 part 에 첫 장의 id 를 적어 묶는다 (번호·목차는 첫 장 하나)
  const headOf = (a) => a.part || a.id;
  function regroup() {
    let head = null;
    for (const a of state.articles) { const was = a.part; if (!head || a.part !== head) { a.part = ""; head = a.id; } if (was !== a.part) persist(a); }
  }
  const heads = () => state.articles.filter((a) => !a.part);
  function join(id) {
    const i = state.articles.findIndex((a) => a.id === id); if (i < 1) return;
    const to = headOf(state.articles[i - 1]);
    for (const a of state.articles) if (headOf(a) === id) { a.part = to; persist(a); }
    persistMeta(); renderList(); fillInfo();
  }
  function unjoin(id) {  // 이 장부터 뒤 장까지 새 기사로
    const i = state.articles.findIndex((a) => a.id === id), old = state.articles[i].part;
    state.articles[i].part = ""; persist(state.articles[i]);
    for (const a of state.articles.slice(i + 1)) if (a.part === old) { a.part = id; persist(a); }
    persistMeta(); renderList(); fillInfo();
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
    const nh = heads().length; $("count").textContent = nh + "개" + (n > nh ? ` (이미지 ${n}장)` : "");
    let num = 0;
    $("list-empty").hidden = n > 0;
    $("clear-all").hidden = !n;
    updateWord();
    if (n) { const g = document.createElement("li"); g.className = "grp"; g.textContent = "▶ " + SECTION; put(g); }
    state.articles.forEach((a, i) => {
      const li = document.createElement("li");
      li.setAttribute("aria-current", String(a.id === state.cur));
      li.tabIndex = 0; li.draggable = true; li.dataset.id = a.id;
      const no = document.createElement("span"); no.className = "no"; no.textContent = a.part ? "↳" : ++num; if (a.part) li.classList.add("part");
      const th = document.createElement("img"); th.alt = ""; th.src = (a.mode === "edit" && a.thumb) || a.origUrl; th.draggable = false;
      const tx = document.createElement("div"); tx.style.minWidth = "0";
      const nm = document.createElement("span"); nm.className = "nm"; nm.style.display = "block"; nm.textContent = a.title || a.name; nm.title = a.file.name;
      const [label, cls] = labelOf(a);
      const st = document.createElement("span"); st.className = "st " + cls; st.textContent = label;
      const src = document.createElement("span"); src.className = "src"; src.textContent = a.part ? "위 기사에 묶임" : sourceOf(a);
      nm.dataset.nm = src.dataset.src = a.id;
      const sub = document.createElement("span"); sub.className = "meta"; sub.append(src, st); tx.append(nm, sub);
      const ops = document.createElement("div"); ops.className = "ops";
      const btn = (text, title, off, fn, cls2) => {
        const b = document.createElement("button"); b.type = "button"; b.textContent = text; b.disabled = off; if (cls2) b.className = cls2;
        b.title = title; b.setAttribute("aria-label", a.name + " " + title); b.dataset.id = a.id;
        b.onclick = (e) => { e.stopPropagation(); fn(); };
        ops.append(b);
      };
      if (a.part) btn("풀기", "묶음에서 풀기", false, () => unjoin(a.id), "tie");
      else if (i) btn("묶기", "위 기사에 묶기", false, () => join(a.id), "tie");
      btn("▲", "위로", i === 0, () => step(a.id, -1));
      btn("▼", "아래로", state.articles.slice(i + 1).every((x) => x.part === a.id), () => step(a.id, 1));
      btn("×", "목록에서 빼기", working(a), () => removeArticle(a.id), "x");
      li.onclick = () => { select(a.id); pin(scrollY); };
      li.onkeydown = (e) => { if (e.target === li && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); select(a.id); pin(scrollY); document.querySelector(`#alist li[data-id="${a.id}"]`).focus({ preventScroll: true }); } };
      const below = (e) => { const b = li.getBoundingClientRect(); return e.clientY > b.top + b.height / 2; };
      const unmark = () => li.classList.remove("over-top", "over-bot");
      li.ondragstart = (e) => { dragId = a.id; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", a.name); li.classList.add("drag"); };
      li.ondragend = () => { dragId = null; renderList(); };
      li.ondragover = (e) => { if (!dragId) return; e.preventDefault(); unmark(); li.classList.add(below(e) ? "over-bot" : "over-top"); };
      li.ondragleave = unmark;
      li.ondrop = (e) => {
        if (!dragId) return;
        e.preventDefault();
        const id = dragId; dragId = null;
        place(id, a.id, below(e));
      };
      li.append(no, th, tx, ops);
      put(li);
      if (a.id === state.cur) after = true;
    });
  }
  // 첫 장을 옮기면 묶인 장이 함께 가고, 묶인 장은 자기 묶음 안에서만 자리를 바꾼다 (밖으로 끌면 풀린다)
  function place(id, target, after) {
    const A = state.articles, me = A.find((a) => a.id === id), t = A.find((a) => a.id === target);
    if (!me || !t || id === target) return renderList();
    const block = me.part ? [me] : A.filter((a) => headOf(a) === id);
    if (block.includes(t)) return renderList();
    const same = me.part && headOf(t) === me.part;
    const rest = A.filter((a) => !block.includes(a));
    let at;
    if (same) at = Math.max(rest.indexOf(t) + (after ? 1 : 0), rest.findIndex((a) => a.id === me.part) + 1);
    else {  // 남의 묶음 가운데에는 끼어들지 않는다
      const g = rest.filter((a) => headOf(a) === headOf(t)); at = after ? rest.indexOf(g[g.length - 1]) + 1 : rest.indexOf(g[0]);
      if (me.part) { me.part = ""; persist(me); }
    }
    rest.splice(at, 0, ...block); state.articles = rest;
    regroup(); persistMeta(); renderList(); fillInfo();
  }
  function step(id, d) {
    const A = state.articles, me = A.find((a) => a.id === id);
    const block = me.part ? [me] : A.filter((a) => headOf(a) === id);
    const t = A[d < 0 ? A.indexOf(block[0]) - 1 : A.indexOf(block[block.length - 1]) + 1];
    if (me.part && d < 0 && t && t.id === me.part) return unjoinUp(me, t);
    if (t) place(id, t.id, d > 0);
  }
  // 묶음의 둘째 장을 첫 장 위로 올리면 첫 장과 자리를 바꾼다: 목차 정보도 새 첫 장으로 옮긴다
  function unjoinUp(me, head) {
    const A = state.articles, i = A.indexOf(head);
    for (const k of ["title", "press", "place", "date"]) [me[k], head[k]] = [head[k], me[k]];
    [me.touched, head.touched] = [{ title: true, press: true, place: true, date: true }, head.touched];
    for (const a of A) if (a.part === head.id) a.part = me.id;
    me.part = ""; head.part = me.id; A[i] = me; A[i + 1] = head;
    for (const a of A) if (headOf(a) === me.id) persist(a);
    persistMeta(); renderList(); fillInfo();
  }
  // 목차에 꼭 있어야 하는 것 중 빠진 것: '제목 (매체, 종합, 16면)'
  const lacks = (a) => [!a.press && "매체", (!a.place || /^[A-Z]?\d+면$/.test(a.place.trim())) && "구분(종합·경제 등)", a.place && !/온라인/.test(a.place) && !/\d\s*면/.test(a.place) && "면"].filter(Boolean);
  const isToday = (d) => { const m = d.match(/(\d{1,2})\s*월\s*(\d{1,2})\s*일/), t = new Date(); return !!m && +m[1] === t.getMonth() + 1 && +m[2] === t.getDate(); };
  // 목차에 들어가는 꼴 그대로: 날짜는 오늘 기사가 아닐 때만
  const sourceOf = (a) => [a.press, a.place, isToday(a.date) ? "" : a.date].filter(Boolean).join(", ") || (reading(a) ? "제목·매체 읽는 중" : "매체·날짜 없음");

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
      for (const k of ["title", "press", "place", "date"]) if (got[k] && !a.touched[k] && (!a.known[k] || k === "place")) a[k] = got[k];  // 사람이 고친 칸은 그대로 둔다
      a.readNote = "";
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
  const storeFail = () => { $("list-note").hidden = false; $("list-note").textContent = "브라우저에 저장하지 못했습니다. 새로고침하면 목록이 사라지니 먼저 파일로 저장해 두세요."; };
  function persist(a) {
    if (!state.articles.includes(a)) return;
    const { id, file, name, status, error, joins, out, autoLayout, detect, ...rest } = a;
    const { mode, cols, char_h, unsure, why, title, press, place, date, read, readNote, touched, known, part } = rest;
    dbRun("articles", "readwrite", (s) => s.put({ id, file, name, status: status === "run" ? "wait" : status, error, joins, out, autoLayout, detect,
      mode, cols, char_h, unsure, why, title, press, place, date, read, readNote, touched, known, part })).catch(storeFail);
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
      for (const a of rows) { a.origUrl = URL.createObjectURL(a.file); a.thumb = a.out ? jpgUrl(a.out.result) : null; a.slot = null; a.job = false; fresh(a); if (!["wait", "done"].includes(a.status)) a.status = a.out ? "done" : "wait"; }
      state.articles = [...rows, ...state.articles]; regroup();
      if (!state.cur) state.cur = rows.some((a) => a.id === meta.cur) ? meta.cur : rows[0].id;
      renderList(); select(state.cur); pump(); readNext();
    } catch { storeFail(); }
  }
  // 고친 내용으로 다시 짠다. 그 기사를 기억하는 워커에 보내고, 없으면(새로고침 뒤) 원본과 영역 정보부터 넘긴다
  async function redo(a, msg, text) {
    a.job = true; refreshBusy(); renderList(); setStatus(`${a.name}: ${text}`, "busy");
    const buf = a.slot ? null : new Uint8Array(await a.file.arrayBuffer());
    if (!a.slot) {
      a.slot = freest();
      a.slot.w.postMessage({ type: "restore", key: a.id, bytes: buf, name: a.file.name, json: a.out.layout_json }, [buf.buffer]);
    }
    a.slot.jobs++;
    a.slot.w.postMessage({ ...msg, key: a.id });
  }

  // 기사마다 있어야 하는 값 (예전 버전에서 저장한 목록에도 채운다)
  function fresh(a) {
    const base = { mode: a.out ? "edit" : "auto", title: a.name, press: "", place: "", date: "", read: null, readNote: "", touched: {}, known: {}, part: "" };
    for (const k in base) if (a[k] === undefined) a[k] = base[k];
    return a;
  }
  function addFiles(files) {
    const imgs = [...files].filter((f) => f.type.startsWith("image/"));
    // '제목_1.jpg, 제목_2.jpg' 처럼 번호만 다른 파일은 한 기사로 보고 번호 순서로 묶는다
    const numbered = (f) => { const m = f.name.normalize("NFC").replace(/\.[^.]+$/, "").match(/^(.*[가-힣].*?)[\s_-]+(\d{1,2})$/); return m && ReadInfo.fromName(m[1]).title ? [m[1], +m[2]] : null; };
    const sets = {}; for (const f of imgs) { const k = numbered(f); if (k) (sets[k[0]] = sets[k[0]] || []).push([k[1], f]); }
    for (const k in sets) {
      const v = sets[k].sort((x, y) => x[0] - y[0]);
      if (v.length < 2 || v[0][0] !== 1 || v.some((x, i) => x[0] !== i + 1)) { delete sets[k]; continue; }
      const at = Math.min(...v.map((x) => imgs.indexOf(x[1])));
      for (const x of v) imgs.splice(imgs.indexOf(x[1]), 1);
      imgs.splice(at, 0, ...v.map((x) => x[1]));
    }
    const firstId = {};
    if (!imgs.length) { setStatus("이미지 파일(jpg, png)만 올릴 수 있습니다.", "fail"); return; }
    for (const f of imgs) {
      const a = { id: "a" + Date.now().toString(36) + "-" + (++state.seq), file: f, name: f.name.replace(/\.[^.]+$/, ""), status: "wait", joins: {},
                  origUrl: URL.createObjectURL(f), out: null };
      fresh(a);
      // 파일 이름에 적힌 매체·제목이 먼저, 없는 칸만 이미지에서 읽는다
      const set = numbered(f), key = set && sets[set[0]] ? set[0] : "";
      if (key) { if (firstId[key]) a.part = firstId[key]; else firstId[key] = a.id; }
      a.known = ReadInfo.fromName(key ? key + ".jpg" : f.name);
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
    const i = state.articles.findIndex((a) => a.id === id);
    if (i < 0 || working(state.articles[i])) return;
    const [a] = state.articles.splice(i, 1);
    const next = state.articles[i];
    if (next && next.part === id) {
      next.part = ""; for (const k of ["title", "press", "place", "date"]) if (a[k] && a[k] !== a.name) next[k] = a[k];
      for (const x of state.articles) if (x.part === id) { x.part = next.id; persist(x); }
      persist(next);
    }
    URL.revokeObjectURL(a.origUrl); if (a.thumb) URL.revokeObjectURL(a.thumb);
    if (a.slot) a.slot.w.postMessage({ type: "forget", key: id });
    dbRun("articles", "readwrite", (s) => s.delete(id)).catch(storeFail);
    if (state.cur === id) state.cur = (state.articles[i] || state.articles[i - 1] || {}).id || null;
    persistMeta(); renderList(); select(state.cur);
  }
  $("clear-all").onclick = () => {
    if (!confirm("목록의 기사와 편집 결과를 이 브라우저에서 모두 지울까요?")) return;
    for (const a of [...state.articles]) removeArticle(a.id);  // 편집 중인 기사는 남는다
  };
  function pump() {
    if (!state.ready) return;
    let a;
    for (;;) {
      a = state.articles.find((x) => x.status === "wait");
      const p = a && pool.find((x) => x.ready && !x.jobs);
      if (!p) break;
      state.queueRan = true;
      a.status = "run"; a.slot = p; p.jobs++;
      startOne(a, p);
    }
    const left = state.articles.filter((x) => x.status === "wait").length, run = state.articles.filter((x) => x.status === "run");
    // 기다리는 기사가 있을 때만 워커를 더 띄운다
    while (left && pool.length < most && pool.length < run.length + left) addWorker();
    refreshBusy(); renderList(); restLater();
    if (run.length) setStatus(`${run.length > 1 ? `${run.length}개 동시에` : run[0].name} 처리 중${left ? ` (남은 ${left}개)` : ""} · 보통 10~40초`, "busy");
    else if (!a) {
      // 여러 개를 차례로 짠 뒤에만 '모두 짰습니다'를 띄운다 (한 기사 다시 짜기 결과 메시지는 그대로 둔다)
      if (state.queueRan) {
        state.queueRan = false;
        const done = state.articles.filter((x) => x.status === "done").length;
        if (state.articles.length > 1) setStatus(`모두 끝났습니다 (${done}/${state.articles.length}개).`, "done");
      }
    }
  }
  async function startOne(a, p) {
    const buf = new Uint8Array(await a.file.arrayBuffer());
    p.w.postMessage({ type: "process", key: a.id, bytes: buf, name: a.file.name, mode: a.mode === "auto" ? "auto" : "edit" }, [buf.buffer]);
  }

  // 목록 아래쪽을 눌러도 오른쪽은 기사 첫머리부터: 내려온 만큼 오른쪽을 밀어 놓고, 위로 올리면 따라 올라간다
  const stage = document.querySelector(".stage"), wide = matchMedia("(min-width: 861px)");
  let pinned = 0;
  function pin(y) { pinned = wide.matches ? Math.max(0, y) : 0; stage.style.paddingTop = pinned ? pinned + 14 + "px" : ""; }
  addEventListener("scroll", () => { if (pinned && scrollY < pinned) pin(scrollY); }, { passive: true });
  wide.addEventListener("change", () => pin(0));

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
    refreshBusy();
    let tab = state.tab;
    const edited = a.out && a.mode === "edit";
    if (!edited && tab !== "orig") tab = "orig";
    else if (edited && tab === "orig" && state.lastSelected !== id) tab = "result";
    state.lastSelected = id;
    showTab(tab);
  }

  function onMessage(p, m) {
    const extra = !p.main;
    if (["result", "error"].includes(m.type) && ["process", "rebuild", "relayout", "word", "preview"].includes(m.kind)) p.jobs--;
    if (extra && m.type === "error" && (m.kind === "init" || /memory|out of bounds|fatal/i.test(m.message))) return retire(p);
    if (extra && ["progress", "status"].includes(m.type)) return;
    if (extra && m.type === "ready") { p.ready = true; return pump(); }
    const a = m.key ? state.articles.find((x) => x.id === m.key) : null;
    if (m.type === "progress") return setProgress(m.value);
    if (["word", "preview"].includes(m.kind) && m.type !== "status") {
      wordSlot = null; (m.kind === "word" ? wordDone : showPreview)(m);
      if (state.articles.some((x) => x.status === "wait")) pump();
      return;
    }
    if (m.type === "status") {
      if (!state.ready) setStatus(m.text, "busy");  // 첫 준비 단계(Python 내려받기 등)만 보인다
    }
    else if (m.type === "ready") {
      p.ready = state.ready = true; $("prog").hidden = true; updateWord();
      setStatus("준비됐습니다. 기사 이미지를 올려 주세요.", "done");
      while (pool.length < most) addWorker();  // 첫 워커가 받은 파일을 다시 쓰므로 금방 뜬다
      refreshBusy(); pump();
    } else if (m.type === "result") {
      if (a) {
        a.job = false;
        a.status = "done"; a.error = "";
        if (m.data.asis) {  // 3단 이하 → 원본 그대로
          Object.assign(a, { mode: "asis", cols: m.data.cols, char_h: m.data.char_h, unsure: m.data.unsure, why: m.data.why });
          a.read = m.data.read;
          persist(a); renderList(); if (state.cur === a.id) select(a.id);
          pump(); readNext(); return;
        }
        a.mode = "edit"; a.out = m.data; a.slot = p; a.why = ""; a.cols = m.data.cols; a.char_h = m.data.char_h;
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
      if (a) {
        a.job = false; if (a.status === "run") a.status = "done";
        if (!a.out) { Object.assign(a, { status: "done", mode: "asis", error: m.message.trim().split("\n").pop() }); if (a.cols === undefined) a.cols = 0; persist(a); }
        renderList(); if (state.cur === a.id) select(a.id);
      }
      setStatus((a ? a.name + ": " : "") + "처리하지 못했습니다 — " + m.message, "fail");
      if (state.articles.some((x) => x.status === "wait")) pump(); else refreshBusy();
    }
  }
  function setProgress(v) {
    const p = Math.round(v * 100);
    $("prog-bar").style.width = p + "%"; $("prog").setAttribute("aria-valuenow", p);
    if (!state.ready) $("status-text").textContent = $("status-text").textContent.replace(/ \d+%$/, "") + ` ${p}%`;
  }

  // ── 워드로 모으기 ─────────────────────────────────────────
  let wordBusy = false;
  // 워드에 넣을 묶음: 묶인 장까지 모두 끝난 기사만
  function readyList() {
    const wait = new Set(state.articles.filter((a) => a.status !== "done").map(headOf));
    return state.articles.filter((a) => !wait.has(headOf(a)));
  }
  function updateWord() {
    const list = readyList(), done = list.filter((a) => !a.part).length, left = heads().length - done;
    for (const b of ["save-word", "pv-save", "show-pv"]) $(b).disabled = wordBusy || !state.ready || !done;
    $("save-word").textContent = done ? `워드 저장 (${done}개)` : "워드 저장";
    if (!wordBusy) $("word-note").textContent = done && left ? `아직 처리 중인 기사 ${left}개는 빠집니다.` : "";
  }
  async function sendWord(type) {
    const list = readyList();
    if (!list.length || wordBusy) return;
    wordBusy = true; updateWord();
    const busy = pool.every((p) => p.jobs || !p.ready) ? " (지금 처리 중인 기사가 끝나면 만듭니다)" : "";
    $("word-note").textContent = (type === "word" ? "워드 파일을 만드는 중" : "미리 보기를 만드는 중") + busy;
    // 제목·매체를 아직 읽는 중이면 끝날 때까지 기다린다 (안 기다리면 목차에 빈칸으로 들어간다)
    for (let i = 0; i < 600 && list.some((a) => a.read && !a.part); i++) {
      $("word-note").textContent = "제목·매체를 마저 읽고 있습니다. 끝나면 바로 만듭니다.";
      readNext(); await new Promise((ok) => setTimeout(ok, 200));
    }
    const articles = await Promise.all(list.map(async (a) => ({
      data: a.mode === "edit" ? a.out.result_png : new Uint8Array(await a.file.arrayBuffer()),
      char_h: a.mode === "edit" ? a.out.char_h : a.char_h || 20, asis: a.mode !== "edit", cols: a.mode === "edit" ? 3 : a.cols || 0,
      title: a.title || a.name, press: a.press, place: a.place, date: a.date, join: !!a.part,
    })));
    const t = new Date();  // 저장하는 당일. 다른 날짜가 필요하면 워드에서 고친다
    state.wordDate = [t.getFullYear(), String(t.getMonth() + 1).padStart(2, "0"), String(t.getDate()).padStart(2, "0")].join("-");
    state.sent = list.map((a) => a.id);
    wordSlot = freest(); wordSlot.jobs++;
    wordSlot.w.postMessage({ type, articles, date: state.wordDate });
  }
  $("save-word").onclick = () => sendWord("word");
  $("pv-save").onclick = () => { $("pv").close(); sendWord("word"); };
  $("show-pv").onclick = () => sendWord("preview");
  $("pv-close").onclick = () => $("pv").close();
  $("pv").addEventListener("click", (e) => { if (e.target === $("pv")) $("pv").close(); });
  let pvUrls = [];
  $("pv").addEventListener("close", () => { pvUrls.forEach((u) => URL.revokeObjectURL(u)); pvUrls = []; $("pv-pages").replaceChildren(); });

  // 쪽 그림: A4(210×297mm)를 비율대로 줄여 그린다. 안쪽 자리는 % 로 놓아 화면 크기에 맞춰진다
  function showPreview(m) {
    wordBusy = false; updateWord();
    if (m.type === "error") { $("word-note").textContent = "미리 보기를 만들지 못했습니다: " + m.message; return; }
    const d = m.data, W = 210, H = 297, box = $("pv-pages");
    const el = (cls, text) => { const x = document.createElement("div"); x.className = cls; if (text) x.textContent = text; return x; };
    const sheet = (label, id) => {
      const card = document.createElement(id ? "button" : "div"); card.className = "pv-card"; if (id) card.type = "button";
      const p = el("pv-sheet"), bar = el("pv-bar"); bar.style.background = d.pink;
      const foot = el("pv-foot", "홍   보   팀"); foot.style.color = d.pink;
      p.append(el("pv-head", d.head), bar, foot); card.append(p, el("pv-label", label)); box.append(card);
      return [card, p];
    };
    const section = (p, y) => { const x = el("pv-sec", "▶ " + d.section); x.style.color = d.pink; x.style.top = y / H * 100 + "%"; p.append(x); };
    const own = sentList();
    // 목차: 매체가 빈 줄은 눈에 띄게
    const headsSent = own.filter((a) => a && !a.part), PER = 34;
    for (let i = 0; i < d.toc.length; i += PER) {
      const [, p] = sheet(d.toc.length > PER ? `목차 ${i / PER + 1}` : "목차");
      const toc = el("pv-toc");
      d.toc.slice(i, i + PER).forEach((t, k) => { const a = headsSent[i + k], row = el(a && lacks(a).length ? "bad" : "", `${i + k + 1}. ${t}`); toc.append(row); });
      if (!i) { section(p, 34); const t = el("pv-sec", "<목차>"); t.style.color = d.pink; t.style.top = 28 / H * 100 + "%"; p.append(t); }
      p.append(toc);
    }
    d.pages.forEach((pg, i) => {
      const a = own[pg.index];
      const [card, p] = sheet(`${pg.no}번${pg.small ? " · 글씨 작음" : ""}`, a && a.id);
      if (!i) section(p, 30);
      for (const it of pg.items) {
        const im = document.createElement("img"), u = jpgUrl(it.img); pvUrls.push(u); im.src = u; im.alt = "";
        im.style.width = it.w / W * 100 + "%"; im.style.left = (W - it.w) / 2 / W * 100 + "%"; im.style.top = it.y / H * 100 + "%"; im.style.height = it.h / H * 100 + "%";
        p.append(im);
      }
      if (a) { card.title = "눌러서 이 기사 고치기"; card.onclick = () => { $("pv").close(); if (!state.articles.includes(a)) return; select(a.id);
        document.querySelector(`#alist li[data-id="${a.id}"]`).scrollIntoView({ block: "center" }); pin(scrollY); }; }
    });
    const blank = headsSent.filter((a) => lacks(a).length).length;
    $("pv-info").textContent = `기사 ${d.toc.length}개 · ${box.children.length}쪽` + (blank ? ` · 노란 줄 ${blank}개는 매체·구분·면 중 빠진 것이 있습니다` : "") + (d.pages.some((p) => p.small) ? " · 글씨 작음: 한 쪽에 넣으려고 그 기사만 줄였습니다" : "");
    $("pv").showModal(); $("pv-pages").scrollTop = 0;
  }
  const sentList = () => state.sent.map((id) => state.articles.find((a) => a.id === id));
  function wordDone(m) {
    wordBusy = false; updateWord();
    if (m.type === "error") { $("word-note").textContent = "워드 파일을 만들지 못했습니다: " + m.message; return; }
    const name = `뉴스클리핑_${state.wordDate.slice(2).replaceAll("-", "")}.docx`;
    save(name, new Blob([m.data], { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" }));
    const blank = heads().filter((a) => lacks(a).length).length;
    $("word-note").textContent = name + " 파일을 내려받았습니다." + (blank ? ` 목차에 매체·구분·면 중 빠진 것이 있는 기사가 ${blank}개 있습니다.` : "");
  }

  // ── 목차 정보·편집 방식 ─────────────────────────────────────
  const FIELDS = ["title", "press", "place", "date"];
  function fillInfo() {
    const a = current(); if (!a) return;
    $("info").hidden = !!a.part;  // 묶인 장은 첫 장의 목차 정보를 쓴다
    for (const f of FIELDS) if (document.activeElement !== $("f-" + f) || $("f-" + f).dataset.id !== a.id) { $("f-" + f).value = a[f]; $("f-" + f).dataset.id = a.id; }
    $("info-note").textContent = reading(a) ? "빈칸을 이미지에서 읽는 중입니다." : a.readNote || (lacks(a).length ? "목차에 빠진 것: " + lacks(a).join(", ") : "");
  }
  for (const f of FIELDS) $("f-" + f).addEventListener("input", () => {
    const a = current(); if (!a) return;
    a[f] = $("f-" + f).value.replace(/\s*\n\s*/g, " "); a.touched[f] = true;
    if (f === "title") { $("cur-name").textContent = a.title || a.name; document.querySelector(`[data-nm="${a.id}"]`).textContent = a.title || a.name; }
    document.querySelector(`[data-src="${a.id}"]`).textContent = sourceOf(a);
    persist(a); fillInfo();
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

  addWorker();
  restoreList();

  const drop = $("drop"), input = $("file");
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => { if (input.files.length) addFiles(input.files); input.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); if (!dragId) addFiles(e.dataTransfer.files || []); });
  $("rebuild").onclick = () => {
    const a = current();
    if (!state.ready || !a || !a.out || working(a)) return;
    redo(a, { type: "rebuild", joins: { ...a.joins } }, "바꾼 띄어쓰기로 다시 짜는 중");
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
  $("ed-apply").onclick = () => {
    const a = current();
    if (!state.ready || !ed.base || !a || working(a)) return;
    redo(a, { type: "relayout", json: JSON.stringify(boxesToLayout()) }, "고친 영역으로 다시 짜는 중");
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
