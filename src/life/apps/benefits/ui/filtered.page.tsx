/* 걸러낸 것 (/filtered): what was judged not to apply, with why, folded by category; then what the
   briefing leaves out although it applies (not settled yet, the application period over). */
import { kdatetime } from "../../../core/web/ui/fmt";
import { Framed } from "../../../core/web/ui/frame";
import { definePage, has } from "../../../core/web/ui/page";

function Filtered({ data }: { data: any }) {
  return (
    <Framed frame={data.frame} plain={(body) => body}>
      <header className="page-head">
        <h1>걸러낸 것</h1>
        <p className="sub">나에게 해당하지 않는다고 본 항목과 그 이유예요. 분야별로 접어 뒀어요. 잘못 걸렀다면 프로필을 고쳐 주세요. <a href="/settings">설정으로</a></p>
      </header>
      {has(data.groups) ? (
        <>
          <p className="note">모두 {data.total}건</p>
          {data.groups.map((g: any) => (
            <details key={g.name} className="group">
              <summary>{g.name} <span className="count">{g.rows.length + g.more}</span></summary>
              <div className="group-body">
                {g.rows.map((r: any) => (
                  <article key={r.item.id} className="list-card" data-key={`benefit-${r.item.id}`}>
                    <h2 className="card-title"><a href={`/items/${r.item.id}`}>{r.item.title}</a></h2>
                    <p className="card-why prewrap">{r.match.why}</p>
                    <p className="meta-text">{kdatetime(r.match.created_at)}에 판단</p>
                  </article>
                ))}
                {g.more > 0 && <p className="note">오래된 {g.more}건은 줄였어요.</p>}
              </div>
            </details>
          ))}
        </>
      ) : (
        <section className="empty">
          <h2>걸러낸 항목이 아직 없어요</h2>
          <p>판정이 끝나면 해당하지 않는 항목이 이유와 함께 여기에 모여요.</p>
        </section>
      )}
      {has(data.left_out) && (
        <section className="section" id="left-out" aria-labelledby="left-out-head">
          <h2 id="left-out-head">브리핑에서 뺀 것</h2>
          <p className="hint">해당은 되지만 내용이 아직 확정되지 않았거나 신청 기한이 지난 것이에요. 자료가 바뀌면 다시 판정해서 브리핑으로 돌아와요.</p>
          {data.left_out.map((g: any) => (
            <details key={g.reason} className="group">
              <summary>{g.reason} <span className="count">{g.rows.length}</span></summary>
              <div className="group-body">
                {g.rows.map((r: any) => (
                  <article key={r.item.id} className="list-card" data-key={`benefit-${r.item.id}`}>
                    <h3 className="card-title"><a href={`/items/${r.item.id}`}>{r.item.title}</a></h3>
                    {r.headline && <p className="card-why">{r.headline}</p>}
                    {r.period && <p className="meta-text">신청기한: {r.period}</p>}
                  </article>
                ))}
              </div>
            </details>
          ))}
        </section>
      )}
    </Framed>
  );
}

definePage("filtered", Filtered);
