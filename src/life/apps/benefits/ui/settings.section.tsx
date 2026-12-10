/* 설정 > 최근 실행 (the daily job's last runs) and 설정 > 참고로만 보는 종류 (the kinds folded away). */
import { useState } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { kdatetime } from "../../../core/web/ui/fmt";
import { api, refresh } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { defineSection } from "../../../core/web/ui/sections";

const RUN_TONE: Record<string, string> = { ok: "ok", running: "blue", partial: "warn" };

function Runs({ data }: { data: any }) {
  return (
    <section className="card" id="runs" aria-labelledby="h-runs">
      <h2 id="h-runs">최근 실행</h2>
      <p className="card-why">평일 새벽 3시에 새 자료를 모아 읽고, 5시에 혜택을 판정해요(PC가 꺼져 있었으면 켤 때). 판정은 이때만 해서 낮에는 채팅이 기다리지 않아요. 아침 알림은 8시에 가요. {data.running && "지금 실행 중이에요."}</p>
      {has(data.runs) ? (
        <ul className="plain runs">
          {data.runs.map((r: any) => (
            <li key={r.id} data-key={`run-${r.id}`}>
              <span>{r.job_label}</span>
              {" "}<Badge text={r.status_label} kind={RUN_TONE[r.status] || "danger"} />{" "}
              <span className="meta-text">{kdatetime(r.started_at)}</span>
              {r.error && <p className="error-text prewrap">{r.error}</p>}
              {has(r.stats) && <details><summary>자세히</summary><pre className="stats">{r.stats_text}</pre></details>}
            </li>
          ))}
        </ul>
      ) : <p className="card-why">아직 실행 기록이 없어요.</p>}
    </section>
  );
}

function Kinds({ data }: { data: any }) {
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  async function show(kind: string) {
    setError("");
    let ok = false;
    await run(kind, async () => {
      try {
        await api("POST", `/api/kinds/${encodeURIComponent(kind)}`, { hidden: false });
        ok = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (ok) refresh();
  }
  return (
    <section className="card" aria-labelledby="h-kinds" data-state-panel="">
      <h2 id="h-kinds">참고로만 보는 종류</h2>
      {has(data.hidden_kinds) ? (
        <>
          <p className="card-why">이 종류는 브리핑 맨 아래 ‘참고’에 접혀 있어요.</p>
          <div className="actions">
            {data.hidden_kinds.map(([k, label]: [string, string]) => (
              <BusyButton key={k} className="btn" data-kind-hide={k} data-hidden="0" data-key={`kind-${k}`} busy={busy === k} onClick={() => show(k)}>{label} 다시 보기</BusyButton>
            ))}
          </div>
        </>
      ) : <p className="card-why">없어요. 항목 화면에서 ‘이런 종류는 참고로만’을 누르면 여기에 생겨요.</p>}
      <ErrorLine text={error} />
    </section>
  );
}

defineSection("settings", "runs", Runs);
defineSection("settings", "kinds", Kinds);
