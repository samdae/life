/* 설정 > 첫 화면: which page opens first, the home or the briefing. */
import { useState } from "react";
import { api, toast } from "../../../core/web/ui/life";
import { ErrorLine, messageOf } from "../../../core/web/ui/page";
import { defineSection, useChoice } from "../../../core/web/ui/sections";

function HomeScreen({ data }: { data: any }) {
  const [screen, setScreen] = useChoice<string>(data.home_screen);
  const [error, setError] = useState("");
  async function choose(value: string) {
    setScreen(value);
    setError("");
    try {
      await api("POST", "/api/prefs/home", { value });
      toast(value === "briefing" ? "이제 브리핑이 먼저 열려요." : "이제 홈이 먼저 열려요.");
    } catch (e) {
      setError(messageOf(e));
    }
  }
  return (
    <section className="card" id="home" aria-labelledby="h-home" data-home-panel="">
      <h2 id="h-home">첫 화면</h2>
      <p className="card-why">앱을 열면 처음 보이는 화면이에요. 아침 알림을 누르면 어느 쪽이든 브리핑이 열려요.</p>
      <fieldset>
        <legend className="sr-only">첫 화면</legend>
        <div className="segmented">
          {[["apps", "홈"], ["briefing", "브리핑"]].map(([value, label]) => (
            <label key={value}><input type="radio" name="home_screen" value={value} checked={screen === value} onChange={() => choose(value)} /><span>{label}</span></label>
          ))}
        </div>
      </fieldset>
      <ErrorLine text={error} />
    </section>
  );
}

defineSection("settings", "home", HomeScreen);
