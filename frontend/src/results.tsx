export type Outcome = {
  ok: boolean;
  id?: string;
  name?: string;
  result?: string;
  error?: string;
  warning?: string;
};
const labels: Record<string, string> = {
  created: "已导入",
  duplicate: "已在库中",
  attached: "已补件",
};
export function Results({ items }: { items: Outcome[] }) {
  const bad = items.filter((r) => !r.ok);
  return (
    <div className="results">
      <b>
        成功 {items.length - bad.length} · 失败 {bad.length}
      </b>
      <div className="outcomes">
        {items.map((r, i) => (
          <p key={i} className={r.ok && !r.warning ? "" : "attention"}>
            {[
              r.name,
              r.id,
              r.error || (r.result ? labels[r.result] : "已完成"),
              r.warning,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        ))}
      </div>
    </div>
  );
}
