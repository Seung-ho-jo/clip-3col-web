// 로그인: 맞아야 편집기 코드를 불러온다. 이 저장소는 공개라서 아이디·비밀번호는 적지 않고 느린 해시(PBKDF2)만 둔다.
// 서버가 없는 페이지라 화면을 잠그는 정도다. 기사 이미지는 로그인과 상관없이 브라우저 밖으로 나가지 않는다.
(() => {
  const SALT = "466d4a80f73f0e69c78cf64889628aef", ROUNDS = 1000000;
  const ALLOWED = [
    "dfa73c8b5bb44a1c7f27463a505b801bbcb32d8002650f1f4f502e85b59f38a5",
    "1c427d9931cd0dd795233120ef75dcf004ece74d7d8e415f44eb98107753bc62",
    "ccf13cddcc8654aefcb2688c12b860e40682e66db48294a1be1328e9fea52a16",
    "2d27ef84ddca1846f1097d33ce01e9ea124bb4b62da8f6ce9e677c6b77d99393",
    "6990cddad967ef715c0ccbfdd05c130fd25d534f08be49c296dcd2f8577f8842",
  ];
  const KEY = "clip-login", $ = (id) => document.getElementById(id);
  const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
  async function digest(id, pw) {
    const enc = new TextEncoder(), key = await crypto.subtle.importKey("raw", enc.encode(id + "\n" + pw), "PBKDF2", false, ["deriveBits"]);
    return hex(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: enc.encode(SALT), iterations: ROUNDS }, key, 256));
  }
  function open() {
    $("login").hidden = true; $("app").hidden = false;
    for (const src of ["ocr/tesseract.min.js", "readinfo.js", "app.js"]) {
      const s = document.createElement("script"); s.src = src; s.async = false; document.body.append(s);
    }
  }
  // 탭을 닫으면 풀린다. 새로고침에는 유지
  if (ALLOWED.includes(sessionStorage.getItem(KEY))) open();
  else { $("login").hidden = false; $("login-id").focus(); }

  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("login-go"), msg = $("login-msg");
    if (btn.disabled) return;
    btn.disabled = true; msg.textContent = "확인하는 중";
    try {
      const h = await digest($("login-id").value.trim(), $("login-pw").value);
      if (ALLOWED.includes(h)) { sessionStorage.setItem(KEY, h); $("login-pw").value = ""; msg.textContent = ""; open(); return; }
      msg.textContent = "아이디나 비밀번호가 맞지 않습니다."; $("login-pw").value = ""; $("login-pw").focus();
    } catch { msg.textContent = "확인하지 못했습니다. 브라우저를 최신으로 올린 뒤 다시 해 주세요."; }
    btn.disabled = false;
  });
  $("logout").onclick = () => { sessionStorage.removeItem(KEY); location.reload(); };
})();
