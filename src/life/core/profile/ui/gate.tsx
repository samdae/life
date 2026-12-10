/* The notice that asks for the profile first (the home, the briefing, 정부 혜택): benefits are looked
   for only once the profile is filled past a share (core/profile/view.share_of). */
export function ProfileGate({ empty, share }: { empty: boolean; share: any }) {
  if (!(empty || (share && !share.enough))) return null;
  return (
    <div className="notice">
      {empty ? (
        <p><strong>먼저 내 정보를 채워 주세요.</strong> 혜택 판정과 브리핑이 여기에 기대요. 내 정보를 {share ? share.least_percent : 30}% 넘게 채우면 받을 수 있는 혜택을 찾기 시작해요.</p>
      ) : (
        <p><strong>내 정보를 {share.least_percent}% 넘게 채우면 혜택을 찾기 시작해요.</strong> 지금 {share.percent}%예요. {share.needed}개만 더 채우면 돼요.</p>
      )}
      <a className="btn btn-primary" href="/profile">내 정보 채우기</a>
    </div>
  );
}
