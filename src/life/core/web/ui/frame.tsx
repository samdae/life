/* Frames: what an app draws around a page that is not its own (정부 혜택's name, numbers and tabs
   around 물어보기). The app registers its frame by name (defineFrame, in a *.frame.tsx of its ui/);
   the page draws `<Framed frame={data.frame} plain={...}>` and never imports the app.
   The server says which frame (registry.frame → {"frame": {"name", ...}, "shell": {...}}). */
import type { ComponentType, ReactNode } from "react";

export type FrameProps = { frame: any; children: ReactNode };
const frames: Record<string, ComponentType<FrameProps>> = {};

export function defineFrame(name: string, Component: ComponentType<FrameProps>) {
  if (frames[name]) throw new Error(`frame ${name} is defined twice`);
  frames[name] = Component;
}

/* the page's body inside the frame the server named, or inside `plain` when there is none */
export function Framed({ frame, plain, children }: { frame: any; plain: (body: ReactNode) => ReactNode; children: ReactNode }) {
  const Frame = frame && frames[frame.name];
  return <>{Frame ? <Frame frame={frame}>{children}</Frame> : plain(children)}</>;
}
