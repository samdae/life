/* 설정 > 내 정보: how far the profile is, and the way to it. */
import { defineSection } from "../../../core/web/ui/sections";

function Me({ data }: { data: any }) {
  const share = data.share;
  return (
    <section className="card" id="me" aria-labelledby="h-me">
      <h2 id="h-me">내 정보</h2>
      <p className="card-why">모든 앱이 함께 쓰는 나에 대한 정보예요. 혜택 판정과 브리핑이 여기에 기대고, 앱을 마무리하면 바뀐 값을 제안해요.</p>
      <ul className="list">
        <li className="list-row"><a href="/profile"><span className="list-main">프로필</span><span className="list-sub">
          {data.profile_filled ? `${data.profile_total}개 중 ${data.profile_filled}개 채움` : "아직 비어 있어요"} · 내 정보 {share.percent}% · {share.enough ? "혜택을 찾고 있어요" : `${data.least_percent}%부터 혜택을 찾아요 (${share.needed}개 더)`}
        </span></a></li>
      </ul>
    </section>
  );
}

defineSection("settings", "me", Me);
