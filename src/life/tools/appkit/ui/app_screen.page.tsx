/* An app's own screen (/apps/<id>): the bar, then the screen in a sandboxed frame whose window.life
   calls are answered from the server (frames.tsx AppFrame). An error the screen reports shows under it
   with 기본 화면으로 보기 and 채팅으로 고치기 (which takes the screen's first error with it). A redraw
   keeps the frame as it is; it loads again only when the screen or the spec changed (`version`). */
import { useEffect, useState } from "react";
import { definePage } from "../../../core/web/ui/page";
import { AppBar, usePanels } from "./appbar";
import { AppFrame } from "./frames";

function AppScreen({ data }: { data: any }) {
  const panels = usePanels();
  const app = data.bar.app;
  const [error, setError] = useState<{ now: string; first: string | null }>({ now: "", first: null });
  useEffect(() => setError({ now: "", first: null }), [data.version]); /* another screen: what was said was about the one before */
  const fix = data.bar.fix_say + (error.first !== null ? `화면 오류 "${error.first.slice(0, 120)}" 고쳐줘` : "");
  return (
    <>
      <AppBar bar={data.bar} panels={panels} />
      <AppFrame className="app-frame" appId={app.id} version={data.version} src={`/apps/${app.id}/frame`} sandbox={data.sandbox}
        title={app.name} onError={(m: string) => setError((e) => ({ now: m || "알 수 없는 오류", first: e.first ?? (m || "") }))} />
      <div className="frame-error" role="alert" data-frame-error="" hidden={!error.now}>
        <p>화면에서 오류가 났어요: <span data-frame-error-text="">{error.now}</span></p>
        <p><a href={`/apps/${app.id}?view=basic`}>기본 화면으로 보기</a> · <a href={`/chat?say=${encodeURIComponent(fix)}`} data-fix-link="">채팅으로 고치기</a></p>
      </div>
    </>
  );
}

definePage("app_screen", AppScreen);
