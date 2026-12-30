// 기사 이미지에서 제목·매체·면·날짜를 읽는다. 글자 인식(tesseract)도 이 브라우저 안에서만 돈다.
(function (root) {
  // 이름: 다르게 적히거나 주소로 나오는 꼴
  const PRESS = {
    "조선일보": "朝鮮日報 chosun.com", "중앙일보": "JoongAng joongang", "동아일보": "東亞日報 donga.com", "경향신문": "khan.co", "한겨레": "hani.co",
    "한국일보": "hankookilbo", "서울신문": "seoul.co", "세계일보": "segye.com", "국민일보": "kmib", "문화일보": "munhwa.com",
    "매일경제": "mk.co 매경", "매일일보": "m-i.kr", "한국경제": "hankyung 한경닷컴", "서울경제": "sedaily", "머니투데이": "mt.co", "파이낸셜뉴스": "fnnews", "헤럴드경제": "heraldcorp",
    "아시아경제": "asiae", "이데일리": "edaily", "아주경제": "ajunews", "이투데이": "etoday", "디지털타임스": "dt.co", "전자신문": "etnews",
    "아시아투데이": "asiatoday", "뉴스1": "news1.kr", "뉴시스": "newsis", "연합뉴스": "yna.co", "연합뉴스TV": "", "뉴스핌": "newspim", "뉴데일리": "newdaily",
    "머니S": "moneys", "조선비즈": "chosunbiz", "비즈워치": "bizwatch", "더벨": "thebell", "블로터": "bloter", "지디넷코리아": "zdnet", "아이뉴스24": "inews24",
    "데일리안": "dailian", "노컷뉴스": "nocutnews", "오마이뉴스": "ohmynews", "프레시안": "pressian", "쿠키뉴스": "kukinews", "브릿지경제": "viva100",
    "메트로신문": "metroseoul", "메트로경제": "", "비즈니스포스트": "businesspost", "이코노미스트": "economist.co", "시사저널": "sisajournal", "시사저널e": "sisajournal-e",
    "시사위크": "sisaweek", "주간조선": "", "매경이코노미": "", "일요신문": "ilyo", "일간스포츠": "isplus", "스포츠조선": "sportschosun", "스포츠서울": "sportsseoul", "스포츠동아": "sports.donga",
    "스포츠경향": "sports.khan", "스포츠한국": "", "스포츠월드": "", "스포츠투데이": "stoo", "스타뉴스": "starnews", "텐아시아": "", "마이데일리": "mydaily", "엑스포츠뉴스": "xportsnews", "빌리어즈": "",
    "식품음료신문": "thinkfood", "식품외식경제": "foodbank", "식품저널": "foodnews", "푸드투데이": "foodtoday", "푸드경제신문": "", "푸드아이콘": "foodicon", "소비자가만드는신문": "consumernews",
    "컨슈머타임스": "cstimes", "여성경제신문": "womaneconomy", "여성신문": "womennews", "청년일보": "youthdaily", "핀포인트뉴스": "pinpointnews", "로이슈": "lawissue", "이로운넷": "eroun.net",
    "현대경제신문": "finomy", "데일리한국": "hankooki", "뉴스웨이": "newsway", "뉴스토마토": "newstomato", "더팩트": "tf.co", "더스쿠프": "thescoop", "투데이신문": "ntoday", "투데이코리아": "todaykorea",
    "미디어펜": "mediapen", "글로벌이코노믹": "g-enews", "이코노믹리뷰": "econovill", "이코노미톡뉴스": "", "파이낸셜포스트": "", "파이낸셜투데이": "fntoday", "한국금융신문": "fntimes", "대한금융신문": "",
    "녹색경제신문": "greened", "뉴스워치": "newswatch", "뉴스투데이": "news2day", "뉴스포스트": "newspost", "뉴스인사이드": "", "뉴스프리존": "newsfreezone", "뉴스저널리즘": "", "시장경제": "meconomynews",
    "서울파이낸스": "seoulfn", "시사뉴스": "sisa-news", "시사오늘": "sisaon", "시사캐스트": "", "위키트리": "wikitree", "위키리크스한국": "wikileaks-kr", "인사이트": "insight.co", "인사이트코리아": "insightkorea",
    "ZDNet Korea": "", "CEO스코어데일리": "ceoscoredaily", "EBN": "ebn.co", "MTN뉴스": "mtn.co", "SBS": "", "SBS Biz": "", "KBS": "", "MBC": "", "YTN": "ytn.co", "JTBC": "", "MBN": "", "TV조선": "", "채널A": "",
    "대구일보": "", "매일신문": "imaeil", "부산일보": "busan.com", "국제신문": "kookje", "경남신문": "", "영남일보": "yeongnam", "강원일보": "kwnews", "강원도민일보": "", "경기일보": "kyeonggi", "경인일보": "kyeongin", "인천일보": "",
    "전북일보": "", "광주일보": "", "전남일보": "", "대전일보": "daejonilbo", "충청투데이": "cctoday", "충청일보": "", "제주일보": "", "한라일보": "",
    "이뉴스투데이": "enewstoday", "일요서울": "", "국토일보": "", "한국농어민신문": "", "농민신문": "nongmin", "농수축산신문": "", "축산신문": "", "중소기업뉴스": "kbiz", "중소기업신문": "", "한스경제": "hansbiz", "한국스포츠경제": "",
    "에너지경제": "ekn.kr", "에너지경제신문": "", "프라임경제": "newsprime", "프라임신문": "", "포인트데일리": "pointdaily", "포인트경제": "pointe", "천지일보": "newscj", "내일신문": "naeil", "아이뉴스": "", "톱스타뉴스": "topstarnews",
    "금융경제신문": "", "금강일보": "", "남도일보": "", "더리브스": "", "더퍼블릭": "", "데일리팝": "", "디스커버리뉴스": "", "라이센스뉴스": "", "매드타임스": "", "문화뉴스": "mhns", "베이비뉴스": "", "비욘드포스트": "beyondpost", "빅데이터뉴스": "", "빅터뉴스": "",
    "CNB뉴스": "", "NSP통신": "", "newsis": "", "굿모닝경제": "", "신아일보": "shinailbo", "아시아타임즈": "asiatime", "업다운뉴스": "", "와이드경제": "", "우먼컨슈머": "", "월요신문": "", "전국매일신문": "", "조세일보": "joseilbo", "주간한국": "", "팍스경제TV": "", "폴리뉴스": "", "한국섬유신문": "", "한국정경신문": "", "헬스조선": "", "FETV": "", "M이코노미뉴스": "", "TV리포트": "",
  };
  delete PRESS.newsis;
  const squash = (s) => s.replace(/\s+/g, "");
  const hangul = (s) => (s.match(/[가-힣]/g) || []).length;
  function dist(a, b) {
    let row = [...Array(b.length + 1).keys()];
    for (let i = 1; i <= a.length; i++) {
      let prev = row[0]; row[0] = i;
      for (let j = 1; j <= b.length; j++) { const t = row[j]; row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] !== b[j - 1])); prev = t; }
    }
    return row[b.length];
  }
  const NAMES = Object.keys(PRESS).sort((a, b) => b.length - a.length);  // 긴 이름부터 (시사저널e > 시사저널)
  // 글 속에 매체 이름이 그대로 있나
  function nameIn(text) {
    const t = squash(text), low = t.toLowerCase();
    for (const n of NAMES) if (n.length >= 3 && t.includes(squash(n))) return n;
    for (const n of NAMES) for (const w of PRESS[n].split(" ")) if (w && low.includes(w.toLowerCase())) return n;
    return "";
  }
  // 짧은 로고 글자: 한 글자쯤 잘못 읽어도 가장 가까운 이름으로
  function nameLike(text) {
    const exact = nameIn(text);
    if (exact) return exact;
    const t = squash(text).replace(/[^가-힣A-Za-z0-9]/g, "");
    let best = "", bd = 9;
    for (const n of NAMES) { const d = dist(t, squash(n)); if (n.length >= 4 && d < bd && d <= (n.length >= 6 ? 2 : 1)) { bd = d; best = n; } }
    return best;
  }
  function dateIn(text) {
    const re = /(20\d\d)\s*[-.\/년]\s*(\d{1,2})\s*[-.\/월]\s*(\d{1,2})/g;
    for (const m of text.matchAll(re)) { const [mo, d] = [+m[2], +m[3]]; if (mo >= 1 && mo <= 12 && d >= 1 && d <= 31) return `${mo}월 ${d}일`; }
    return "";
  }
  // '2026년 11월 06일 (금) 17 면' · 'B04면 (IT,과학)' · '14 (유통/소비자)' → '유통/소비자, 14면'
  // no: 도장의 숫자를 모양으로 읽은 면 번호. 글자 인식보다 정확해서 있으면 그것을 쓴다
  function placeIn(text, no) {
    text = text.replace(/미\s*(\d)\s*면/g, "01$1면");  // 016면의 01 을 '미'로 읽은 것
    const rest = text.replace(/20\d\d\s*[-.\/년]\s*\d{1,2}\s*[-.\/월]\s*\d{1,2}\s*일?/g, " ").replace(/\d{1,2}:\d{2}/g, " ").replace(/\([월화수목금토일]\)/g, " ");
    const m = rest.match(/([A-Z]?)0*(\d{1,3})\s*면/) || rest.match(/(?:^|\s)([A-Z]?)0*(\d{1,3})\s*\(/) || rest.match(/(?:^|\s)([A-Z]?)0*(\d{1,3})\s*$/);
    if (no === "?") no = m && m[1] ? m[1] + m[2] : "";  // 앞에 붙은 글자(B·C)를 모르면 틀린 면을 적지 않는다
    else if (!no && m) no = m[1] + m[2];
    if (!no) return "";
    const sec = rest.match(/\(\s*([^()\n]*[가-힣][^()\n]*?)\s*\)/);
    // 'B06면 경제 금융'처럼 괄호 없이 면 뒤에 적힌 구분
    const bare = !sec && rest.match(new RegExp(`면[ \\t]+(${SECTION}(?:[ \\t·/]+[가-힣]{2,5})?)[ \\t]*(?:\\n|$)`));
    let page = no;
    if (/^[68]\d\d$/.test(page)) page = "B" + String(+page.slice(1));  // B02면의 B 를 6·8 로 읽은 것
    if (bare) return placeOf(bare[1].replace(/\s+/g, " "), page);
    return placeOf(sec && squash(sec[1]).replace(/^[^가-힣]{1,3},과학/, "IT,과학"), page);
  }
  // '경제, 19면'. 구분 안의 쉼표는 점으로 바꿔 칸이 늘어 보이지 않게 한다 (IT,과학 → IT·과학)
  const placeOf = (sec, page) => (sec && !isPress(sec) ? sec.trim().replace(/\s*,\s*/g, "·") + ", " : "") + page + "면";
  const isPress = (x) => !!x && NAMES.some((n) => squash(n) === squash(x));
  const REGION = "서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|충청|전북|전남|호남|경북|경남|영남|제주|수도권";
  const SECTION = "(?:[가-힣]{0,4}(?:종합|경제|산업|사회|정치|국제|문화|기획|기업|유통|금융|증권|부동산|생활|소비자|스포츠|오피니언|사설|라이프|비즈|커머스|정책|지역|전국|건강|과학|특집|피플|인물|마켓|프라이스)(?:[&·\\/][가-힣A-Z]{2,6})?)";
  function tidy(s) {
    if ((s.match(/["“”]/g) || []).length === 1) s = s.replace(/(^|[\s…])(['‘])([^'’"“”]+)["”]/, (m, p, q, t) => p + q + t + (q === "‘" ? "’" : "'"));  // '온정 릴레이" → 짝 맞춤
    return s.replace(/[`´]/g, "'").replace(/[.。]*…[.…。]*|\.{3,}|‥+/g, "…").replace(/\s*[ㆍ・•]\s*-?\s*/g, "·").replace(/[|｜{}~_\\、]+/g, " ").replace(/(^|\s)[ㄱ-ㅎㅏ-ㅣ]+(?=\s|$)/g, " ").replace(/\s+/g, " ")
      .replace(/^[^가-힣A-Za-z0-9"'“‘\[(<「]+/, "").trim();
  }
  // 여러 줄 제목 잇기: 본문에 붙어 나오는 낱말이면 줄이 낱말 가운데서 끊긴 것
  function joinLines(lines, body) {
    const b = " " + body.replace(/\s+/g, " ");
    return lines.reduce((acc, l) => {
      if (!acc) return l;
      const x = (acc.match(/[가-힣A-Za-z0-9]+$/) || [""])[0], y = (l.match(/^[가-힣A-Za-z0-9]+/) || [""])[0];
      // 온라인 제목은 글자 단위로 줄이 넘어간다: 다음 줄이 한 글자로 시작하면 대개 앞 낱말의 끝 글자
      const cut = body && x && y && ((/^[가-힣]$/.test(y) && /[가-힣]$/.test(x) && !/[왜첫새더안못그이내두세한전신및등]/.test(y)) || b.includes(x + y) && !b.includes(x + " " + y));
      return acc + (cut ? "" : " ") + l;
    }, "");
  }
  const med = (v) => v.slice().sort((a, b) => a - b)[v.length >> 1] || 0;
  // tesseract 의 blocks → [{text, x0,y0,x1,y1, h(글자 높이), conf}]
  // title: 제목 칸만 오린 그림. 잡음이 들어올 일이 없으므로 확신이 낮아도 한글 낱말은 버리지 않는다
  function linesOf(data, title) {
    const sure = (w, end) => title && hangul(w.text) >= (end ? 2 : 1);
    const out = [];
    for (const bl of data.blocks || []) for (const p of bl.paragraphs) for (const l of p.lines) {
      const ws = l.words.filter((w) => w.text.trim());
      let text = l.text.trim();  // 낱말 상자는 글자마다 쪼개져 있어 띄어쓰기는 줄 글자를 따른다
      const drop = (w, end) => { const t = w.text.trim(); if (end ? text.endsWith(t) : text.startsWith(t)) text = (end ? text.slice(0, -t.length) : text.slice(t.length)).trim(); };
      while (ws.length > 1 && !sure(ws[ws.length - 1], true) && (ws[ws.length - 1].confidence < 45 || !/[가-힣A-Za-z0-9…"'”’?!\])]/.test(ws[ws.length - 1].text))) drop(ws.pop(), true);  // 줄 끝 아이콘
      while (ws.length > 1 && !sure(ws[0]) && ws[0].confidence < 30) drop(ws.shift(), false);
      if (!ws.length || !text) continue;
      out.push({ text, h: med(ws.filter((w) => hangul(w.text)).map((w) => w.bbox.y1 - w.bbox.y0)), conf: l.confidence,
                 x0: ws[0].bbox.x0, y0: l.bbox.y0, x1: ws[ws.length - 1].bbox.x1, y1: l.bbox.y1 });
    }
    out.sort((a, b) => a.y0 - b.y0);
    // 한 줄이 둘로 쪼개져 읽힌 것(같은 높이·같은 글자 크기)은 왼쪽부터 다시 잇는다
    for (let i = 0; i < out.length; i++) for (let j = i + 1; j < out.length && j < i + 6; j++) {
      const p = out[i], q = out[j], hh = Math.min(p.y1 - p.y0, q.y1 - q.y0);
      if (Math.min(p.y1, q.y1) - Math.max(p.y0, q.y0) < 0.6 * hh || Math.abs(p.h - q.h) > 0.25 * Math.max(p.h, q.h)) continue;
      const [l, r] = p.x0 < q.x0 ? [p, q] : [q, p], gap = r.x0 - l.x1;
      if (gap < -0.5 * p.h || gap > 1.6 * p.h) continue;
      out[i] = { text: l.text + " " + r.text, h: Math.max(p.h, q.h), conf: Math.min(l.conf, r.conf), x0: l.x0, y0: Math.min(p.y0, q.y0), x1: r.x1, y1: Math.max(p.y1, q.y1) };
      out.splice(j, 1); j = i;
    }
    return out;
  }
  const NOISE = /무단|저작권|허락없이|기자\s*[=<(]|구독|댓글|News\s*Clipping|관련\s*뉴스$|글자\s*크기|입력\s*20|홍보팀/;
  // 온라인 기사 한 쪽에서: 위쪽의 가장 큰 글자 줄이 제목
  function fromPage(lines, height, ch) {
    const body = lines.map((l) => l.text).join("\n");
    const cand = lines.filter((l) => l.y0 < 0.6 * height && l.conf > 50 && hangul(l.text) >= 6 && !NOISE.test(l.text) && !(hangul(l.text) < 10 && nameLike(l.text)) && l.h > 1.15 * ch && l.h < 6 * ch);
    let title = "", ti = -1;
    if (cand.length) {
      const top = Math.max(...cand.map((l) => l.h));
      const first = cand.find((l) => l.h > 0.82 * top);
      const group = [first]; ti = lines.indexOf(first);
      for (const l of lines.slice(ti + 1)) {
        const last = group[group.length - 1];
        if (l === last || l.y0 - last.y1 > 1.1 * first.h) break;
        if (l.h > 0.8 * first.h && l.h < 1.25 * first.h && l.conf > 40 && hangul(l.text) && Math.abs(l.x0 - first.x0) < 3 * first.h && group.length < 3) group.push(l); else break;
      }
      title = tidy(joinLines(group.map((l) => l.text.trim()), body));
    }
    const head = ti > 0 ? lines.slice(0, ti) : [];
    let press = "";
    for (const l of head) if (!press && hangul(l.text) < 25) press = nameLike(l.text);
    const by = body.match(/[(\[]\s*[가-힣]{2,4}\s*=\s*([^)\]\s]{2,8})/) || body.match(/([가-힣A-Za-z0-9]{2,8})\s+[가-힣]{2,4}\s*기자/) || body.match(/\[\s*([가-힣A-Za-z0-9]{3,9})\s*[=ㅣ|\/ ]\s*[가-힣]{2,4}\s*기자/);
    if (!press && by) press = nameLike(by[1]);
    if (!press) for (const l of lines) if (!press && /https?:|www\.|\.co\b|\.com|\.kr|ⓒ|©|무단/.test(l.text) && !/사진|이미지/.test(l.text)) press = nameIn(l.text);
    // 좁은 지면의 '10 (사회)' · 'B02면 (종합)' 줄 — 제목 위쪽에서만
    let place = "";
    for (const l of head) if (!place && /(^|\s)[A-Z]?\d{1,3}\s*(면|\(\s*[가-힣A-Z][^()]*\))\s*$|\d\s*면\s*\(/.test(l.text) && hangul(l.text) < 16) place = placeIn(l.text);
    return { title, press, place, date: dateIn(body) };
  }

  // 파일 이름에서: '경향신문_떡하니 장르가 된 떡볶이 맛' · '[경향신문] 제목' · '20261110_경향신문_18면_제목' · '제목 (경향신문)' …
  const EDGE = "\\s_\\-\\[\\](){}<>【】|,·:/";
  const GENERIC = /^(예시|스크린\s?샷|캡[처쳐]|화면|이미지|사진|무제|제목\s?없음|새\s?파일|다운로드|기사|지면|스캔|KakaoTalk|IMG|image|screenshot|capture|scan|page|download|clip)[\s\d_.()\-가-힣]{0,12}$/i;
  // 제목 끝에 딸려 온 구분·면('… 로켓 배송 경제 B01', '… 이전 종합')을 떼어 낸다. sec 을 알면 그 구분만
  function trimTail(title, sec) {
    const part = sec ? sec.split("·")[0].replace(/[.*+?^${}()|[\]\\]/g, "\\$&") : `(?:${SECTION}|${REGION})`;
    const m = title.match(new RegExp(`^(.*\\S)\\s+(${sec ? `${part}[가-힣&·/]{0,6}` : part})(?:\\s*([A-Z]?)0*(\\d{1,3})\\s*면?)?\\s*$`));
    if (!m || squash(m[1]).length < 6) return null;
    if (!m[4] && /(?:^|\s)(한국|우리|세계|글로벌|지역|국가|내수|실물|한반도|북한|미국|중국|일본|유럽|올해|내년|민생|서민)$/.test(m[1])) return null;  // '살아나는 한국 경제'
    return { title: m[1], sec: m[2], page: m[4] ? m[3] + m[4] : "" };
  }
  function fromName(name) {
    let t = " " + name.normalize("NFC").replace(/\.(jpe?g|png|gif|webp|bmp|tiff?|heic)$/i, "").replace(/\s*(\(\d{1,2}\)|- 복사본|_3단)\s*$/g, "") + " ";
    const out = { title: "", press: "", date: "", place: "" };
    // 정해진 꼴 '제목 (매체, 구분, 16면)' 은 적힌 그대로 쓴다. 날짜는 있어도 되고, 구분이 빠졌으면 나중에 이미지에서 읽는다
    const form = t.match(/^\s*(?:\d{1,2}\.\s+)?(.*\S)\s*[(\[]\s*([^()\[\],]{2,14}?)\s*,\s*(?:([^()\[\]]{1,20}?)\s*,\s*)?([A-Z]?)0*(\d{1,3})\s*면\s*(?:,\s*(\d{1,2})월\s*(\d{1,2})일\s*)?[)\]]\s*$/);
    if (form) {
      const name = NAMES.find((n) => squash(n) === squash(form[2])) || nameIn(form[2]) || form[2];
      let title = form[1].replace(/[_\s]+/g, " ").trim(), sec = isPress(form[3]) || squash(form[3] || "") === squash(name) ? "" : form[3];
      const tail = trimTail(title, sec);
      if (tail) { title = tail.title; sec = sec || tail.sec; }
      return { title, press: name, place: placeOf(sec, form[4] + form[5]), date: form[6] ? `${+form[6]}월 ${+form[7]}일` : "" };
    }
    const HARD = "_\\[\\](){}<>【】|,/";
    const take = (re, fn) => { const m = t.match(re); if (m && fn(m) !== false) t = t.slice(0, m.index) + " _ " + t.slice(m.index + m[0].length); };
    // 목차 꼴: '제목 (매체, 경제, 18면, 11월 10일)'
    t = t.replace(/[(\[]([^()\[\]]*?)([가-힣A-Z\/]{2,12}),\s*([A-Z]?\d{1,3})면/, "[$1$3면($2)");
    const day = (mo, d) => (+mo >= 1 && +mo <= 12 && +d >= 1 && +d <= 31 ? ((out.date = `${+mo}월 ${+d}일`), true) : false);
    take(/(?<!\d)20\d\d\s*[-._년\/]\s*(\d{1,2})\s*[-._월\/]\s*(\d{1,2})(?!\d)\s*일?(\s*\([월화수목금토일]\))?/, (m) => day(m[1], m[2]));
    if (!out.date) take(/(?<!\d)(?:20)?\d\d([01]\d)([0-3]\d)(?!\d)/, (m) => day(m[1], m[2]));
    if (!out.date) take(new RegExp(`(?:(?<=(?:^|[${HARD}])\\s*)(\\d{1,2})월\\s*(\\d{1,2})일(?=[${EDGE}])|(?<=[${EDGE}])(\\d{1,2})월\\s*(\\d{1,2})일(?=\\s*(?:$|[${HARD}])))`), (m) => day(m[1] || m[3], m[2] || m[4]));
    // '제목 경제 B01' · '제목 종합 05면 (동아일보)' · '제목 라이프 21면 서울경제': 구분과 면이 나란히 적힌 것
    take(new RegExp(`(?<=[${EDGE}])(${SECTION}|${REGION})[\\s_,(]*(?:([A-Z])0*(\\d{1,3})\\s*면?|0+(\\d{1,2})\\s*면?|(\\d{1,3})\\s*면)(?=[${EDGE}])`), (m) => {
      if (isPress(m[1])) return false;
      out.place = placeOf(m[1], (m[2] || "") + (m[3] || m[4] || m[5]));
    });
    if (!out.place) take(new RegExp(`(?<=[${EDGE}])([A-Z]?)0*(\\d{1,3})\\s*면(\\s*\\(([가-힣A-Z,/]{2,12})\\))?(?=[${EDGE}])`), (m) => { out.place = placeOf(m[4], m[1] + m[2]); if (isPress(m[4])) out.press = NAMES.find((n) => squash(n) === squash(m[4])); });
    if (out.place && !out.place.includes(",")) take(new RegExp(`[${HARD}]\\s*(${SECTION})\\s*(?=[${HARD}])`), (m) => { out.place = m[1] + ", " + out.place; });
    if (!out.place) take(new RegExp(`(?<=[${EDGE}])온라인(뉴스)?(?=\\s*[_\\-\\])|,]|\\s*$)`), () => { out.place = "온라인뉴스"; });
    // 매체: 앞이나 끝, 또는 _ [ ] ( ) 로 떨어져 있는 이름만 (제목 속 낱말을 매체로 보지 않게)
    const cut = (x) => x.replace(/^[\s_\-\[\](){}<>【】|,·:/]+|[\s_\-\[({<【|,·:/]+$/g, "");
    const esc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s*");
    const known = [...NAMES, ...Object.values(PRESS).flatMap((v) => v.split(" ")).filter((w) => /^[가-힣一-龥]{2,}$/.test(w))].map(esc).join("|");
    const press = (m) => { out.press = nameIn(m[1]) || NAMES.find((n) => squash(n) === squash(m[1])) || squash(m[1]); };
    if (!out.press) take(new RegExp(`[${HARD}]\\s*(${known})\\s*(?=[${HARD}]|-\\s|\\s-|\\s*$)[\\])}>】]?`), press);
    if (!out.press) take(new RegExp(`^[\\s_\\-\\[\\](){}<>【】]*(${known})(?=[${EDGE}])[\\s\\])}>】]*`), (m) => (/^(인사이트|시장경제)$/.test(m[1]) && !/[_\-\])】]/.test(t.slice(m[0].length - 1, m[0].length + 1)) ? false : press(m)));
    if (!out.press) take(new RegExp(`[\\s\\-(](${known})\\s*\\)?\\s*$`), press);
    // 목록에 없는 매체라도 떨어져 있고 이름꼴이면 받는다
    if (!out.press) take(new RegExp(`(?:^\\s*|[${HARD}]\\s*)([가-힣A-Za-z0-9]{1,8}(?:신문|일보|경제|뉴스|투데이|타임스|타임즈|저널|데일리|방송))\\s*[${HARD}]`), press);
    const title = cut(t.replace(/([\[(,])[\s_,\])]*$/, " ").replace(/[_\s]+/g, " ").replace(/\(\s*[,\s]*\)|\[\s*\]/g, " ").replace(/\s+/g, " "));
    if (hangul(title) >= 5 && !GENERIC.test(title)) out.title = title;
    if (out.title && out.place) {  // 면은 적혀 있는데 구분이 제목 끝에 딸려 남은 것
      const sec = out.place.includes(",") ? out.place.split(",")[0] : "", tail = trimTail(out.title, sec);
      if (tail) { out.title = tail.title; if (!sec) out.place = placeOf(tail.sec, out.place); out.place = out.place.replace(/면면$/, "면"); }
    }
    if (!out.title && !out.press && GENERIC.test(cut(name.normalize("NFC").replace(/\.\w+$/, "")).replace(/[\d_.\-\s]+.*$/, "") || "image")) out.date = "";  // 캡처한 날짜일 뿐
    return out;
  }

  // rd: 파이썬 readinfo.reading 의 결과. recognize(png, psm) → tesseract data. have: 파일 이름 등으로 이미 아는 값
  async function read(rd, recognize, have = {}) {
    const out = { title: have.title || "", press: have.press || rd.logo || "", date: have.date || "", place: have.place || "" };
    const full = (p) => p.includes(",");
    const fill = (p) => { if (p && (!out.place || (!full(out.place) && full(p) && p.endsWith(", " + out.place)))) out.place = p; };
    if (rd.date && !(out.date && full(out.place))) { const t = (await recognize(rd.date, "6")).text; out.date = out.date || dateIn(t); fill(placeIn(t, rd.page_no)); }
    if (!out.press && rd.press) out.press = nameLike((await recognize(rd.press, "7")).text);
    if (rd.title && !out.title) {
      const ls = linesOf(await recognize(rd.title, "6"), true).filter((l) => /[가-힣A-Za-z0-9]/.test(l.text) && (l.conf > 30 || hangul(l.text) >= 5));
      out.title = tidy(joinLines(ls.map((l) => l.text.trim()), ""));
    }
    if (rd.page && (!out.title || !out.press || !out.date || !out.place)) {
      const d = await recognize(rd.page, "3"), ls = linesOf(d);
      const p = fromPage(ls, rd.page_h, rd.char_h * rd.page_scale);
      fill(p.place); for (const k in p) if (!out[k]) out[k] = p[k];
    }
    if (hangul(out.title) < 3) out.title = "";
    const tail = have.title && full(out.place) && trimTail(out.title, out.place.split(",")[0]);
    if (tail) out.title = tail.title;
    return out;
  }
  root.ReadInfo = { read, fromName, dateIn, placeIn, nameLike, nameIn, tidy, joinLines };
})(typeof module === "undefined" ? self : module.exports);
