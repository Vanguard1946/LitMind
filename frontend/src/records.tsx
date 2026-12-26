import { useEffect, useState } from "react";
import { api, desktop, fileLink, Paper, Reflection } from "./api";
import { Download } from "lucide-react";

type Entry = {
  version: number;
  changed: string;
  action: string;
  data: Record<string, unknown>;
  attachments: null | {
    pdf: boolean;
    md: boolean;
    tr_pdf?: boolean;
    tr_md?: boolean;
    review_required: boolean;
  };
};
const labels: Record<string, string> = {
  meta: "题录",
  reading: "粗读",
  personal: "个人阅读",
  collection: "收藏",
  discussion: "讨论",
  title: "原文标题",
  title_zh: "中文译名",
  authors: "作者",
  year: "年份",
  source: "来源",
  issue: "卷期页码",
  kind: "文献类型",
  discipline: "学科",
  doi: "DOI",
  keywords: "关键词",
  abstract: "摘要",
  status: "状态",
  scope: "范围",
  grade: "推荐",
  reason: "理由",
  points: "知识点",
  notes: "笔记",
  favorite: "我的收藏",
  cited: "旧版保护",
  origin: "提出者",
  text: "内容",
  papers: "关联文献",
  progress: "进展",
  category: "类型",
  uses: "用途",
  location: "位置",
};
function fields(record: object) {
  const data: Record<string, string> = {};
  function visit(item: object, prefix = "") {
    for (const [key, value] of Object.entries(item)) {
      if (!(key in labels)) continue;
      const label = prefix + labels[key];
      if (Array.isArray(value)) {
        data[label] = value
          .map((x, i) =>
            typeof x === "string"
              ? x
              : i +
                1 +
                " · " +
                x.category +
                " · " +
                x.location +
                "\n" +
                x.text +
                "\n" +
                x.uses.join("、"),
          )
          .join(key === "points" ? "\n\n" : "、");
      } else if (value && typeof value === "object")
        visit(value, label + " / ");
      else
        data[label] =
          typeof value === "boolean"
            ? value
              ? "是"
              : "否"
            : String(value ?? "");
    }
  }
  visit(record);
  return data;
}

export function HistoryPanel({
  current,
  close,
  restored,
}: {
  current: Paper | Reflection;
  close: () => void;
  restored: (result: any) => void;
}) {
  const paper = "meta" in current;
  const path = (paper ? "papers/" : "reflections/") + current.id;
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [index, select] = useState(0);
  const [error, fail] = useState("");
  const [busy, setBusy] = useState(false);
  const [all, showAll] = useState(false);
  useEffect(() => {
    let live = true;
    api(path + "/history")
      .then((x) => {
        if (live) setEntries(x);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [path]);
  const entry = entries?.[index];
  const old = fields(entry?.data ?? {}),
    now = fields(current);
  const keys = Object.keys(old).filter((k) => all || old[k] !== now[k]);
  const restore = async () => {
    if (
      !entry ||
      busy ||
      !confirm(
        "将记录恢复到版本 " +
          entry.version +
          "？当前内容会保留在历史中。附件不变。",
      )
    )
      return;
    setBusy(true);
    try {
      restored(
        await api(path + "/restore", {
          snapshot: entry.version,
          version: current.version,
          confirmed: true,
        }),
      );
    } catch (e: any) {
      fail(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <div className="body history">
        <h3>版本历史 · 当前版本 {current.version}</h3>
        {paper && (
          <p>
            仅恢复文字与阅读记录，不恢复附件或撤销合并。受保护的 DOI 保持不变。
          </p>
        )}
        {error && <p className="error">{error}</p>}
        {!entries && !error && <p>正在读取历史…</p>}
        {entries && !entries.length && <p>暂无历史版本</p>}
        {entry && (
          <>
            <label>
              选择历史版本
              <select
                value={index}
                onChange={(e) => select(Number(e.target.value))}
              >
                {entries!.map((r, i) => (
                  <option key={r.version} value={i}>
                    版本 {r.version} · {r.action}前 ·{" "}
                    {new Date(r.changed).toLocaleString()}
                  </option>
                ))}
              </select>
            </label>
            {paper && (
              <p>
                {entry.attachments
                  ? "当时登记的原文 · " +
                    ([
                      entry.attachments.pdf && "PDF",
                      entry.attachments.md && "MD",
                      entry.attachments.tr_pdf && "译文 PDF",
                      entry.attachments.tr_md && "译文 MD",
                      entry.attachments.review_required && "版本待复核",
                    ]
                      .filter(Boolean)
                      .join("、") || "无")
                  : "旧版未记录附件状态"}
              </p>
            )}
            <label className="check">
              <input
                type="checkbox"
                checked={all}
                onChange={(e) => showAll(e.target.checked)}
              />
              显示全部字段
            </label>
            {!keys.length && <p>文字内容与当前版本相同</p>}
            {keys.map((k) => (
              <section key={k} className="note">
                <b>{k}</b>
                <div className="cols">
                  <div>
                    <small>版本 {entry.version}</small>
                    <p>{old[k] || "未填写"}</p>
                  </div>
                  <div>
                    <small>当前版本</small>
                    <p>{now[k] || "未填写"}</p>
                  </div>
                </div>
              </section>
            ))}
          </>
        )}
      </div>
      <footer>
        <button className="outline" disabled={busy} onClick={close}>
          返回
        </button>
        {entry && (
          <button className="primary" disabled={busy} onClick={restore}>
            恢复此版本
          </button>
        )}
      </footer>
    </>
  );
}

export function ExportOptions({
  paper,
  close,
}: {
  paper: Paper;
  close: () => void;
}) {
  const [personal, set] = useState(false);
  const [message, status] = useState("");
  const [busy, saving] = useState(false);
  async function save() {
    saving(true);
    status("");
    try {
      const result = await api(
        "papers/" + paper.id + "/export?private=" + personal,
        {},
      );
      status(result.saved ? "已保存 " + result.name : "已取消导出");
    } catch (e: any) {
      status(e.message);
    } finally {
      saving(false);
    }
  }
  return (
    <>
      <div className="body">
        <h3>导出已保存版 · Markdown</h3>
        <p>
          {paper.id} · {paper.meta.title}
        </p>
        <section className="note">
          <b>基本内容</b>
          <p>题录、原始摘要、原文状态、AI 阅读范围与推荐、知识点和出处。</p>
          <label className="check">
            <input
              type="checkbox"
              checked={personal}
              onChange={(e) => set(e.target.checked)}
            />
            包含私人内容
          </label>
          <p>
            {personal ? "同时导出" : "已排除"}
            个人阅读状态、精读笔记、讨论结论、关联的科学问题和科研灵感。
          </p>
        </section>
        <p>不包含附件或历史版本。分享前请检查自由填写的文字。</p>
      </div>
      <footer>
        <button className="outline" onClick={close}>
          返回
        </button>
        {message && <span role="status">{message}</span>}
        {desktop ? (
          <button className="primary" disabled={busy} onClick={save}>
            <Download />
            另存为 Markdown
          </button>
        ) : (
          <a
            className="primary"
            download
            href={fileLink(
              "/api/papers/" + paper.id + "/markdown?private=" + personal,
            )}
          >
            <Download />
            下载 Markdown
          </a>
        )}
      </footer>
    </>
  );
}
