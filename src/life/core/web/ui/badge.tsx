/* the badge every domain shows: <span class="badge badge-<kind>"> */
export function Badge({ text, kind }: { text: string; kind: string }) {
  return <span className={`badge badge-${kind}`}>{text}</span>;
}
