import { Brand } from "./brand";
import { BackupCenter, Startup } from "./backup";
import { BatchBar, RecycleBin } from "./management";
import { createRoot } from "react-dom/client";
import { useState, useRef, useEffect } from "react";
import {
  Library,
  Trash2,
  DatabaseBackup,
  ListChecks,
  Square,
  SquareCheck,
  BookOpen,
  Bookmark,
  Search,
  Plus,
  HardDrive,
  Lightbulb,
  Clock3,
  MessageCircleQuestion,
  ArrowUpDown,
  FileText,
  Menu,
  Check,
  RefreshCw,
  Layers,
  ChevronRight,
  FolderDown,
  FileQuestion,
} from "lucide-react";
import { api, upload, uploadFolder, Paper, Reflection, Point } from "./api";
import { Add, Details, Drop, ReflectionEdit } from "./components";
import "./style.css";

const nav = [
  { name: "全部文献", icon: Library, filter: true },
  {
    name: "待 AI 粗读",
    icon: Clock3,
    filter: true,
  },
  {
    name: "待补原文",
    icon: FileQuestion,
    filter: true,
  },
  {
    name: "推荐精读",
    icon: Layers,
    filter: true,
  },
  {
    name: "已精读",
    icon: BookOpen,
    filter: true,
  },
  {
    name: "我的收藏",
    icon: Bookmark,
    filter: true,
  },
  { name: "科学问题", icon: MessageCircleQuestion },
  { name: "科研灵感", icon: Lightbulb },
  { name: "知识点", icon: FileText },
];

function Landscape() {
  return (
    <svg className="terrain" viewBox="0 0 420 175" aria-hidden="true">
      <defs>
        <linearGradient id="fade">
          <stop offset="0" stopColor="#fff" stopOpacity="0" />
          <stop offset=".24" stopColor="white" />
          <stop offset=".78" stopColor="white" />
          <stop offset="1" stopColor="white" stopOpacity="0" />
        </linearGradient>
        <mask id="ridge">
          <rect width="420" height="175" fill="url(#fade)" />
        </mask>
      </defs>
      <g mask="url(#ridge)">
        <circle cx="268" cy="57" r="30" fill="#e7ad68" />
        {[0, 1, 2].map((i) => (
          <g key={i}>
            {Array.from({ length: 26 }, (_, j) => {
              const y = i * 21 + j * 1.65;
              const path =
                i === 0
                  ? "M0 75 L65 62 L91 67 L115 51 L124 52 L165 20 L197 41 L209 40 L250 69 L299 55 L324 59 L360 45 L428 74"
                  : i === 1
                    ? "M0 68 L50 46 L70 48 L117 30 L153 52 L180 56 L209 73 L256 61 L290 40 L314 28 L330 36 L346 37 L425 61"
                    : "M0 44 Q45 28 106 62 T230 51 T341 54 T425 47";
              return (
                <path
                  key={j}
                  d={path}
                  transform={"translate(0," + y + ")"}
                  stroke={["#83afa6", "#428278", "#165b53"][i]}
                  fill={j === 0 ? "#fbfcf9" : "none"}
                  strokeWidth=".88"
                />
              );
            })}
          </g>
        ))}
      </g>
    </svg>
  );
}
function App() {
  const [points, K] = useState<{
    total: number;
    items: (Point & {
      title: string;
      paper_id: string;
      point_index: number;
      version: number;
      review_required: boolean;
    })[];
  }>({ total: 0, items: [] });
  const [manager, manage] = useState<"trash" | "backup" | "library" | null>(
    null,
  );
  const [batch, toggleBatch] = useState(false);
  const [selection, select] = useState<Paper[]>([]);
  const isPicked = (p: Paper) => selection.some((x) => x.id === p.id);
  function pick(p: Paper) {
    select(
      isPicked(p) ? selection.filter((x) => x.id !== p.id) : [...selection, p],
    );
  }
  function endBatch() {
    toggleBatch(false);
    select([]);
  }
  const [offset, O] = useState(0);
  const [list, P] = useState<Paper[]>([]);
  const [refList, R] = useState<Reflection[]>([]);
  const [total, setTotal] = useState(0);
  const [overview, setOverview] = useState<{
    counts: Record<string, number>;
    active?: string;
    disciplines: string[];
  }>({ counts: {}, disciplines: [] });
  const [revision, reload] = useState(0);
  const [menu, show] = useState(false),
    [tab, T] = useState(0),
    [q, Q] = useState(""),
    [sort, S] = useState(false),
    [local, L] = useState(""),
    [group, G] = useState("");
  const [add, A] = useState<number | null>(null),
    [current, D] = useState<Paper | null>(null),
    [entry, E] = useState<Reflection | null>(null);
  const [msg, B] = useState(""),
    [working, W] = useState(false),
    [ready, H] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => select([]), [q, local, group, tab]);
  const refresh = () => reload((x) => x + 1);
  useEffect(() => {
    let live = true;
    api("overview")
      .then((x) => {
        if (live) setOverview(x);
      })
      .catch((e) => {
        if (live) B(e.message);
      });
    return () => {
      live = false;
    };
  }, [revision]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "k") {
        e.preventDefault();
        input.current?.focus();
      }
    };
    document.addEventListener("keydown", key);
    window.addEventListener("focus", refresh);
    return () => {
      document.removeEventListener("keydown", key);
      window.removeEventListener("focus", refresh);
    };
  }, []);
  const filter = nav[tab].filter;
  const isKnowledge = nav[tab].name === "知识点";
  const open = (id: string, index?: number, version?: number) =>
    api("papers/" + id)
      .then((d: Paper) => {
        if (index !== undefined && (version !== d.version || d.id !== id)) {
          B("记录已更新，请重新选择知识点");
          return refresh();
        }
        D({ ...d, match_point: index });
      })
      .catch((e) => B(e.message));
  useEffect(() => {
    let live = true;
    const section = nav[tab].name;
    const params = new URLSearchParams({ q, offset: String(offset) });
    const endpoint = filter
      ? "papers"
      : isKnowledge
        ? "knowledge"
        : "reflection-page";
    if (filter) {
      params.set("section", section);
      params.set("source", local);
      params.set("discipline", group);
      params.set("sort_year", String(sort));
    } else {
      params.set("category", isKnowledge ? group : section);
      if (isKnowledge) params.set("use", local);
    }
    H(false);
    const timer = setTimeout(
      () =>
        api(endpoint + "?" + params)
          .then((x) => {
            if (!live) return;
            if (offset && x.total <= offset) {
              O(Math.max(0, Math.floor((x.total - 1) / 50) * 50));
              return;
            }
            if (filter) P(x.items);
            else if (isKnowledge) K(x);
            else R(x.items);
            setTotal(x.total);
            H(true);
          })
          .catch((e) => {
            if (live) B(e.message);
          }),
      q.trim() ? 170 : 0,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [tab, q, group, local, sort, offset, revision]);
  function pageTo(next: number) {
    O(next);
    window.scrollTo(0, 0);
  }
  function switchTo(i: number) {
    if (tab === i && !q && !group && !local && !offset) {
      show(false);
      refresh();
      return;
    }
    endBatch();
    P([]);
    R([]);
    K({ items: [], total: 0 });
    H(false);
    T(i);
    Q("");
    G("");
    L("");
    O(0);
    show(false);
  }
  function done(d: any) {
    A(null);
    D(d.paper);
    refresh();
    B(
      d.warning ||
        (d.result === "duplicate"
          ? "已在库中，打开已有卡片"
          : "已收录，请核对文献信息"),
    );
  }
  async function receive(files: File[], folder = false) {
    if (!files.length || working) return;
    A(null);
    W(true);
    if (folder) {
      B("正在导入 MD 文件夹…");
      try {
        done(await uploadFolder(files));
      } catch (e: any) {
        B(e.message);
      } finally {
        W(false);
      }
      return;
    }
    let added = 0,
      duplicate = 0,
      last,
      failures: string[] = [];
    for (const f of files) {
      B("正在导入 " + f.name);
      try {
        last = await upload(f);
        if (last.result === "duplicate") duplicate++;
        else added++;
      } catch (e: any) {
        failures.push(f.name + " · " + e.message);
      }
    }
    W(false);
    if (files.length === 1 && last) {
      done(last);
      return;
    }
    B([added + " 篇已导入，" + duplicate + " 篇重复", ...failures].join(" / "));
    refresh();
  }
  return (
    <div className="layout">
      {menu && <div className="scrim" onClick={() => show(false)} />}
      <aside className={menu ? "expanded" : ""}>
        <Brand />
        {nav.map(({ name, icon: Icon }, i) => (
          <div key={i}>
            {(i === 0 || name === "科学问题") && (
              <small>{i === 0 ? "我的文库" : "研究随记"}</small>
            )}
            <button
              className={"nav " + (i === tab ? "active" : "")}
              onClick={() => switchTo(i)}
            >
              <Icon />
              {name}
              <span>{overview.counts[name] ?? 0}</span>
            </button>
          </div>
        ))}
        <div className="bottom">
          <button className="nav" onClick={() => A(2)}>
            <FolderDown />
            收件箱
          </button>
          <button
            className="nav"
            onClick={() => {
              show(false);
              manage("library");
            }}
            disabled={working}
          >
            <HardDrive />
            文献库管理
          </button>
          <button
            className="nav"
            onClick={() => {
              show(false);
              manage("backup");
            }}
          >
            <DatabaseBackup />
            备份与恢复
          </button>
          <button
            className="nav"
            onClick={() => {
              show(false);
              manage("trash");
            }}
          >
            <Trash2 />
            回收站<span>{overview.counts["回收站"] ?? 0}</span>
          </button>
          <div className="status">
            <i className={ready ? "live" : ""} />
            {overview.active && overview.active !== "original" ? (
              <button
                className="link"
                title={overview.active}
                onClick={() => manage("backup")}
              >
                恢复库 · {overview.active.slice(-5)}
              </button>
            ) : ready ? (
              "本地文献库"
            ) : (
              "正在连接"
            )}
            <span>v0.3.0-dev</span>
          </div>
        </div>
      </aside>
      <main>
        <header>
          <button
            className="icon hamburger"
            onClick={() => show(true)}
            aria-label="导航"
          >
            <Menu />
          </button>
          <div className="search">
            <Search />
            <input
              ref={input}
              placeholder={
                filter
                  ? "搜索标题、作者、关键词或知识点"
                  : isKnowledge
                    ? "搜索知识点或文献标题"
                    : "搜索随记或文献编号"
              }
              value={q}
              onChange={(e) => {
                O(0);
                Q(e.target.value);
              }}
            />
            {q ? (
              <button
                onClick={() => {
                  Q("");
                  O(0);
                }}
              >
                清除
              </button>
            ) : (
              <kbd>Ctrl K</kbd>
            )}
          </div>
          <button className="icon" onClick={refresh} title="刷新文献库">
            <RefreshCw />
          </button>
          <button className="primary" onClick={() => A(0)} disabled={working}>
            <Plus />
            添加文献
          </button>
        </header>
        <div className="content">
          <div className="heading">
            <h1>{nav[tab].name}</h1>
            <div className="count">
              {ready ? total + (filter ? " 篇" : " 条") : "…"}
            </div>
            {filter && !batch && !!overview.counts["全部文献"] && (
              <button className="outline" onClick={() => toggleBatch(true)}>
                <ListChecks />
                批量处理
              </button>
            )}
            {!filter && !isKnowledge && (
              <button
                className="outline"
                onClick={() =>
                  E({
                    category: nav[tab].name,
                    status: nav[tab].name === "科学问题" ? "未解决" : "待探索",
                    text: "",
                    origin: "本人",
                    progress: "",
                    papers: [],
                  })
                }
              >
                <Plus />
                新增记录
              </button>
            )}
          </div>
          {isKnowledge && (
            <>
              <div className="filters">
                <select
                  aria-label="知识类型"
                  value={group}
                  onChange={(e) => {
                    O(0);
                    G(e.target.value);
                  }}
                >
                  <option value="">全部类型</option>
                  {[
                    "理论与机制",
                    "研究方法",
                    "研究结论",
                    "公式与模型",
                    "数据与参数",
                    "研究问题与局限",
                  ].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
                <select
                  aria-label="用途"
                  value={local}
                  onChange={(e) => {
                    O(0);
                    L(e.target.value);
                  }}
                >
                  <option value="">全部用途</option>
                  <option>创新点</option>
                  <option>候选引用</option>
                  <option>方法借鉴</option>
                </select>
              </div>
              {points.items.map((p, i) => (
                <section className="note" key={i}>
                  <b>{p.category}</b>{" "}
                  {p.uses.map((x) => (
                    <span className="tag" key={x}>
                      {x}
                    </span>
                  ))}
                  <h3>{p.text}</h3>
                  {p.review_required && (
                    <p className="attention">原文版本待复核</p>
                  )}
                  <button
                    className="link"
                    onClick={() => open(p.paper_id, p.point_index, p.version)}
                  >
                    {p.paper_id} · {p.title} · {p.location}
                  </button>
                </section>
              ))}
              {!points.items.length && (
                <section className="empty">
                  <FileText />
                  <h3>没有匹配的知识点</h3>
                  <p>在文献卡片的「粗读与知识点」里添加阅读成果。</p>
                </section>
              )}
            </>
          )}
          {filter ? (
            <>
              <div className="filters">
                <select
                  aria-label="学科"
                  value={group}
                  onChange={(e) => {
                    O(0);
                    G(e.target.value);
                  }}
                >
                  <option value="">全部学科</option>
                  {overview.disciplines.filter(Boolean).map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
                <select
                  aria-label="原文"
                  value={local}
                  onChange={(e) => {
                    O(0);
                    L(e.target.value);
                  }}
                >
                  <option value="">原文状态</option>
                  <option>有原文</option>
                  <option>需要下载</option>
                  <option>版本待复核</option>
                </select>
                <button
                  onClick={() => {
                    O(0);
                    S(!sort);
                  }}
                >
                  <ArrowUpDown />
                  {sort ? "发表年份" : "最近更新"}
                </button>
              </div>
              {batch && (
                <BatchBar
                  selected={selection}
                  page={ready ? list : []}
                  change={select}
                  close={endBatch}
                  refresh={refresh}
                />
              )}
              {list.length ? (
                <div className="table">
                  <div className="titles">
                    <span>文献信息</span>
                    <span>阅读进度</span>
                    <span>原文</span>
                    <span>推荐</span>
                  </div>
                  {list.map((p) => (
                    <button
                      key={p.id}
                      className={"paper" + (batch ? " selectable" : "")}
                      aria-pressed={batch ? isPicked(p) : undefined}
                      disabled={batch && !ready}
                      onClick={() =>
                        batch ? pick(p) : open(p.id, p.match_point, p.version)
                      }
                    >
                      <div className="entry">
                        <span className="doc">
                          {batch ? (
                            isPicked(p) ? (
                              <SquareCheck />
                            ) : (
                              <Square />
                            )
                          ) : (
                            <FileText />
                          )}
                        </span>
                        <div>
                          <strong>{p.meta.title}</strong>
                          <p>
                            {[p.id, p.meta.authors, p.meta.year, p.meta.source]
                              .filter(Boolean)
                              .join("  ·  ")}
                          </p>
                          {p.match && <p className="match">{p.match}</p>}
                          {p.needs_citation_pdf && (
                            <p className="attention">旧版保护记录待补 PDF</p>
                          )}
                          {p.review_required && (
                            <p className="attention">原文版本待复核</p>
                          )}
                          <div className="tags">
                            {p.meta.keywords.slice(0, 5).map((x) => (
                              <span className="tag" key={x}>
                                {x}
                              </span>
                            ))}
                          </div>
                        </div>
                      </div>
                      <div className="progress">
                        <span>AI {p.reading.status}</span>
                        <p>个人{p.personal.status}</p>
                      </div>
                      <span className={p.local ? "ok" : "dim"}>
                        {p.has_md
                          ? p.has_pdf
                            ? "MD + PDF"
                            : "MD"
                          : p.has_pdf
                            ? "PDF"
                            : "需下载"}
                        {p.translation?.registered && (
                          <small>
                            {p.translation.missing ? "译文待补" : "有译文"}
                          </small>
                        )}
                      </span>
                      <b>{p.reading.grade || "—"}</b>
                      <ChevronRight />
                    </button>
                  ))}
                </div>
              ) : !ready ? (
                <p>正在读取本地文献…</p>
              ) : !overview.counts["全部文献"] &&
                tab === 0 &&
                !q &&
                !local &&
                !group ? (
                <div className="welcome">
                  <Drop receive={receive}>
                    <Landscape />
                    <h2>从第一篇论文开始</h2>
                    <p>拖入 PDF，或选择含正文和图片的 MD 文件夹</p>
                  </Drop>
                  <button className="link" onClick={() => A(1)}>
                    没有原文？手动录入题录 <ChevronRight />
                  </button>
                </div>
              ) : (
                <section className="empty">
                  <Search />
                  <h3>
                    {q || local || group
                      ? "没有匹配的文献"
                      : "这个分组暂无文献"}
                  </h3>
                  <button className="link" onClick={() => switchTo(0)}>
                    返回全部文献
                  </button>
                </section>
              )}
            </>
          ) : (
            !isKnowledge && (
              <div>
                {!refList.length && (
                  <section className="empty">
                    <Lightbulb />
                    <h3>暂无{nav[tab].name}</h3>
                    <p>为读过的文献留下{nav[tab].name}，也可以关联多篇论文。</p>
                  </section>
                )}
                {refList.map((v) => (
                  <section key={v.id} className="note">
                    <div className="row">
                      <b>
                        {v.status} · {v.origin}
                      </b>
                      <button className="link" onClick={() => E(v)}>
                        编辑
                      </button>
                    </div>
                    <h3>{v.text}</h3>
                    <p>{v.progress}</p>
                    {v.papers.map((id) => (
                      <button key={id} onClick={() => open(id)} className="tag">
                        {id}
                      </button>
                    ))}
                  </section>
                ))}
              </div>
            )
          )}
          {ready && total > 50 && (
            <div className="pager">
              <button
                className="outline"
                disabled={!offset}
                onClick={() => pageTo(offset - 50)}
              >
                上一页
              </button>
              <span>
                第 {offset / 50 + 1} / {Math.ceil(total / 50)} 页
              </span>
              <button
                className="outline"
                disabled={offset + 50 >= total}
                onClick={() => pageTo(offset + 50)}
              >
                下一页
              </button>
            </div>
          )}
        </div>
      </main>
      {msg && (
        <div className="toast" role="status">
          {msg}
          <button onClick={() => B("")}>
            <Check />
          </button>
        </div>
      )}
      {manager === "trash" && (
        <RecycleBin close={() => manage(null)} refresh={refresh} />
      )}
      {(manager === "library" || manager === "backup") && (
        <BackupCenter
          libraries={manager === "library"}
          close={() => manage(null)}
        />
      )}
      {add !== null && (
        <Add
          refresh={refresh}
          mode={add}
          receive={receive}
          done={done}
          close={() => A(null)}
        />
      )}
      {current && (
        <Details paper={current} close={() => D(null)} refresh={refresh} />
      )}
      {entry && (
        <ReflectionEdit
          entry={entry}
          close={() => E(null)}
          done={() => {
            E(null);
            refresh();
          }}
        />
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <Startup>
    <App />
  </Startup>,
);
