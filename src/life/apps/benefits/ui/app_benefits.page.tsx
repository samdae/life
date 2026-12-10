/* 관련 혜택 of a built app (/apps/{id}/benefits): benefits judged 해당 or 불확실 that share the app's words. */
import { Badge } from "../../../core/web/ui/badge";
import { definePage, has } from "../../../core/web/ui/page";

function AppBenefits({ data }: { data: any }) {
  const app = data.app;
  return (
    <>
      <header className="page-head">
        <p className="sub"><a href={`/apps/${app.id}`}>{app.icon} {app.name}</a></p>
        <h1>관련 혜택</h1>
        <p className="sub">판정에서 해당하거나 확실하지 않은 혜택 중 이 앱과 관련된 것이에요{has(data.words) ? ` (찾은 말: ${data.words.join(", ")})` : ""}.</p>
      </header>
      {!has(data.rows) && (
        <section className="empty">
          <h2>아직 없어요</h2>
          {data.profile_empty ? <p>먼저 채팅에서 내 상황을 말해 주면 받을 수 있는 혜택을 찾아요.</p>
            : <p>매일 실행이 새 혜택을 판정하면 여기에 모여요. 이 앱의 일이 내 상황에 들어가 있는지 프로필(예정된 일)을 확인해 보세요.</p>}
          <a className="btn" href="/profile">프로필 보기</a>
        </section>
      )}
      {data.rows.map((r: any) => (
        <article key={r.item.id} className="card" data-key={`benefit-${r.item.id}`}>
          <h2 className="card-title"><a href={`/items/${r.item.id}`}>{r.item.title}</a></h2>
          <div className="meta">
            <Badge text={r.verdict} kind={r.verdict === "해당" ? "green" : "warn"} />
            {r.state === "using" ? <Badge text="쓰는 중" kind="green" /> : r.state === "done" ? <Badge text="했어요" kind="gray" /> : null}
          </div>
          {r.headline ? <p>{r.headline}</p> : r.item.summary ? <p>{r.item.summary}</p> : null}
        </article>
      ))}
    </>
  );
}

definePage("app_benefits", AppBenefits);
