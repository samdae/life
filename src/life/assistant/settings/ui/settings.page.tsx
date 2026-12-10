/* 설정 (/settings): one page of cards. Each domain brings its own (registry.add_settings_section on the
   server, defineSection("settings", key, …) in its ui/*.section.tsx); the server lists the keys for this
   member in order, with what they draw from. docs/impl/46-assistant-settings.md */
import { definePage } from "../../../core/web/ui/page";
import { Sections } from "../../../core/web/ui/sections";

function Settings({ data }: { data: any }) {
  return (
    <>
      <header className="page-head"><h1>설정</h1></header>
      <Sections page="settings" keys={data.sections} data={data} />
    </>
  );
}

definePage("settings", Settings);
