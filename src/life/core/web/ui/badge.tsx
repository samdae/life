/* the badge every domain shows (the macro badge(text, kind) of _macros.html) */
export function Badge({ text, kind }: { text: string; kind: string }) {
  return <span className={`badge badge-${kind}`}>{text}</span>;
}
