/* UI 모음 (/settings/ui): every part of life-ui (life's pages and the app screens share it), in both
   themes, and the React parts life's own pages draw with. The demos move: the theme switch here only
   previews (the saved choice is 설정 → 화면 테마; the page leaves with the theme it came with), and a
   sheet, dialog or toast a demo opens belongs to the kit. Nothing here is the member's data, so the
   page is not live. The server's data: routes.ui_gallery (the app colours). docs/impl/20-tools-ui.md */
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { ui } from "../../../core/web/ui/life";
import { BusyButton, definePage, ErrorLine, useBusy } from "../../../core/web/ui/page";
import { openSheet, type Sheet } from "../../../core/web/ui/sheet";

const BARS = [
  { label: "예식", value: 1200 }, { label: "스드메", value: 450 }, { label: "혼수", value: 800 },
  { label: "여행", value: 600 }, { label: "예물", value: 300 },
];
const REGIONS = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"];

function Group({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className="gallery-group" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

/* A part the kit draws (an element of LifeUI), put into a place on the page and taken away with it. */
function Kit({ draw, className, tag = "div", ...rest }: { draw: (place: HTMLElement) => void; className?: string; tag?: "div" | "span"; [attr: string]: any }) {
  const place = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = place.current!;
    draw(el);
    return () => el.replaceChildren();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const Tag = tag as any;
  return <Tag ref={place} className={className} {...rest} />;
}

/* "지금 테마 / 밝게 / 어둡게": a preview on <html> only, put back when the page leaves. */
function ThemeBar() {
  const saved = useRef(document.documentElement.getAttribute("data-theme"));
  const [theme, setTheme] = useState("");
  useEffect(() => {
    const html = document.documentElement;
    const value = theme || saved.current;
    if (value) html.setAttribute("data-theme", value);
    else html.removeAttribute("data-theme");
  }, [theme]);
  useEffect(() => () => {
    const html = document.documentElement;
    if (saved.current) html.setAttribute("data-theme", saved.current);
    else html.removeAttribute("data-theme");
  }, []);
  return (
    <div className="gallery-bar glass" data-gallery-theme="">
      <fieldset>
        <legend className="sr-only">미리 볼 테마</legend>
        <div className="segmented">
          {[["", "지금 테마"], ["light", "밝게"], ["dark", "어둡게"]].map(([value, label]) => (
            <label key={value}><input type="radio" name="preview_theme" value={value} checked={theme === value} onChange={() => setTheme(value)} /><span>{label}</span></label>
          ))}
        </div>
      </fieldset>
    </div>
  );
}

/* waits that end at once when the page leaves */
function useWaits() {
  const waits = useRef(new Set<() => void>());
  useEffect(() => () => { for (const over of Array.from(waits.current)) over(); }, []);
  return (ms: number) => new Promise<void>((resolve) => {
    const over = () => {
      if (!waits.current.delete(over)) return;
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(over, ms);
    waits.current.add(over);
  });
}

function SheetForm({ sheet }: { sheet: Sheet }) {
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  function save() {
    if (!title.trim()) {
      setError("할 일을 적어 주세요.");
      input.current?.focus();
      return;
    }
    sheet.close(title.trim());
  }
  return (
    <form onSubmit={(e) => { e.preventDefault(); save(); }}>
      <div className="field"><label className="label" htmlFor="sheet-title">할 일</label>
        <input ref={input} type="text" id="sheet-title" required placeholder="예: 청첩장 주문" value={title} onChange={(e) => setTitle(e.target.value)} /></div>
      <div className="field"><label className="label" htmlFor="sheet-date">날짜</label><input type="date" id="sheet-date" /></div>
      <div className="field"><label className="label" htmlFor="sheet-kind">분류</label><select id="sheet-kind"><option>예식</option><option>스드메</option><option>혼수</option></select></div>
      <label className="set-row"><span className="set-row-text"><span className="set-row-main">알림 받기</span></span><input type="checkbox" className="switch" defaultChecked /></label>
      <ErrorLine text={error} />
      <sheet.Foot>
        <button type="button" className="btn" onClick={() => sheet.close()}>취소</button>
        <button type="button" className="btn btn-primary" onClick={save}>저장</button>
      </sheet.Foot>
    </form>
  );
}

function Layers({ wait }: { wait: (ms: number) => Promise<void> }) {
  const [out, setOut] = useState("");
  const gone = useRef(false);
  useEffect(() => () => { gone.current = true; }, []);
  function picked(label: string, value: any) {
    if (gone.current) return; /* answered after the page left */
    setOut(value === null ? `${label}: 닫았어요` : `${label}: ${value === "" ? "(지움)" : value}`);
  }
  const UI = ui();
  function sheet() {
    openSheet("할 일 넣기", (s) => <SheetForm sheet={s} />, { focus: "#sheet-title" }).closed.then((value) => {
      if (value) UI.toast(`‘${value}’ 넣었어요. (미리보기라 저장은 안 돼요)`);
    });
  }
  function closeLayers() {
    /* a dialog over a sheet, closed together as the shell closes what is open before it shows another page */
    UI.sheet({ title: "아래 시트", body: "조금 뒤에 위의 창과 함께 닫혀요." });
    UI.alert("두 창이 곧 함께 닫혀요.", { title: "위 창" });
    wait(1500).then(() => UI.closeLayers()).then(() => picked("겹친 창", "함께 닫았어요"));
  }
  return (
    <div className="card">
      <div className="gallery-row">
        <button type="button" className="btn btn-primary" data-demo="sheet" onClick={sheet}>시트 열기</button>
        <button type="button" className="btn" data-demo="confirm"
          onClick={() => UI.confirm("이대로 진행할까요?", { title: "확인" }).then((ok: boolean) => picked("확인 창", ok ? "확인" : "취소"))}>확인 창</button>
        <button type="button" className="btn btn-danger" data-demo="confirm-danger"
          onClick={() => UI.confirm("이 기록을 지울까요? 되돌릴 수 없어요.", { ok: "지우기", danger: true }).then((ok: boolean) => picked("지우기 확인", ok ? "지움" : "취소"))}>지우기 확인</button>
        <button type="button" className="btn" data-demo="alert"
          onClick={() => UI.alert("알림 권한은 휴대폰 설정에서 바꿀 수 있어요.", { title: "안내" }).then(() => picked("안내 창", "확인"))}>안내 창</button>
        <button type="button" className="btn" data-demo="close-layers" onClick={closeLayers}>겹친 창 함께 닫기</button>
      </div>
      <div className="gallery-row">
        <button type="button" className="btn" data-demo="toast" onClick={() => UI.toast("저장했어요.")}>토스트</button>
        <button type="button" className="btn" data-demo="toast-action"
          onClick={() => UI.toast("기록을 지웠어요.", { action: "되돌리기", onAction: () => UI.toast("되돌렸어요.") })}>되돌리기 토스트</button>
      </div>
      <div className="gallery-row">
        <button type="button" className="btn btn-sm" data-demo="pick-date"
          onClick={() => UI.pickDate({ title: "날짜 고르기", clearable: true }).then((v: any) => picked("날짜", v))}>날짜 고르기</button>
        <button type="button" className="btn btn-sm" data-demo="pick-month"
          onClick={() => UI.pickMonth({ title: "달 고르기" }).then((v: any) => picked("달", v))}>달 고르기</button>
        <button type="button" className="btn btn-sm" data-demo="pick-time"
          onClick={() => UI.pickTime({ title: "시각 고르기", value: "14:00" }).then((v: any) => picked("시각", v))}>시각 고르기</button>
        <button type="button" className="btn btn-sm" data-demo="pick-option"
          onClick={() => UI.pickOption({ title: "지역", options: REGIONS.map((n) => ({ value: n, label: n })) }).then((v: any) => picked("목록", v))}>목록 고르기</button>
      </div>
      <p className="status" data-demo="pick-out" role="status">{out}</p>
    </div>
  );
}

function Month() {
  const [out, setOut] = useState("");
  return (
    <>
      <Kit className="card" data-demo="month" draw={(place) => {
        const UI = ui();
        const base = UI.today().slice(0, 8);
        const marks: Record<string, string> = { [`${base}03`]: "가봉", [`${base}10`]: "드레스 피팅", [`${base}17`]: "청첩장", [`${base}24`]: "리허설" };
        UI.monthView(place, { marks, onSelect: (date: string) => setOut(`${UI.formatDate(date)} · ${marks[date] || "일정 없음"}`) });
      }} />
      <p className="status" data-demo="month-out" role="status">{out}</p>
    </>
  );
}

function Gallery({ data }: { data: any }) {
  const wait = useWaits();
  const [busy, run] = useBusy();
  const [chip, setChip] = useState("전체");
  const [tab, setTab] = useState("할 일");
  const [range, setRange] = useState("40");
  const [reactError, setReactError] = useState("");
  return (
    <>
      <header className="page-head head-row">
        <div>
          <p className="eyebrow"><a href="/settings">설정</a></p>
          <h1>UI 모음</h1>
          <p className="sub">life와 내가 만든 앱이 함께 쓰는 부품이에요. 앱마다 색만 달라요.</p>
        </div>
      </header>

      <ThemeBar />

      <Group id="g-color" title="앱 색">
        <div className="card">
          <p className="card-why">앱을 만들 때 고른 색이 버튼, 탭, 진행 막대의 색이 돼요.</p>
          <div className="gallery-row">
            {data.colors.map((c: string) => <span key={c} className={`accent-${c} tinted`}><button type="button" className="btn btn-primary btn-sm">{c}</button></span>)}
          </div>
        </div>
      </Group>

      <Group id="g-text" title="글자">
        <div className="card">
          <p className="eyebrow">12월 8일 화요일 · .eyebrow</p>
          <p className="title-xl">큰 제목 .title-xl</p>
          <p className="title">제목 .title</p>
          <p>본문이에요. 해요체로 짧게 써요.</p>
          <p className="muted">흐린 글 .muted</p>
          <p className="hint">도움말 .hint</p>
          <span className="big-num">1,250,000원</span>
        </div>
      </Group>

      <Group id="g-btn" title="버튼">
        <div className="card">
          <div className="gallery-row">
            <button type="button" className="btn btn-primary">저장</button>
            <button type="button" className="btn">보통</button>
            <button type="button" className="btn btn-quiet">조용히</button>
            <button type="button" className="btn btn-danger">지우기</button>
            <button type="button" className="btn btn-glass">유리</button>
          </div>
          <div className="gallery-row">
            <button type="button" className="btn btn-primary btn-sm">작은 버튼</button>
            <button type="button" className="btn btn-sm">작은 버튼</button>
            <button type="button" className="btn" disabled>못 누름</button>
            <BusyButton className="btn btn-primary" data-demo="busy" busy={busy === "demo"} busyLabel="기다리는 중…"
              onClick={() => run("demo", () => wait(1500))}>눌러 보기(기다림)</BusyButton>
          </div>
          <div className="gallery-row">
            <button type="button" className="icon-btn" aria-label="보내기"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7" /></svg></button>
            <button type="button" className="icon-btn quiet" aria-label="더하기"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M12 6v12M6 12h12" /></svg></button>
            <a className="glass-btn" href="#g-btn" aria-label="유리 둥근 버튼"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="12" cy="8" r="4" /><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" /></svg></a>
            <a className="glass-pill" href="#g-btn"><span className="logo-dot">L</span><span className="pill-text">유리 알약 .glass-pill</span></a>
            <button type="button" className="fab gallery-fab" aria-label="추가">+</button>
          </div>
          <div className="btn-block-demo"><button type="button" className="btn btn-primary btn-block">꽉 찬 버튼 .btn-block</button></div>
        </div>
      </Group>

      <Group id="g-badge" title="뱃지, 알약, 칩, 태그">
        <div className="card">
          <div className="gallery-row">
            <span className="badge">기본</span><span className="badge badge-ok">완료</span><span className="badge badge-warn">곧 마감</span>
            <span className="badge badge-danger">지남</span><span className="badge badge-blue">새로</span><span className="badge badge-purple">바뀜</span>
            <span className="badge badge-accent">앱 색</span>
          </div>
          <div className="pills">
            <a className="pill pill-warn" href="#g-badge">할 일 3</a><a className="pill pill-blue" href="#g-badge">확인할 혜택 6</a>
            <a className="pill pill-ok" href="#g-badge">완료 12</a><a className="pill" href="#g-badge">질문 1</a>
          </div>
          <div className="chips" data-demo="chips">
            {["전체", "예식", "스드메", "신혼여행"].map((c) => (
              <button key={c} type="button" className="chip" aria-pressed={chip === c ? "true" : "false"} onClick={() => setChip(c)}>{c}</button>
            ))}
          </div>
          <div className="tags"><span className="tag">#청년</span><span className="tag">#서울</span><span className="tag">#주거</span></div>
        </div>
      </Group>

      <Group id="g-card" title="카드와 알림">
        <article className="card">
          <div className="card-head"><h3>카드 머리말</h3><span className="meta-text">오른쪽 글</span></div>
          <p className="card-why">카드 설명 .card-why. 한두 줄로 무엇인지 말해요.</p>
          <div className="actions"><button type="button" className="btn btn-primary">확인</button><button type="button" className="btn btn-quiet">나중에</button></div>
          <a className="card-link" href="#g-card"><span>더 보기</span><span aria-hidden="true">›</span></a>
        </article>
        <div className="glass gallery-box-plain"><strong>.glass</strong> 더 밝은 유리 판이에요.</div>
        <p className="notice">알림 .notice: 알아 두면 좋은 것.</p>
        <p className="notice notice-ok">잘 됐어요 .notice-ok</p>
        <p className="notice notice-danger">문제가 있어요 .notice-danger</p>
        <p className="banner">해야 할 일이 있어요 .banner</p>
        <p className="error">입력을 확인해 주세요 .error</p>
      </Group>

      <Group id="g-rows" title="목록">
        <div className="card">
          <ul className="rows">
            <li className="drow"><div className="drow-body"><span className="dchip due-late">2일 지남</span><span className="drow-text"><span className="drow-main">청첩장 주문</span><span className="drow-sub">💍 결혼 준비 · 12월 6일 (토)</span></span></div></li>
            <li className="drow"><div className="drow-body"><span className="dchip due-soon">D-2</span><span className="drow-text"><span className="drow-main">드레스 2차 피팅</span><span className="drow-sub">💍 결혼 준비 · 12월 10일 (수)</span></span><span className="drow-end badge badge-warn">곧</span></div></li>
            <li className="drow"><div className="drow-body"><span className="dchip">D-24</span><span className="drow-text"><span className="drow-main">본식 리허설</span><span className="drow-sub">1월 1일 (목)</span></span></div></li>
            <li className="drow"><div className="drow-body"><span className="dchip is-done">완료</span><span className="drow-text"><span className="drow-main">웨딩홀 계약</span><span className="drow-sub">11월 2일 (일)</span></span></div></li>
          </ul>
        </div>
        <div className="card">
          <ul className="list">
            <li className="list-row"><a href="#g-rows"><span className="list-main">목록 줄 .list-row</span><span className="list-sub">아랫줄 설명</span></a></li>
            <li className="list-row"><a href="#g-rows"><span className="list-main">두 번째 줄</span><span className="list-sub">누르면 들어가요</span></a></li>
          </ul>
        </div>
        <div className="card">
          <label className="set-row"><span className="set-row-icon" aria-hidden="true">🔔</span><span className="set-row-text"><span className="set-row-main">아침 알림</span><span className="set-row-sub">설정 줄 .set-row와 스위치</span></span><input type="checkbox" className="switch" defaultChecked /></label>
          <label className="set-row"><span className="set-row-icon" aria-hidden="true">🌙</span><span className="set-row-text"><span className="set-row-main">조용한 시간</span><span className="set-row-sub">밤 10시부터 아침 8시까지</span></span><input type="checkbox" className="switch" /></label>
        </div>
        <div className="card">
          <ul className="timeline">
            <li><span className="timeline-date">11월 2일</span><p className="timeline-head"><strong>웨딩홀 계약</strong></p><p className="meta-text">계약금 100만원</p></li>
            <li><span className="timeline-date">11월 20일</span><p className="timeline-head"><strong>스드메 계약</strong></p></li>
            <li><span className="timeline-date">12월 10일</span><p className="timeline-head"><strong>드레스 2차 피팅</strong></p></li>
          </ul>
          <ul className="plain"><li>점 목록 .plain</li><li>두 번째 줄</li></ul>
        </div>
      </Group>

      <Group id="g-num" title="숫자">
        <nav className="stat-tiles" aria-label="숫자 타일">
          <a className="stat stat-warn" href="#g-num"><strong>6</strong><span>확인할 혜택</span></a>
          <a className="stat stat-ok" href="#g-num"><strong>3</strong><span>쓰고 있는 혜택</span></a>
          <a className="stat stat-blue" href="#g-num"><strong>1</strong><span>기다리는 질문</span></a>
        </nav>
        <div className="widgets gallery-widgets">
          <a className="widget" href="#g-num"><span className="widget-icon" aria-hidden="true">💍</span><span><span className="widget-num">D-24</span><span className="widget-label">결혼식</span><span className="widget-sub">1월 1일 (목)</span></span></a>
          <a className="widget" href="#g-num" data-demo="ring-widget">
            <Kit tag="span" draw={(place) => place.replaceChildren(ui().ring(62))} />
            <span><span className="widget-label">준비 진행</span><span className="widget-sub">13개 중 8개</span></span>
          </a>
        </div>
        <div className="card">
          <p className="progress-line"><progress value={8} max={13}>8/13</progress>완료 8/13</p>
          <Kit className="gallery-bars" data-demo="bars" draw={(place) => ui().barChart(place, BARS, { format: (v: number) => `${v}만`, label: "항목별 예산" })} />
        </div>
      </Group>

      <Group id="g-input" title="입력">
        <form className="card" data-demo="form" onSubmit={(e) => e.preventDefault()}>
          <div className="field"><label className="label" htmlFor="ui-text">글</label><input type="text" id="ui-text" placeholder="예: 청첩장 주문" /></div>
          <div className="field"><label className="label" htmlFor="ui-money">금액 <span className="unit">(원)</span></label><input type="text" id="ui-money" inputMode="numeric" placeholder="0" /></div>
          <div className="field"><label className="label" htmlFor="ui-count">수량</label><input type="number" id="ui-count" defaultValue={2} min={0} max={20} data-stepper="" /></div>
          <div className="field"><label className="label" htmlFor="ui-date">날짜</label><input type="date" id="ui-date" /></div>
          <div className="field"><label className="label" htmlFor="ui-month">달</label><input type="month" id="ui-month" /></div>
          <div className="field"><label className="label" htmlFor="ui-time">시각</label><input type="time" id="ui-time" step={600} /></div>
          <div className="field"><label className="label" htmlFor="ui-select">고르기</label>
            <select id="ui-select" defaultValue=""><option value="">고르세요</option><option>예식</option><option>스드메</option><option>신혼여행</option><option>혼수</option></select></div>
          <div className="field"><label className="label" htmlFor="ui-multi">여러 개 고르기</label>
            <select id="ui-multi" multiple data-placeholder="여러 개 고를 수 있어요" defaultValue={[]}><option>서울</option><option>경기</option><option>인천</option><option>부산</option></select></div>
          <fieldset className="field"><legend>체크</legend>
            <div className="checks"><label className="check"><input type="checkbox" defaultChecked /><span>계약금</span></label><label className="check"><input type="checkbox" /><span>잔금</span></label></div></fieldset>
          <fieldset className="field"><legend>하나 고르기</legend>
            <div className="checks"><label className="check"><input type="radio" name="ui-radio" defaultChecked /><span>현금</span></label><label className="check"><input type="radio" name="ui-radio" /><span>카드</span></label></div></fieldset>
          <fieldset className="field"><legend>세그먼트</legend>
            <div className="segmented"><label><input type="radio" name="ui-seg" defaultChecked /><span>할 일</span></label><label><input type="radio" name="ui-seg" /><span>예산</span></label><label><input type="radio" name="ui-seg" /><span>하객</span></label></div></fieldset>
          <div className="field"><label className="label" htmlFor="ui-range">슬라이더 <span className="unit" data-demo="range-out">{range}</span></label>
            <input type="range" id="ui-range" defaultValue={40} min={0} max={100} onInput={(e) => setRange(e.currentTarget.value)} /></div>
          <div className="field"><label className="label" htmlFor="ui-search">검색</label><div className="lu-search"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="M16 16l4 4" /></svg><input type="search" id="ui-search" placeholder="찾기" /></div></div>
          <div className="field"><label className="label" htmlFor="ui-area">긴 글</label><textarea id="ui-area" rows={3} placeholder="메모" /></div>
          <div className="field"><label className="label" htmlFor="ui-native">브라우저 기본 날짜(data-native)</label><input type="date" id="ui-native" data-native="" /></div>
        </form>
      </Group>

      <Group id="g-tabs" title="탭">
        <div className="card">
          <div className="subtabs" role="tablist" data-demo="subtabs">
            {["할 일", "예산", "하객", "메모"].map((t) => (
              <button key={t} type="button" className={`subtab${tab === t ? " is-active" : ""}`} role="tab" aria-selected={tab === t ? "true" : "false"} onClick={() => setTab(t)}>
                {t}{t === "할 일" && <> <span className="count">5</span></>}
              </button>
            ))}
          </div>
        </div>
      </Group>

      <Group id="g-cal" title="달력"><Month /></Group>

      <Group id="g-layer" title="시트, 확인, 토스트, 고르기"><Layers wait={wait} /></Group>

      <Group id="g-state" title="비었을 때, 불러올 때, 접기">
        <div className="card">
          <div className="empty"><div className="empty-icon" aria-hidden="true">🗒️</div><h3>아직 기록이 없어요</h3><p>첫 기록을 넣어 보세요.</p><div className="actions"><button type="button" className="btn btn-primary">기록 넣기</button></div></div>
        </div>
        <div className="card" aria-label="불러오는 중">
          <span className="skeleton skeleton-title" /><span className="skeleton skeleton-line" /><span className="skeleton skeleton-line short" />
          <p className="meta-text"><span className="spinner" aria-hidden="true" /> 불러오는 중이에요</p>
        </div>
        <details className="accordion"><summary>접는 칸 .accordion</summary><div className="accordion-body"><p>펼치면 보이는 내용이에요.</p></div></details>
        <details className="fold"><summary>자세히 .fold</summary><p>접힌 설명이에요.</p></details>
      </Group>

      <Group id="g-react" title="life 화면의 React 부품">
        <div className="card">
          <p className="card-why">life의 화면(ui/*.page.tsx)이 쓰는 부품이에요. 앱 화면에는 없어요.</p>
          <div className="gallery-row">
            <Badge text="Badge ok" kind="ok" /><Badge text="Badge warn" kind="warn" /><Badge text="Badge danger" kind="danger" /><Badge text="Badge blue" kind="blue" />
          </div>
          <div className="gallery-row">
            <BusyButton className="btn" busy={busy === "react"} busyLabel="BusyButton…" onClick={() => run("react", () => wait(1500))}>BusyButton</BusyButton>
            <button type="button" className="btn btn-quiet" onClick={() => setReactError(reactError ? "" : "ErrorLine: 할 말이 있을 때만 보여요.")}>ErrorLine 켜고 끄기</button>
          </div>
          <ErrorLine text={reactError} />
        </div>
      </Group>
    </>
  );
}

definePage("ui", Gallery, { live: false });
