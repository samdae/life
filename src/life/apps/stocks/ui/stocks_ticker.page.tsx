/* 티커 (/stocks/ticker): the box for a ticker and the trends asked for. Stocks are suggested as the
   name is typed; before a trend is asked for, the page asks whether the stock is the one meant (and
   says it takes about 3 minutes). The trends being made are polled (wait.ts), so the page is not live.
   The server's data: routes.stocks_ticker. */
import { useEffect, useRef, useState } from "react";
import { kdatetime } from "../../../core/web/ui/fmt";
import { api, confirm, go } from "../../../core/web/ui/life";
import { Badge } from "../../../core/web/ui/badge";
import { BusyButton, definePage, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { useWaiting } from "../../../core/web/ui/wait";
import { MoodBadge, StocksFrame, useTrendDelete, waiting } from "./parts";

const TYPING_MS = 220; /* a word is looked up this long after the last key */
const BLUR_MS = 150; /* the list stays this long after the box loses the focus, so a tap on it lands */
const WAIT = "최근 30일 SNS·뉴스와 관련 컬럼을 모아 정리하는 데 3분쯤 걸려요.\n확인을 누르면 시작하고, 취소하면 찾지 않아요.";

type Stock = { code: string; name: string; market?: string };

const label = (s: Stock) => `${s.name} (${s.code}${s.market ? ` · ${s.market}` : ""})`;

async function suggestions(text: string): Promise<Stock[]> {
  try {
    const got = await api("GET", "/api/stocks/suggest?q=" + encodeURIComponent(text));
    return got.items || [];
  } catch (e) {
    return [];
  }
}

function TrendForm() {
  const [text, setText] = useState("");
  const [items, setItems] = useState<Stock[]>([]);
  const [active, setActive] = useState(-1);
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  const mine = useRef({ picked: null as Stock | null, typed: "", asked: 0, timer: 0 as any, blur: 0 as any, gone: false });
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => () => {
    mine.current.gone = true;
    clearTimeout(mine.current.timer);
    clearTimeout(mine.current.blur);
  }, []);
  useEffect(() => {
    const li = active >= 0 && list.current ? list.current.children[active] : null;
    if (li) li.scrollIntoView({ block: "nearest" });
  }, [active]);

  function close() {
    mine.current.asked++; /* a word on its way is not shown */
    setItems([]);
    setActive(-1);
  }

  function choose(item: Stock) {
    mine.current.picked = item;
    mine.current.typed = item.name;
    setText(item.name);
    close();
  }

  function typed(value: string) {
    const m = mine.current;
    setText(value);
    m.typed = value.trim();
    if (m.picked && m.typed !== m.picked.name) m.picked = null;
    clearTimeout(m.timer);
    if (!m.typed) {
      close();
      return;
    }
    const word = m.typed;
    m.timer = setTimeout(async () => {
      const ask = ++m.asked;
      const found = await suggestions(word);
      if (m.gone || ask !== m.asked || m.typed !== word) return; /* a newer word is on its way */
      setItems(found);
      setActive(-1);
    }, TYPING_MS);
  }

  function keys(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!items.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((active + 1) % items.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive(active <= 0 ? items.length - 1 : active - 1);
    } else if (e.key === "Enter" && active >= 0) {
      e.preventDefault();
      choose(items[active]);
    } else if (e.key === "Escape") {
      close();
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const m = mine.current;
    clearTimeout(m.timer);
    close();
    const query = text.trim();
    setError("");
    if (!query) {
      setError("종목 이름이나 티커를 입력해 주세요.");
      return;
    }
    let stock = m.picked && m.picked.name === query ? m.picked : null;
    if (!stock) {
      const found = await suggestions(query);
      if (m.gone) return;
      const low = query.toLowerCase();
      stock = found.find((x) => x.name.toLowerCase() === low || x.code.toLowerCase() === low) || found[0] || null;
    }
    const ok = await confirm(
      stock ? `${label(stock)}\n\n${WAIT}` : `‘${query}’에 맞는 종목을 찾지 못했어요. 적은 그대로 찾아볼게요.\n\n${WAIT}`,
      { title: stock ? "이 종목이 맞아요?" : "이대로 찾을까요?", ok: "확인", cancel: "취소" });
    if (!ok || m.gone) return;
    const body = stock ? { query, code: stock.code, name: stock.name } : { query };
    let made: any = null;
    await run("send", async () => {
      try {
        made = await api("POST", "/api/stocks/trends", body);
      } catch (err) {
        setError(messageOf(err));
      }
    });
    if (made && !m.gone) go(made.url); /* once the button is free again */
  }

  return (
    <form className="card" data-trend-form="" autoComplete="off" onSubmit={submit}>
      <label className="label" htmlFor="trend-q">종목 이름이나 티커</label>
      <div className="stocks-row">
        <input ref={input} id="trend-q" type="search" name="query" maxLength={40} required placeholder="예: 삼성전자, 엔비디아, NVDA"
          autoComplete="off" role="combobox" aria-autocomplete="list" aria-expanded={items.length ? "true" : "false"} aria-controls="trend-suggest"
          aria-activedescendant={active >= 0 ? `trend-suggest-${active}` : undefined}
          value={text} onChange={(e) => typed(e.target.value)} onKeyDown={keys}
          onBlur={() => { clearTimeout(mine.current.blur); mine.current.blur = setTimeout(() => { if (!mine.current.gone) close(); }, BLUR_MS); }} />
        <BusyButton type="submit" className="btn btn-primary" busy={busy === "send"} busyLabel="보내는 중…">동향 찾기</BusyButton>
      </div>
      <ul ref={list} className="stocks-suggest" id="trend-suggest" role="listbox" aria-label="추천 종목" data-suggest="" hidden={!items.length}>
        {items.map((item, i) => (
          <li key={`${item.code}-${i}`} id={`trend-suggest-${i}`} role="option" aria-selected={i === active ? "true" : "false"}
            onMouseDown={(e) => e.preventDefault() /* keep the focus in the box */}
            onClick={() => { choose(item); input.current?.focus(); }}>
            <span className="stocks-suggest-name">{item.name}</span>
            <span className="stocks-suggest-meta">{item.code}{item.market ? ` · ${item.market}` : ""}</span>
          </li>
        ))}
      </ul>
      <p className="hint">한글·영문 이름을 치면 종목을 골라 드려요. 사고팔 때를 알려 주지는 않아요.</p>
      <ErrorLine text={error} />
    </form>
  );
}

function Ticker({ data }: { data: any }) {
  const trends: any[] = data.trends;
  const del = useTrendDelete();
  useWaiting(trends.filter(waiting).map((t) => ({ key: String(t.id), url: `/api/stocks/trends/${encodeURIComponent(t.id)}` })));
  return (
    <StocksFrame frame={data.frame}>
      <header className="page-head">
        <h1>티커 동향</h1>
        <p className="sub">최근 30일 SNS·뉴스와 관련 컬럼 5개를 모아 동향을 정리해요. 3분쯤 걸려요.</p>
      </header>

      <TrendForm />

      <section className="section" aria-labelledby="past">
        <h2 id="past">찾아본 종목</h2>
        {!has(trends) ? <div className="empty"><p>아직 찾아본 종목이 없어요.</p></div> : (
          <>
            <div className="card stocks-listcard"><ul className="list">
              {trends.map((t) => {
                const name = t.name || t.query;
                return (
                  <li key={t.id} className="list-row stocks-trend-row" data-key={`trend-${t.id}`} data-trend="" data-trend-id={t.id} data-status={t.status}>
                    <a href={`/stocks/ticker/${t.id}`}>
                      <span className="list-main">{name}{t.symbol && <> <span className="meta-text">{t.symbol}</span></>}
                        {" "}{t.status === "done" && t.result ? <MoodBadge mood={t.result.mood} />
                          : t.status === "error" ? <Badge text="실패" kind="danger" />
                          : waiting(t) ? <Badge text="정리 중" kind="blue" /> : null}</span>
                      <span className="list-sub">{t.status === "done" && t.result ? `${t.result.headline} · ` : ""}{kdatetime(t.created_at)}</span>
                    </a>
                    <BusyButton className="btn btn-quiet btn-sm" busy={del.busy === `delete-${t.id}`} busyLabel="지우는 중…"
                      data-trend-delete={t.id} data-trend-name={name} aria-label={`${name} 지우기`} onClick={() => del.remove(t)}>지우기</BusyButton>
                  </li>
                );
              })}
            </ul></div>
            <p className="error" role="alert" data-trend-delete-error="" hidden={!del.error}>{del.error}</p>
          </>
        )}
      </section>
    </StocksFrame>
  );
}

definePage("stocks_ticker", Ticker, { live: false });
