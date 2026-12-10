/* 컬럼인사이트 (/stocks): GANT's column viewer (#/columns, Columns.svelte + ColumnArchive.svelte) in
   life's theme, the same parts in the same places: 데일리 (one day's columns, then the archive's latest
   five) or 보관함 (searched by meaning or by tag, 20 a page). The server's data: routes.stocks_columns. */
import { groupInt, kdate } from "../../../core/web/ui/fmt";
import { definePage, has } from "../../../core/web/ui/page";
import { Icon, StocksFrame } from "./parts";

const BASIS: Record<string, string> = { summary: "보관 요약", excerpt: "원문 발췌", title: "글 제목" };
const trim = (s: any) => String(s || "").trim();

function Daily({ data, href }: { data: any; href: (id: string) => string }) {
  const daily = data.daily;
  if (!has(daily && daily.posts)) {
    return <p className="col-state">이 날짜에 발행된 컬럼이 없어요. <a href="/stocks">최근 발행일로</a></p>;
  }
  return (
    <section className="card col-edition" aria-label="데일리 컬럼">
      <header className="col-issue">
        <span><Icon name="columns" size={17} /> {data.day ? "발행 컬럼" : "최근 발행"}</span>
        <time dateTime={daily.day}>{kdate(daily.posts[0].published_at)} · {daily.total}편</time>
      </header>
      {daily.posts.map((p: any, i: number) => {
        const summary = trim(p.summary);
        return (
          <article key={p.post_id} className={`col-article${i === 0 ? " is-lead" : ""}`} data-key={`daily-${p.post_id}`}>
            <h2><a href={href(p.post_id)}>{p.title}</a></h2>
            {summary && summary !== trim(p.takeaway) && summary !== trim(p.watch) && <p className="col-digest"><b>글 요약</b> {summary}</p>}
            {p.takeaway ? (
              <>
                <div className="col-interp">
                  <div><h3>GANT 해석</h3><p>{p.takeaway}</p></div>
                  {p.watch && <div><h3>다음에 확인할 점</h3><p>{p.watch}</p></div>}
                </div>
                {BASIS[p.basis] && <p className="col-meta">{BASIS[p.basis]}를 바탕으로 작성한 해석</p>}
              </>
            ) : <p className="col-meta">저장된 코멘트를 기다리고 있어요.</p>}
            <a className="col-read" href={href(p.post_id)}>글 읽기 <Icon name="arrow" /></a>
          </article>
        );
      })}
    </section>
  );
}

function Archive({ data, href }: { data: any; href: (id: string) => string }) {
  const { found, archive, q, tag, page, pages } = data;
  const posts = found ? found.posts : [];
  return (
    <section className="col-archive" aria-label="컬럼 보관함">
      <header className="col-archive-head">
        <h2>{!archive ? "컬럼 보관함" : tag ? `${data.tag_label || tag} 컬럼` : q ? "검색 결과" : "전체 컬럼"}</h2>
        {found && <span className="col-meta">{groupInt(found.total || 0)}편</span>}
      </header>
      {tag && <a className="col-remove-tag" href={`/stocks?view=archive${q ? `&q=${encodeURIComponent(q)}` : ""}`}>태그 필터 해제 <Icon name="close" size={14} /></a>}
      <form className="col-search" role="search" method="get" action="/stocks">
        <Icon name="search" size={20} />
        <input type="hidden" name="view" value="archive" />
        {tag && <input type="hidden" name="tag" value={tag} />}
        <input key={`${tag} ${q}`} name="q" defaultValue={q} type="search" maxLength={160} aria-label="컬럼 검색" autoComplete="off"
          placeholder={tag ? "이 태그의 글에서 검색" : "주제나 종목으로 검색"} />
        <button type="submit">검색</button>
      </form>
      {has(posts) ? (
        <ul className="card col-entries">
          {posts.map((p: any) => (
            <li key={p.post_id} data-key={`column-${p.post_id}`}><a href={href(p.post_id)}>
              <time dateTime={p.published_at}>{kdate(p.published_at)}</time>
              <strong>{p.title}{q && has(p.channels) && <small>{p.channels.join(" · ")}</small>}</strong>
              <Icon name="chevron" size={17} />
            </a></li>
          ))}
        </ul>
      ) : q ? (
        <p className="col-state">‘{q}’에 해당하는 컬럼이 없어요. <a href={`/stocks?view=archive${tag ? `&tag=${encodeURIComponent(tag)}` : ""}`}>{tag ? "이 태그의 모든 컬럼" : "전체 컬럼"}</a></p>
      ) : archive && page > 1 ? (
        <p className="col-state">이 페이지에 컬럼이 없어요. <a href={`${data.page_base}1`}>첫 페이지</a></p>
      ) : tag ? (
        <p className="col-state">이 태그로 분류된 컬럼이 없어요.</p>
      ) : archive ? (
        <p className="col-state">공개된 컬럼이 없어요.</p>
      ) : null}
      {found && !archive && (found.total || 0) > posts.length ? (
        <a className="col-archive-link" href="/stocks?view=archive">보관함 전체 열기 <Icon name="arrow" /></a>
      ) : found && archive && pages > 1 ? (
        <nav className="col-pagination" aria-label="보관함 페이지">
          {page > 1 && <a rel="prev" href={`${data.page_base}${page - 1}`}>이전</a>}
          <span>{page} / {pages}</span>
          {page < pages && <a rel="next" href={`${data.page_base}${page + 1}`}>다음</a>}
        </nav>
      ) : null}
    </section>
  );
}

function Columns({ data }: { data: any }) {
  const href = (id: string) => `/stocks/columns/${id}?back=${data.here_q}`;
  return (
    <StocksFrame frame={data.frame}>
      <div className="col-page">
        <header className="col-heading">
          <h1>컬럼인사이트</h1>
          <nav className="col-switch" aria-label="컬럼인사이트 보기">
            <a href="/stocks" aria-current={!data.archive ? "page" : undefined}>데일리</a>
            <a href="/stocks?view=archive" aria-current={data.archive ? "page" : undefined}>보관함</a>
          </nav>
        </header>
        {data.error ? <p className="error-box" role="alert">{data.error}</p> : (
          <>
            {!data.archive && <Daily data={data} href={href} />}
            <Archive data={data} href={href} />
          </>
        )}
      </div>
    </StocksFrame>
  );
}

definePage("stocks_columns", Columns);
