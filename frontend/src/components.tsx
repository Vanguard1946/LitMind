import { Results, Outcome } from "./results";
import { CardView, MergePreview, CardTitle } from "./cardView";
import { HistoryPanel, ExportOptions } from "./records";
import { useEffect, useRef, useState, ReactNode } from "react";
import {
  Plus,
  X,
  FileUp,
  FolderOpen,
  Check,
  Pencil,
  Paperclip,
  Download,
  History,
  FileText,
  ArrowUpRight,
  Trash2,
} from "lucide-react";
import {
  api,
  fileLink,
  desktop,
  upload,
  uploadFolder,
  base,
  Meta,
  Paper,
  Point,
  Reflection,
} from "./api";

function useDraftProtection(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    const title = document.title;
    if (desktop) document.title = "* " + title;
    window.addEventListener("beforeunload", warn);
    return () => {
      if (desktop) document.title = title;
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty]);
}
function canDiscard(dirty: boolean) {
  return !dirty || confirm("放弃尚未保存的修改？");
}

export function Modal({
  title,
  children,
  close,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      className={wide ? "wide" : ""}
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      aria-label={title}
    >
      <div className="dialogHeader">
        <b>{title}</b>
        <button aria-label="关闭" className="icon" onClick={close}>
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}
function FolderButton({
  receive,
  disabled = false,
  label = "选择 MD 文件夹",
}: {
  receive: (files: File[]) => void;
  disabled?: boolean;
  label?: string;
}) {
  const picker = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        type="file"
        hidden
        ref={picker}
        {...{ webkitdirectory: "" }}
        onChange={(e) => {
          const files = Array.from(e.currentTarget.files || []);
          e.currentTarget.value = "";
          if (files.length) receive(files);
        }}
      />
      <button
        type="button"
        className="outline"
        disabled={disabled}
        onClick={() => picker.current?.click()}
      >
        <FolderOpen />
        {label}
      </button>
    </>
  );
}
export function Drop({
  receive,
  children,
}: {
  receive: (f: File[], folder?: boolean) => void;
  children?: ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null),
    [drag, set] = useState(false);
  return (
    <div
      className={"drop " + (drag ? "over" : "")}
      onDragOver={(e) => {
        e.preventDefault();
        set(true);
      }}
      onDragLeave={() => set(false)}
      onDrop={(e) => {
        e.preventDefault();
        set(false);
        receive(Array.from(e.dataTransfer.files));
      }}
    >
      {children || (
        <>
          <FileUp size={32} />
          <h3>导入 PDF 或 MD 文件夹</h3>
          <p>
            可拖入多份 PDF，或选择含一篇 MD、配图及可选原版 PDF
            的文件夹。每份上限 100 MB。
          </p>
        </>
      )}
      <input
        hidden
        type="file"
        accept="application/pdf"
        multiple
        ref={input}
        onChange={(e) => {
          receive(Array.from(e.target.files || []));
          e.target.value = "";
        }}
      />
      <div className="actions importButtons">
        <button className="primary" onClick={() => input.current?.click()}>
          <FolderOpen />
          选择 PDF
        </button>
        <FolderButton receive={(files) => receive(files, true)} />
      </div>
    </div>
  );
}
function Field({
  label,
  value,
  change,
  area = false,
  required = false,
  placeholder = "",
}: {
  label: string;
  value: string;
  change: (v: string) => void;
  area?: boolean;
  required?: boolean;
  placeholder?: string;
}) {
  const props = {
    value,
    required,
    placeholder,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      change(e.target.value),
  };
  return (
    <label>
      {label}
      {required ? " *" : ""}
      {area ? <textarea {...props} /> : <input {...props} />}
    </label>
  );
}
function Select({
  label,
  items,
  value,
  change,
}: {
  label: string;
  items: string[];
  value: string;
  change: (v: string) => void;
}) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => change(e.target.value)}>
        {items.map((x) => (
          <option key={x} value={x}>
            {x || "未评级"}
          </option>
        ))}
      </select>
    </label>
  );
}
function MetaFields({ m, set }: { m: Meta; set: (x: Meta) => void }) {
  const field = (
    key: Exclude<keyof Meta, "keywords">,
    title: string,
    hint = "",
  ) => (
    <Field
      label={title}
      value={m[key]}
      required={key === "title"}
      placeholder={hint}
      change={(v) => set({ ...m, [key]: v })}
      area={key === "abstract"}
    />
  );
  return (
    <>
      {field("title", "原文标题")}
      {field("title_zh", "中文译名")}
      <div className="cols">
        {field("authors", "作者")}
        {field("year", "年份", "四位年份")}
        {field("source", "期刊或来源")}
        {field("issue", "卷期与页码")}
        {field("kind", "文献类型")}
        {field("discipline", "学科分类")}
      </div>
      {field("doi", "DOI", "支持 DOI 链接")}
      <Field
        label="关键词"
        placeholder="用逗号分隔"
        value={m.keywords.join("，")}
        change={(v) => set({ ...m, keywords: v.split(/[,，]/) })}
      />
      {field("abstract", "原始摘要")}
    </>
  );
}
export function Add({
  refresh,
  close,
  done,
  receive,
  mode,
}: {
  close: () => void;
  done: (d: any) => void;
  receive: (f: File[], folder?: boolean) => void;
  mode: number;
  refresh: () => void;
}) {
  const [chosen, choose] = useState<string[]>([]),
    [outcomes, result] = useState<Outcome[]>([]);
  const [tab, T] = useState(mode),
    [m, M] = useState(base),
    [busy, setBusy] = useState(false),
    [error, E] = useState(""),
    [files, F] = useState<string[]>([]);
  useEffect(() => {
    api("inbox")
      .then(F)
      .catch((e) => E(e.message));
  }, []);
  const dirty = JSON.stringify(m) !== JSON.stringify(base);
  useDraftProtection(dirty);
  const cancel = () => {
    if (!busy && canDiscard(dirty)) close();
  };
  async function submit(inboxName?: string) {
    if (busy || (inboxName && !canDiscard(dirty))) return;
    setBusy(true);
    try {
      const result = inboxName
        ? await api("inbox?name=" + encodeURIComponent(inboxName), {})
        : await api("papers", m);
      if (
        !inboxName &&
        result.result === "duplicate" &&
        !confirm(
          "已存在 " +
            result.paper.id +
            "《" +
            result.paper.meta.title +
            "》。放弃当前草稿并打开已有卡片？",
        )
      )
        return;
      done(result);
    } catch (err: any) {
      E(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title="添加文献" close={cancel}>
      <div className="tabs">
        {["导入原文", "录入题录", "收件箱"].map((t, i) => (
          <button
            key={i}
            className={i === tab ? "on" : ""}
            onClick={() => {
              T(i);
              E("");
            }}
          >
            {t}
          </button>
        ))}
      </div>
      <div className="body" inert={busy}>
        {tab === 0 ? (
          <>
            <Drop
              receive={(f, folder) => {
                if (f.length && canDiscard(dirty)) receive(f, folder);
              }}
            />
            <p>
              此处只导入原文。自译版请在已有文献卡片的「原文与译文」中添加。
            </p>
          </>
        ) : tab === 1 ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            <MetaFields m={m} set={M} />
            <div className="actions">
              <button className="primary">保存题录</button>
              <button type="button" className="outline" onClick={cancel}>
                取消
              </button>
            </div>
          </form>
        ) : (
          <>
            <p>
              导入成功并校验后，PDF 和 MD
              文件夹会移入「02_原文收藏」。重复或失败的条目留在收件箱。自译版请在原卡片「原文与译文」中添加。
            </p>
            {files.length > 0 && (
              <div className="actions">
                <button
                  className="outline"
                  onClick={() =>
                    choose(chosen.length === files.length ? [] : files)
                  }
                >
                  {chosen.length === files.length ? "取消全选" : "全选收件箱"}
                </button>
                <button
                  className="primary"
                  disabled={!chosen.length || busy || chosen.length > 1000}
                  onClick={async () => {
                    setBusy(true);
                    E("");
                    result([]);
                    try {
                      const res = await api("inbox/batch", chosen);
                      result(res.results);
                      choose([]);
                      refresh();
                      F(await api("inbox"));
                    } catch (err: any) {
                      E(err.message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {busy ? "正在导入…" : "导入所选（" + chosen.length + "）"}
                </button>
              </div>
            )}
            {outcomes.length > 0 && <Results items={outcomes} />}
            {files.length ? (
              files.map((name) => (
                <div key={name} className="fileRow">
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={chosen.includes(name)}
                      onChange={(e) =>
                        choose(
                          e.target.checked
                            ? [...chosen, name]
                            : chosen.filter((n) => n !== name),
                        )
                      }
                    />
                    {name}
                  </label>
                  <button className="outline" onClick={() => void submit(name)}>
                    导入
                  </button>
                </div>
              ))
            ) : (
              <p>收件箱暂无 PDF 或 MD 文件夹</p>
            )}
          </>
        )}
        {error && <div className="error">{error}</div>}
      </div>
    </Modal>
  );
}
function PointEdit({
  point: p,
  change,
  remove,
}: {
  point: Point;
  change: (v: Point) => void;
  remove: () => void;
}) {
  return (
    <section>
      <div className="row">
        <Select
          label="知识类型"
          items={[
            "理论与机制",
            "研究方法",
            "研究结论",
            "公式与模型",
            "数据与参数",
            "研究问题与局限",
          ]}
          value={p.category}
          change={(v) => change({ ...p, category: v })}
        />
        <button
          type="button"
          className="icon"
          aria-label="移除此知识点"
          onClick={remove}
        >
          <Trash2 />
        </button>
      </div>
      <Field
        label="内容"
        area
        required
        value={p.text}
        change={(v) => change({ ...p, text: v })}
      />
      <Field
        label="原文位置"
        value={p.location}
        change={(v) => change({ ...p, location: v })}
      />
      <div className="actions">
        {["创新点", "候选引用", "方法借鉴"].map((x) => (
          <button
            type="button"
            className={"tag " + (p.uses.includes(x) ? "selected" : "")}
            key={x}
            onClick={() =>
              change({
                ...p,
                uses: p.uses.includes(x)
                  ? p.uses.filter((y) => y !== x)
                  : [...p.uses, x],
              })
            }
          >
            {x}
          </button>
        ))}
      </div>
    </section>
  );
}

export function Details({
  paper,
  close,
  refresh,
}: {
  paper: Paper;
  close: () => void;
  refresh: () => void;
}) {
  const [panel, selectPanel] = useState<"history" | "export" | null>(null);
  const [d, D] = useState(paper),
    [committed, setCommitted] = useState(paper),
    [editing, setEditing] = useState(false),
    [busy, setBusy] = useState(false),
    [tab, T] = useState(paper.match_point === undefined ? 0 : 1),
    [duplicate, setDuplicate] = useState<Paper | null>(null),
    [error, E] = useState(""),
    [dirty, U] = useState(false),
    [saved, S] = useState(false);
  useDraftProtection(dirty);
  useEffect(() => {
    let live = true;
    const check = () =>
      api("papers/" + committed.id)
        .then((v: Paper) => {
          if (
            !live ||
            busy ||
            (v.version === committed.version && v.id === committed.id)
          )
            return;
          if (editing || dirty)
            E("文献已在其他窗口更新，已保留草稿。请复制修改后重新打开核对。");
          else {
            setCommitted(v);
            D(v);
            S(false);
          }
        })
        .catch((e) => {
          if (live) E(e.message);
        });
    window.addEventListener("focus", check);
    return () => {
      live = false;
      window.removeEventListener("focus", check);
    };
  }, [committed, editing, dirty, busy]);
  const edit = (patch: Partial<Paper>) => {
    D({ ...d, ...patch });
    U(true);
    S(false);
  };
  const finishEdit = (v: Paper, saved: boolean) => {
    D(v);
    setDuplicate(null);
    setEditing(false);
    U(false);
    S(saved);
    E("");
  };
  const write = async (request: () => Promise<Paper>) => {
    setBusy(true);
    try {
      const updated = await request();
      if (updated.id !== d.id) T(0);
      setCommitted(updated);
      finishEdit(updated, true);
      refresh();
    } catch (e: any) {
      if (e.duplicate) setDuplicate(e.duplicate);
      E(e.message);
    } finally {
      setBusy(false);
    }
  };
  const save = (target?: Paper) => {
    const { meta, version, personal, reading, collection, discussion } = d;
    const payload = {
      meta,
      version,
      personal,
      reading,
      collection,
      discussion,
      replace_points: reading.points !== committed.reading.points,
    };
    return write(() =>
      target
        ? api("papers/" + d.id + "/merge", {
            target: target.id,
            target_version: target.version,
            confirmed: true,
            edit: payload,
          })
        : api("papers/" + d.id, payload, "PATCH"),
    );
  };
  const r = d.reading,
    change = (v: Partial<typeof r>) => edit({ reading: { ...r, ...v } });
  const [viewer, view] = useState<{ src: string; title: string } | null>(null);
  const path = "/api/papers/" + d.id,
    translatedPdf = useRef<HTMLInputElement>(null),
    attach = useRef<HTMLInputElement>(null);
  const tr = d.translation;
  const locked = d.collection.cited
    ? "旧版永久保护"
    : d.collection.favorite
      ? "请先取消收藏"
      : "";
  const [removing, setRemoving] = useState(false);
  async function moveToTrash() {
    if (busy || dirty || editing || locked) return;
    if (
      !confirm(
        "将 " +
          d.id +
          "《" +
          d.meta.title +
          "》移入回收站？\n原文和译文附件将移至 08_回收站，可在回收站还原。",
      )
    )
      return;
    setBusy(true);
    setRemoving(true);
    E("");
    try {
      const r = await api("batch", {
        action: "trash",
        items: [{ id: d.id, version: d.version }],
        confirmed: true,
      });
      if (!r.results[0].ok) throw new Error(r.results[0].error);
      refresh();
      close();
    } catch (err: any) {
      E(err.message);
    } finally {
      setBusy(false);
      setRemoving(false);
    }
  }
  const reveal = async (translation = false, md = false) => {
    try {
      const result = await api(
        path + "/reveal?translation=" + translation + "&md=" + md,
        {},
      );
      if (!result.opened)
        window.prompt("请复制文件路径，在资源管理器中查看", result.path);
    } catch (e: any) {
      window.alert(e.message);
    }
  };
  return (
    <Modal
      title={d.id + "  /  文献卡片"}
      wide
      close={() => {
        if (!busy && canDiscard(dirty)) close();
      }}
    >
      {panel === "history" ? (
        <HistoryPanel
          current={committed}
          close={() => selectPanel(null)}
          restored={(updated: Paper) => {
            setCommitted(updated);
            finishEdit(updated, true);
            selectPanel(null);
            refresh();
          }}
        />
      ) : panel === "export" ? (
        <ExportOptions paper={committed} close={() => selectPanel(null)} />
      ) : (
        <>
          <div className="cardScroll">
            <div className="summary">
              <CardTitle
                key={committed.meta.title}
                title={committed.meta.title}
              />
              <div
                className="actions"
                onClick={(e) => {
                  if (!desktop) return;
                  const link = (e.target as Element).closest("a");
                  if (
                    link &&
                    link.origin === location.origin &&
                    link.pathname.startsWith(path + "/")
                  ) {
                    e.preventDefault();
                    view({ src: link.href, title: link.innerText });
                  }
                }}
              >
                {d.has_pdf ? (
                  <a
                    className="outline"
                    href={fileLink(path + "/pdf")}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <FileText />
                    查看原文 · {d.pages} 页
                  </a>
                ) : (
                  editing && (
                    <>
                      <button
                        className="outline"
                        disabled={dirty || busy}
                        onClick={() => attach.current?.click()}
                      >
                        <Paperclip />
                        补充 PDF
                      </button>
                      <input
                        hidden
                        type="file"
                        ref={attach}
                        accept="application/pdf"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          e.target.value = "";
                          if (f)
                            void write(
                              async () => (await upload(f, d.id)).paper,
                            );
                        }}
                      />
                    </>
                  )
                )}
                {d.has_md ? (
                  <a
                    className="outline"
                    href={fileLink(path + "/source-md")}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <FileText />
                    查看 MD
                  </a>
                ) : (
                  editing && (
                    <FolderButton
                      label="补充 MD 文件夹"
                      disabled={dirty || busy}
                      receive={(files) =>
                        void write(
                          async () => (await uploadFolder(files, d.id)).paper,
                        )
                      }
                    />
                  )
                )}
                {d.local && (
                  <button
                    className="outline"
                    onClick={() => reveal(false, !d.has_pdf)}
                  >
                    <FolderOpen />
                    打开文件位置
                  </button>
                )}
                {tr?.has_pdf && (
                  <a
                    className="outline"
                    href={fileLink(path + "/pdf?translation=true")}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <FileText />
                    查看译文 · {tr.pages} 页
                  </a>
                )}
                {tr?.has_md && (
                  <a
                    className="outline"
                    href={fileLink(path + "/source-md?translation=true")}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <FileText />
                    查看译文 MD
                  </a>
                )}
                {(tr?.has_md || tr?.has_pdf) && tab === 3 && (
                  <button
                    className="outline"
                    onClick={() => reveal(true, !tr.has_pdf)}
                  >
                    <FolderOpen />
                    译文位置
                  </button>
                )}
                {committed.meta.doi && (
                  <a
                    className="outline"
                    href={"https://doi.org/" + committed.meta.doi}
                    rel="noreferrer"
                    target="_blank"
                  >
                    DOI
                    <ArrowUpRight />
                  </a>
                )}
                {!editing && (
                  <>
                    <button
                      className="outline"
                      onClick={() => selectPanel("export")}
                    >
                      <Download />
                      导出已保存版
                    </button>
                    <button
                      className="outline"
                      onClick={() => selectPanel("history")}
                    >
                      <History />
                      版本历史
                    </button>
                  </>
                )}
              </div>
            </div>
            {!duplicate && (
              <div className="tabs cardTabs">
                {["题录信息", "粗读与知识点", "精读与讨论", "原文与译文"].map(
                  (s, i) => (
                    <button
                      className={tab === i ? "on" : ""}
                      key={s}
                      onClick={() => T(i)}
                    >
                      {s}
                    </button>
                  ),
                )}
              </div>
            )}
            <div className="body" key={duplicate ? "merge" : tab} inert={busy}>
              {d.review_required && (
                <div className="notice">
                  <b>原文版本待复核</b>
                  <p>
                    补回的原文或配图与此前记录不同。请核对版本、页码、图号及结论，旧阅读记录已保留。
                  </p>
                  {!editing && d.local && (
                    <button
                      className="outline"
                      onClick={() => {
                        if (
                          confirm(
                            "确认已经对照当前原文核实版本、结论和全部知识点的位置？",
                          )
                        )
                          void write(() =>
                            api(
                              "papers/" + d.id,
                              { version: d.version, confirm_review: true },
                              "PATCH",
                            ),
                          );
                      }}
                    >
                      已完成复核
                    </button>
                  )}
                </div>
              )}
              {(d.broken_links.length > 0 || d.lost_images.length > 0) && (
                <div className="notice">
                  <b>
                    MD 配图不完整 ·{" "}
                    {d.has_pdf ? "请回查对应 PDF 页" : "请补充配图或 PDF"}
                  </b>
                  {!!d.broken_links.length && (
                    <p>未登记的图片链接 · {d.broken_links.join("、")}</p>
                  )}
                  {!!d.lost_images.length && (
                    <p>库内配图缺失 · {d.lost_images.join("、")}</p>
                  )}
                </div>
              )}
              {tab === 3 && (tr?.missing || !!tr?.missing_images?.length) && (
                <div className="notice">
                  译文文件或配图缺失。请在编辑页补回同一份译文。
                  {tr.missing_images?.join("、")}
                </div>
              )}
              {duplicate ? (
                <MergePreview draft={d} target={duplicate} />
              ) : !editing ? (
                <CardView paper={committed} tab={tab} />
              ) : (
                <>
                  {tab === 0 && (
                    <MetaFields m={d.meta} set={(meta) => edit({ meta })} />
                  )}
                  {tab === 1 && (
                    <>
                      <div className="cols">
                        <Select
                          label="AI 阅读状态"
                          value={r.status}
                          items={[
                            "未读全文",
                            "部分阅读",
                            "已全文粗读",
                            "已深度研读",
                          ]}
                          change={(status) => change({ status })}
                        />
                        <Select
                          label="精读推荐"
                          value={r.grade}
                          items={["", "S", "A", "B", "C"]}
                          change={(grade) => change({ grade })}
                        />
                      </div>
                      <Field
                        label="实际阅读范围"
                        value={r.scope}
                        change={(scope) => change({ scope })}
                      />
                      <Field
                        label="推荐理由"
                        value={r.reason}
                        change={(reason) => change({ reason })}
                      />
                      {r.points.map((p, i) => (
                        <PointEdit
                          key={i}
                          point={p}
                          change={(x) =>
                            change({
                              points: r.points.map((y, j) => (j === i ? x : y)),
                            })
                          }
                          remove={() =>
                            change({
                              points: r.points.filter((_, j) => j !== i),
                            })
                          }
                        />
                      ))}
                      <button
                        className="outline"
                        onClick={() =>
                          change({
                            points: [
                              ...r.points,
                              {
                                category: "研究结论",
                                text: "",
                                uses: [],
                                location: "待核查",
                              },
                            ],
                          })
                        }
                      >
                        <Plus />
                        增加知识点
                      </button>
                    </>
                  )}
                  {tab === 2 && (
                    <>
                      <Select
                        label="个人阅读状态"
                        items={["未读", "阅读中", "已精读"]}
                        value={d.personal.status}
                        change={(status) =>
                          edit({ personal: { ...d.personal, status } })
                        }
                      />
                      <Field
                        label="综合精读笔记"
                        area
                        value={d.personal.notes}
                        change={(notes) =>
                          edit({ personal: { ...d.personal, notes } })
                        }
                      />
                      <Field
                        label="重点疑问与讨论结论"
                        area
                        value={d.discussion}
                        change={(discussion) => edit({ discussion })}
                      />
                    </>
                  )}
                  {tab === 3 && (
                    <>
                      <h3>{d.local ? "本地已有原文" : "原文需要下载"}</h3>
                      <p>
                        原文和自译版共用这张卡片。请在上方补充原文，在下方单独添加译文。
                      </p>
                      {tr && (
                        <>
                          <h3>我的译文</h3>
                          <div className="actions">
                            {!tr.has_pdf && (
                              <>
                                <button
                                  className="outline"
                                  disabled={dirty || busy}
                                  onClick={() => translatedPdf.current?.click()}
                                >
                                  <Paperclip />
                                  添加译文 PDF
                                </button>
                                <input
                                  hidden
                                  type="file"
                                  aria-label="选择译文 PDF"
                                  ref={translatedPdf}
                                  accept="application/pdf"
                                  onChange={(e) => {
                                    const f = e.target.files?.[0];
                                    e.target.value = "";
                                    if (f)
                                      void write(
                                        async () =>
                                          (await upload(f, d.id, d.version))
                                            .paper,
                                      );
                                  }}
                                />
                              </>
                            )}
                            {(!tr.has_md || !!tr.missing_images?.length) && (
                              <FolderButton
                                label={
                                  tr.has_md
                                    ? "补回译文配图"
                                    : "添加译文 MD 文件夹"
                                }
                                disabled={dirty || busy}
                                receive={(files) =>
                                  void write(
                                    async () =>
                                      (
                                        await uploadFolder(
                                          files,
                                          d.id,
                                          d.version,
                                        )
                                      ).paper,
                                  )
                                }
                              />
                            )}
                          </div>
                          <p>
                            译文文件夹可带配图和译文 PDF。请勿混入原版
                            PDF。选择后立即保存附件。
                          </p>
                        </>
                      )}
                      <hr />
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={d.collection.favorite}
                          onChange={(e) =>
                            edit({
                              collection: {
                                ...d.collection,
                                favorite: e.target.checked,
                              },
                            })
                          }
                        />
                        加入我的收藏
                      </label>
                      {d.local && (
                        <>
                          <hr />
                          <p>
                            轻量归档会移除库内原文及配图，保留译文、题录、笔记和知识点。收件箱导入后不再保留原件，数据库备份无法找回附件，请先另存原件。
                          </p>
                          <button
                            className="outline"
                            disabled={dirty || busy || !!d.release_blocker}
                            onClick={async () => {
                              if (
                                confirm(
                                  "确认移除库内原文及配图？这可能是仅存的原件，数据库备份无法找回附件，请确认已另存原件或可重新获取。",
                                )
                              )
                                await write(() =>
                                  api(
                                    "papers/" +
                                      d.id +
                                      "/release?version=" +
                                      d.version,
                                    {},
                                  ),
                                );
                            }}
                          >
                            轻量归档
                          </button>
                          {(dirty || d.release_blocker) && (
                            <p className="attention">
                              {dirty ? "请先保存或取消修改" : d.release_blocker}
                            </p>
                          )}
                        </>
                      )}
                    </>
                  )}
                </>
              )}
            </div>
          </div>
          <footer className={editing ? "" : "cardFooter"}>
            {!editing && (
              <button
                className="outline danger"
                disabled={busy || !!locked}
                title={locked || "删除文献，可从回收站还原"}
                onClick={moveToTrash}
              >
                <Trash2 />
                移入回收站
              </button>
            )}
            {busy ? (
              <span>{removing ? "正在移入回收站…" : "正在保存…"}</span>
            ) : error ? (
              <span className="error">{error}</span>
            ) : (
              <span>
                {dirty
                  ? "有未保存的修改"
                  : saved
                    ? "已保存"
                    : (!editing && locked) || "记录版本 " + d.version}
              </span>
            )}
            {duplicate ? (
              <div className="actions">
                <button
                  className="outline"
                  disabled={busy}
                  onClick={() => {
                    setDuplicate(null);
                    E("");
                  }}
                >
                  返回编辑
                </button>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => void save(duplicate)}
                >
                  确认合并
                </button>
              </div>
            ) : editing ? (
              <div className="actions">
                <button
                  className="outline"
                  disabled={busy}
                  onClick={() => {
                    if (canDiscard(dirty)) finishEdit(committed, false);
                  }}
                >
                  取消
                </button>
                <button
                  className="primary"
                  disabled={!dirty || busy}
                  onClick={() => void save()}
                >
                  <Check />
                  保存修改
                </button>
              </div>
            ) : (
              <button
                className="primary"
                disabled={busy}
                onClick={() => {
                  S(false);
                  setEditing(true);
                }}
              >
                <Pencil />
                编辑
              </button>
            )}
          </footer>
        </>
      )}
      {viewer && (
        <Modal wide title={viewer.title} close={() => view(null)}>
          <iframe
            title={viewer.title}
            className="sourceViewer"
            src={viewer.src}
          />
        </Modal>
      )}
    </Modal>
  );
}

export function ReflectionEdit({
  entry,
  close,
  done,
}: {
  entry: Reflection;
  close: () => void;
  done: () => void;
}) {
  const [history, showHistory] = useState(false);
  const [v, V] = useState(entry),
    [busy, setBusy] = useState(false),
    [error, E] = useState("");
  useDraftProtection(JSON.stringify(v) !== JSON.stringify(entry));
  const cancel = () => {
    if (!busy && canDiscard(JSON.stringify(v) !== JSON.stringify(entry)))
      close();
  };
  return (
    <Modal title={v.category} close={cancel}>
      {history ? (
        <HistoryPanel
          current={entry}
          close={() => showHistory(false)}
          restored={done}
        />
      ) : (
        <form
          className="body"
          inert={busy}
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            const { id, version, ...data } = v;
            try {
              await api(
                "reflections" +
                  (id ? "?rid=" + id + "&version=" + version : ""),
                {
                  ...data,
                  papers: data.papers
                    .map((p) => p.trim().toUpperCase())
                    .filter(Boolean),
                },
              );
              done();
            } catch (e: any) {
              E(e.message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <Field
            area
            required
            label="内容"
            value={v.text}
            change={(text) => V({ ...v, text })}
          />
          <Field
            required
            label="关联文献编号"
            placeholder="L000001，L000002"
            value={v.papers.join("，")}
            change={(x) => V({ ...v, papers: x.split(/[,，]/) })}
          />
          <div className="cols">
            <Field
              label="提出者"
              value={v.origin}
              change={(origin) => V({ ...v, origin })}
            />
            <Select
              label="状态"
              value={v.status}
              items={
                v.category === "科学问题"
                  ? ["未解决", "部分解决", "已解决"]
                  : ["待探索", "已采纳", "暂时搁置"]
              }
              change={(status) => V({ ...v, status })}
            />
          </div>
          <Field
            area
            label="进展与依据"
            value={v.progress}
            change={(progress) => V({ ...v, progress })}
          />
          {error && <p className="error">{error}</p>}
          <div className="actions">
            <button className="primary">保存记录</button>
            {entry.id && (
              <button
                className="outline"
                type="button"
                disabled={JSON.stringify(v) !== JSON.stringify(entry)}
                onClick={() => showHistory(true)}
              >
                版本历史
              </button>
            )}
            <button type="button" className="outline" onClick={cancel}>
              取消
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
