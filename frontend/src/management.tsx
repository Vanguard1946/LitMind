import { useEffect, useState } from "react";
import { RotateCcw, Trash2, CheckCheck } from "lucide-react";
import { api, Paper } from "./api";
import { Modal } from "./components";

import { Results, Outcome } from "./results";
type TrashItem = {
  id: string;
  title: string;
  version: number;
  date: string;
  blocked: string;
  pdf: boolean;
  md: boolean;
  translation: boolean;
  files: string[];
};
const actions: Record<string, string> = {
  favorite: "加入收藏",
  unfavorite: "取消收藏",
  keyword: "追加关键词",
  discipline: "设置学科",
  status: "个人阅读状态",
  export: "导出卡片 ZIP",
  release: "轻量归档",
  trash: "移入回收站",
};
export function BatchBar({
  selected,
  page,
  change,
  close,
  refresh,
}: {
  selected: Paper[];
  page: Paper[];
  change: (x: Paper[]) => void;
  close: () => void;
  refresh: () => void;
}) {
  const [action, setAction] = useState("favorite"),
    [value, setValue] = useState("");
  const [results, setResults] = useState<Outcome[]>([]),
    [busy, setBusy] = useState(false),
    [error, E] = useState("");
  const all =
    page.length > 0 && page.every((p) => selected.some((x) => x.id === p.id));
  const input = ["discipline", "keyword"].includes(action);
  const togglePage = () => {
    const others = selected.filter((x) => !page.some((p) => p.id === x.id));
    change(all ? others : [...others, ...page]);
  };
  async function go() {
    const n = selected.length;
    const info =
      action === "release"
        ? "将移除符合条件的原文及配图，保留译文、笔记与题录。收件箱导入后不再保留原件，数据库备份无法找回附件，请确认已另存原件或可重新获取。"
        : action === "trash"
          ? "原文和译文附件将移至 08_回收站，可还原。收藏和受保护记录将跳过。"
          : action === "discipline"
            ? "将替换已有学科。"
            : "";
    if (
      action !== "export" &&
      !confirm(
        "对选中的 " +
          n +
          " 篇文献执行「" +
          actions[action] +
          (value ? " · " + value : "") +
          "」？" +
          info,
      )
    )
      return;
    E("");
    setResults([]);
    setBusy(true);
    try {
      const response = await api("batch", {
        items: selected.map(({ id, version }) => ({ id, version })),
        action,
        value,
        confirmed: true,
      });
      if (action === "export") {
        if (response.saved === false) return;
        setResults(selected.map((p) => ({ ok: true, id: p.id })));
        return;
      }
      setResults(response.results);
      change([]);
      refresh();
    } catch (e: any) {
      E(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="selection">
      <div className="row">
        <strong>已选 {selected.length} 篇</strong>
        <div className="actions">
          <button
            className="link"
            disabled={busy || !page.length}
            onClick={togglePage}
          >
            {all ? "取消本页" : "全选本页"}
          </button>
          <button className="link" disabled={busy} onClick={() => change([])}>
            清空
          </button>
          <button className="outline" disabled={busy} onClick={close}>
            退出批量
          </button>
        </div>
      </div>
      <div className="actions">
        <select
          aria-label="批量操作"
          disabled={busy}
          value={action}
          onChange={(e) => {
            const v = e.target.value;
            setAction(v);
            setValue(v === "status" ? "阅读中" : "");
            setResults([]);
            E("");
          }}
        >
          {Object.entries(actions).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
        {input && (
          <input
            value={value}
            aria-label={actions[action]}
            maxLength={200}
            placeholder={
              action === "keyword" ? "填写一个关键词" : "填写学科名称"
            }
            onChange={(e) => setValue(e.target.value)}
          />
        )}
        {action === "status" && (
          <select
            aria-label="个人阅读状态"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          >
            {["未读", "阅读中", "已精读"].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        )}
        <button
          className="primary"
          disabled={
            busy ||
            !selected.length ||
            selected.length > 1000 ||
            (input && !value.trim())
          }
          onClick={go}
        >
          <CheckCheck />
          {busy ? "处理中…" : "执行操作"}
        </button>
      </div>
      <p>
        {action === "export"
          ? "每篇导出一份 Markdown，排除私人笔记、讨论、随记和附件。"
          : "翻页保留选择，切换分组或筛选条件会清空选择。最多选择 1,000 篇。"}
      </p>
      {error && <p className="error">{error}</p>}
      {results.length > 0 && <Results items={results} />}
    </section>
  );
}

type Managed = { close: () => void; refresh: () => void };
export function RecycleBin({ close, refresh }: Managed) {
  const [list, setList] = useState<TrashItem[] | null>(null),
    [busy, W] = useState(false),
    [msg, B] = useState("");
  const [selected, set] = useState<string[]>([]),
    [filter, Q] = useState("");
  const [deleting, D] = useState<TrashItem | null>(null),
    [typed, T] = useState("");
  const visible = (list ?? []).filter((x) =>
    (x.id + " " + x.title).toLowerCase().includes(filter.trim().toLowerCase()),
  );
  const load = () =>
    api("trash")
      .then(setList)
      .catch((e) => B(e.message));
  useEffect(() => {
    void load();
  }, []);
  function cancel() {
    if (!busy) {
      if (deleting) {
        D(null);
        T("");
      } else close();
    }
  }
  async function restore(records: TrashItem[]) {
    if (!records.length) return;
    W(true);
    B("");
    try {
      const res = await api("batch", {
        action: "restore",
        items: records.map(({ id, version }) => ({ id, version })),
        confirmed: true,
      });
      const bad = res.results.filter((x: Outcome) => !x.ok);
      B(
        "已还原 " +
          (records.length - bad.length) +
          " 篇。" +
          bad.map((r: Outcome) => r.id + " · " + r.error).join(" / "),
      );
      set([]);
      await load();
      refresh();
    } catch (e: any) {
      B(e.message);
    } finally {
      W(false);
    }
  }
  async function purge() {
    if (!deleting || typed !== deleting.id) return;
    W(true);
    B("");
    try {
      await api("trash/purge", {
        id: deleting.id,
        version: deleting.version,
        confirm_id: typed,
      });
      B("已永久删除 " + deleting.id);
      T("");
      D(null);
      set([]);
      await load();
      refresh();
    } catch (e: any) {
      B(e.message);
    } finally {
      W(false);
    }
  }
  return (
    <Modal title="回收站" close={cancel} wide>
      <div className="body manager" inert={busy}>
        {deleting ? (
          <>
            <h3>{deleting.title}</h3>
            {deleting.files?.length > 0 && (
              <section className="note">
                <b>08_回收站 / {deleting.id}</b>
                {deleting.files.map((name) => (
                  <p key={name}>{name}</p>
                ))}
              </section>
            )}
            <p className="attention">
              将永久删除这张卡片、历史记录及回收站内属于它的所有登记附件。数据库备份无法找回这些附件，请确认已另存原件。此操作无法撤销。
            </p>
            <label>
              输入编号 {deleting.id} 确认永久删除
              <input
                value={typed}
                autoComplete="off"
                onChange={(e) => T(e.target.value)}
              />
            </label>
          </>
        ) : (
          <>
            <p>
              附件按文献编号存放在 08_回收站，不会自动清空。还原时附件会移回
              02_原文收藏。
            </p>
            <input
              aria-label="搜索回收站"
              placeholder="按编号或标题查找"
              value={filter}
              onChange={(e) => {
                Q(e.target.value);
                set([]);
              }}
            />
            {!list ? (
              <p>正在读取…</p>
            ) : !visible.length ? (
              <p>{filter ? "没有匹配的记录" : "回收站为空"}</p>
            ) : (
              <>
                <button
                  className="link"
                  onClick={() =>
                    set(
                      selected.length === visible.length
                        ? []
                        : visible.map((x) => x.id),
                    )
                  }
                >
                  {selected.length === visible.length ? "取消全选" : "全选结果"}
                </button>
                {visible.map((r) => (
                  <div className="fileRow" key={r.id}>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={selected.includes(r.id)}
                        onChange={(e) =>
                          set(
                            e.target.checked
                              ? [...selected, r.id]
                              : selected.filter((id) => id !== r.id),
                          )
                        }
                      />
                      <span>
                        <b>{r.title}</b>
                        <small>
                          {[
                            r.id,
                            r.md && "MD",
                            r.pdf && "PDF",
                            r.translation && "译文",
                            new Date(r.date).toLocaleString(),
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                        {r.blocked && <small>{r.blocked}</small>}
                      </span>
                    </label>
                    <div className="actions">
                      <button className="outline" onClick={() => restore([r])}>
                        <RotateCcw />
                        还原
                      </button>
                      <button
                        className="link danger"
                        disabled={!!r.blocked}
                        onClick={() => {
                          D(r);
                          B("");
                        }}
                      >
                        永久删除
                      </button>
                    </div>
                  </div>
                ))}
              </>
            )}
          </>
        )}
      </div>
      <footer>
        <span className="feedback">
          {busy ? "处理中…" : msg || "共 " + (list?.length || 0) + " 篇"}
        </span>
        {deleting ? (
          <div className="actions">
            <button className="outline" onClick={cancel}>
              取消
            </button>
            <button
              className="outline danger"
              disabled={busy || typed !== deleting.id}
              onClick={purge}
            >
              <Trash2 />
              确认永久删除
            </button>
          </div>
        ) : (
          <button
            className="primary"
            disabled={busy || !selected.length || selected.length > 1000}
            onClick={() =>
              restore(visible.filter((x) => selected.includes(x.id)))
            }
          >
            还原所选（{selected.length}）
          </button>
        )}
      </footer>
    </Modal>
  );
}
