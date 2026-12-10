/* One column (/stocks/columns/<id>): GANT's column page (#/columns/<id>, ColumnDetail.svelte) in
   life's theme: the head with tags, the series' contents, the tabs GANT 해석 / 본문 / 함께 읽기, then
   where it comes from. Links to other columns go back to the same list (back_qs) and open on the same
   tab. The server's data: routes.stocks_column. */
import { kdate, kstamp, safeUrl } from "../../../core/web/ui/fmt";
import { definePage, has } from "../../../core/web/ui/page";
import { Icon, StocksFrame } from "./parts";

const BASIS: Record<string, string> = { full_text: "원문 본문", summary: "보관 요약", excerpt: "원문 발췌", title: "글 제목" };

/* 'https://creativecommons.org/licenses/by-nc-nd/2.0/kr/' → 'BY-NC-ND 2.0 KR' */
function license(url: string): string {
  return (url.replace(/\/+$/, "").split("/licenses/").pop() || "").split("/").join(" ").toUpperCase();
}

function Comment({ data, href }: { data: any; href: (id: string, tab?: string) => string }) {
  const c = data.c;
  const m = c.comment || {};
  return (
    <>
      {data.digest && <><h2>에이전트 요약</h2><p className="col-digest-block">{data.digest}</p></>}
      <h2>GANT 해석</h2>
      {c.comment ? (
        <>
          <p>{m.takeaway}</p>
          {m.watch && <><h3>다음에 확인할 점</h3><p>{m.watch}</p></>}
          {has(data.consulted) && (
            <>
              <h3>해석에 참고한 컬럼</h3>
              <ul className="col-consulted">{data.consulted.map((o: any) => <li key={o.post_id}><a href={href(o.post_id)}>{o.title}</a></li>)}</ul>
            </>
          )}
          <footer className="col-meta col-meta-line">
            {BASIS[m.basis] && <span>해석 근거 · {BASIS[m.basis]}</span>}
            {m.generated_at && <span><time dateTime={m.generated_at}>{kstamp(m.generated_at)} KST</time> 작성</span>}
          </footer>
        </>
      ) : <p className="col-state">이 글에는 아직 저장된 코멘트가 없어요.</p>}
    </>
  );
}

function Related({ data, href }: { data: any; href: (id: string, tab?: string) => string }) {
  if (!has(data.groups)) return <><h2>함께 읽을 컬럼</h2><p className="col-state">이 글과 연결된 컬럼이 없어요.</p></>;
  return (
    <>
      {data.groups.map((g: any) => (
        <section key={g.title} className="col-relation-group"><h2>{g.title}</h2>
          <ul className="col-relations">
            {g.posts.map((r: any, i: number) => {
              const v = r.verification;
              return (
                <li key={`${r.post_id}-${i}`}>
                  {v ? (
                    <>
                      <div className="col-meta">GANT 분석 · {v.kind}{r.kind !== "질문 검증" ? ` · ${r.kind}` : ""}</div>
                      {v.insight && <p className="col-relation-insight"><strong>{v.insight}</strong></p>}
                      <p className="col-relation-analysis">{v.reason}</p>
                    </>
                  ) : <div className="col-meta">{r.kind}</div>}
                  <a className="col-relation-source" href={href(r.post_id)}><span>{r.title}</span><Icon name="chevron" size={15} /></a>
                  <time className="col-meta" dateTime={r.published_at}>{kdate(r.published_at)} 발행</time>
                  {v ? (
                    <details className="col-relation-question">
                      <summary>{v.direction === "outgoing" ? "이 글에서 출발한 질문" : "후속 글에서 출발한 질문"}</summary>
                      <p>{v.question}</p>
                    </details>
                  ) : r.kind === "근거 비교" ? <p className="col-relation-analysis">{r.reason}</p> : null}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </>
  );
}

function Body({ data }: { data: any }) {
  const c = data.c;
  const m = c.comment || {};
  return (
    <>
      <h2>{data.body_label}</h2>
      {has(data.paragraphs) ? data.paragraphs.map((p: string, i: number) => <p key={i} className="col-article-text">{p}</p>)
        : c.summary_ko ? <p>{c.summary_ko}</p>
        : c.preview ? <blockquote>{c.preview}</blockquote>
        : m.summary ? <p>{m.summary}</p>
        : <p className="col-state">지금 공개된 본문과 요약이 없어요.</p>}
    </>
  );
}

function Column({ data }: { data: any }) {
  const c = data.c;
  const tab = data.read_tab;
  const href = (id: string, other = "comment") => `/stocks/columns/${id}?${data.back_qs}${other !== "comment" ? `&tab=${other}` : ""}`;
  const tabs: [string, string][] = [["comment", "GANT 해석"], ["body", data.body_label], ["related", "함께 읽기"]];
  return (
    <StocksFrame frame={data.frame}>
      <div className="col-page col-reader">
        <a className="col-back" href={data.frame.back}><Icon name="back" />{data.back_label}</a>

        <header className="col-reader-head">
          <h1>{c.title}</h1>
          <p className="col-meta col-meta-line">
            <a href={`/stocks?day=${(c.published_at || "").slice(0, 10)}`}><time dateTime={c.published_at}>{kstamp(c.published_at)} KST 발행</time></a>
            {c.category && <span>{c.category}</span>}
          </p>
          {has(c.tags) && (
            <ul className="col-topics" aria-label="이 글의 핵심 태그">
              {c.tags.map((t: any) => (
                <li key={t.key}>{t.count === 1 ? <span>#{t.label} <small>1편</small></span> : (
                  <a href={`/stocks?view=archive&tag=${encodeURIComponent(t.key)}`} aria-label={`${t.label} 태그의 컬럼 보기`}>#{t.label}{t.count ? <> <small>{t.count}편</small></> : null}</a>
                )}</li>
              ))}
            </ul>
          )}
        </header>

        {c.series.map((s: any, si: number) => {
          const current = s.entries.find((e: any) => e.post_id === c.post_id);
          return (
            <details key={si} className="col-series">
              <summary>
                <span className="col-bookmark" aria-hidden="true"><Icon name="columns" /></span>
                <span className="col-series-heading">
                  <strong>연재 목차</strong>
                  <span className="col-series-context">{s.title}{current && <><span aria-hidden="true"> · </span><span className="col-current">현재 {current.label}</span></>}</span>
                </span>
                <span className="col-series-action"><span className="col-show">전체 {s.entries.length}편 보기</span><span className="col-hide">목차 접기</span><Icon name="chevron" size={15} /></span>
              </summary>
              <ol aria-label={`${s.title} 연재 목차`}>
                {s.entries.map((e: any) => (
                  <li key={e.post_id}><a href={href(e.post_id, tab)} aria-current={e.post_id === c.post_id ? "page" : undefined}>
                    <span className="col-chapter">{e.label}</span>
                    <span className="col-entry"><span>{e.title}</span>
                      <small><time dateTime={e.published_at}>{kdate(e.published_at)}</time>{e.post_id === c.post_id && <span className="col-current">현재 글</span>}</small></span>
                  </a></li>
                ))}
              </ol>
            </details>
          );
        })}

        <nav className="col-reader-nav" aria-label="글 읽기">
          {tabs.map(([key, label]) => (
            <a key={key} href={href(c.post_id, key)} aria-current={tab === key ? "page" : undefined}>{label}{key === "related" && data.related_count ? <small>{data.related_count}</small> : null}</a>
          ))}
        </nav>

        <div className="col-reader-layout">
          <section className="card col-paper" aria-label={tab === "comment" ? "GANT 해석" : tab === "related" ? "함께 읽기" : data.body_label}>
            {tab === "comment" ? <Comment data={data} href={href} /> : tab === "related" ? <Related data={data} href={href} /> : <Body data={data} />}
          </section>

          <aside className="col-aside" aria-label="컬럼 출처">
            <details><summary>출처와 이용 정보</summary>
              <dl>
                <dt>글쓴이</dt><dd>{c.author || "메르"}</dd>
                <dt>원문 발행</dt><dd>{kstamp(c.published_at)} KST</dd>
                <dt>출처</dt><dd>{c.url ? <a href={safeUrl(c.url)} target="_blank" rel="noopener noreferrer">네이버 블로그 원문</a> : "네이버 블로그"}</dd>
                {c.license_url && <><dt>원문 이용허락</dt><dd><a href={safeUrl(c.license_url)} target="_blank" rel="noopener noreferrer">CC {license(c.license_url)}</a></dd></>}
              </dl>
            </details>
          </aside>
        </div>
      </div>
    </StocksFrame>
  );
}

definePage("stocks_column", Column);
