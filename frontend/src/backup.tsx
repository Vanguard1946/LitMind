import { Brand } from "./brand";
import { useEffect, useState, useRef, ReactNode } from "react";
import {
  HardDrive,
  DatabaseBackup,
  FolderOpen,
  ShieldCheck,
} from "lucide-react";
import { api, desktop } from "./api";
import { Modal } from "./components";

type Inventory = {
  home: string;
  base: string;
  count: number;
  active: string;
  generation: string;
  libraries: string[];
  folder: string;
  backups: { file: string; bytes: number; modified: number }[];
};
type Check = {
  checked: number;
  issues: {
    id: string;
    role: string;
    reason: string;
    path: string;
    alternate?: string;
  }[];
};
type Preview = Check & {
  file: string;
  digest: string;
  created: string;
  format: number;
  papers: number;
  trash: number;
  reflections: number;
  target: string;
  blocked: boolean;
  reason?: string;
  added: string[];
  removed: string[];
  changed: string[];
};
const size = (n: number) =>
  n < 1048576 ? Math.ceil(n / 1024) + " KB" : (n / 1048576).toFixed(1) + " MB";

function Choose({ offline = false }: { offline?: boolean }) {
  const [path, setPath] = useState(""),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  async function run(task: () => Promise<void>) {
    setBusy(true);
    setMessage("");
    try {
      await task();
    } catch (e: any) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  function select(create: boolean) {
    const home = path.trim();
    if (
      !home ||
      !confirm(
        (create ? "在空目录创建文献库" : "打开已有文献库") +
          " · " +
          home +
          "？旧版库会按需升级，请先备份并退出旧服务。切换后需重新连接 MCP。",
      )
    )
      return;
    void run(async () => {
      await api("library", { home, create, confirmed: true });
      location.reload();
    });
  }
  return (
    <section inert={busy}>
      <h3>打开或创建文献库</h3>
      <p>
        {desktop
          ? "选择文件夹或粘贴完整路径。"
          : "粘贴文献库根目录的完整路径。"}
        已有库应包含 03_数据库，创建新库请使用空目录。
      </p>
      <label>
        文献库根目录
        <input
          value={path}
          onChange={(e) => setPath(e.target.value)}
          placeholder="选择或输入文献库根目录的完整路径"
        />
      </label>
      <div className="actions">
        {desktop && (
          <button
            className="outline"
            onClick={() =>
              void run(async () => {
                if (!window.pywebview?.api?.choose_folder)
                  throw new Error(
                    "文件夹选择器尚未就绪，请稍后再试或粘贴路径。",
                  );
                const value = await window.pywebview.api.choose_folder();
                if (value) setPath(value);
              })
            }
          >
            <FolderOpen />
            选择文件夹
          </button>
        )}
        <button
          className="primary"
          disabled={!path.trim()}
          onClick={() => select(false)}
        >
          打开已有库
        </button>
        <button
          className="outline"
          disabled={!path.trim()}
          onClick={() => select(true)}
        >
          创建新库
        </button>
      </div>
      {offline && (
        <details className="rescue">
          <summary>数据库丢失了？从备份恢复</summary>
          <p>
            可先离线校验可信
            ZIP，再新建空库，进入“备份与恢复”选择该文件。请保留原目录。
          </p>
          <input
            type="file"
            accept=".zip"
            aria-label="离线校验备份"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f)
                void run(async () => {
                  const body = new FormData();
                  body.append("file", f);
                  const r = await api("library/verify", body);
                  setMessage(
                    "校验通过 · " +
                      r.papers +
                      " 篇文献 · " +
                      r.reflections +
                      " 条随记",
                  );
                });
            }}
          />
        </details>
      )}
      <p role="status">{busy ? "正在处理…" : message}</p>
    </section>
  );
}
export function Startup({ children }: { children: ReactNode }) {
  const [error, set] = useState<string | null>(null);
  useEffect(() => {
    api("library")
      .then((r) => set(r.setup ? "setup" : r.error || ""))
      .catch((e) => set(e.message));
  }, []);
  if (error === null) return null;
  if (!error) return children;
  return (
    <div className="body setup">
      <Brand />
      {error !== "setup" && <p className="error">{error}</p>}
      <Choose offline />
    </div>
  );
}
function Report({ data }: { data: Check }) {
  return (
    <section className="note">
      <b>
        已核对 {data.checked} 个登记文件 · {data.issues.length} 项提示
      </b>
      {data.issues.map((i, n) => (
        <div key={n} className="fileRow">
          <span>
            {i.id} {i.role} · {i.reason}
            <small>
              {i.path}
              {i.alternate && " ↔ " + i.alternate}
            </small>
          </span>
        </div>
      ))}
    </section>
  );
}
export function BackupCenter({
  close,
  libraries,
}: {
  close: () => void;
  libraries: boolean;
}) {
  const [data, set] = useState<Inventory | null>(null),
    [preview, show] = useState<Preview | null>(null),
    [check, report] = useState<Check | null>(null);
  const [busy, wait] = useState(""),
    [msg, say] = useState("");
  const input = useRef<HTMLInputElement>(null);
  async function load() {
    set(await api("backups"));
  }
  useEffect(() => {
    load().catch((e) => say(e.message));
  }, []);
  async function run(text: string, task: () => Promise<void>) {
    wait(text);
    say("");
    try {
      await task();
    } catch (e: any) {
      say(e.message);
    } finally {
      wait("");
    }
  }
  function backup() {
    if (
      !data ||
      !confirm(
        "确认备份数据库？\n" +
          data.home +
          "\n将保存题录、私人笔记、讨论、随记、历史和附件登记。PDF、MD、图片及译文文件需要另行备份。",
      )
    )
      return;
    void run("正在备份并复验数据库…", async () => {
      const r = await api("backup", {});
      await load();
      say("数据库备份校验通过 · " + r.file);
    });
  }
  function restore() {
    if (
      !preview ||
      preview.blocked ||
      !confirm(
        "确认用此可信备份恢复数据库？\n" +
          preview.target +
          "\n将先备份当前记录，再回退数据库。附件保持原位，已删除的文件无法找回。请重新连接 MCP。",
      )
    )
      return;
    void run("正在保护当前记录并恢复数据库…", async () => {
      const r = await api("backups/restore", {
        file: preview.file,
        digest: preview.digest,
        confirmed: true,
      });
      alert(
        "恢复成功。恢复前快照已保存在 05_备份 / " +
          r.before +
          "。请重新连接 MCP。",
      );
      location.reload();
    });
  }
  return (
    <Modal
      wide
      title={libraries ? "文献库管理" : "备份与恢复"}
      close={() => {
        if (!busy) close();
      }}
    >
      <div className="body manager" inert={!!busy}>
        {data && (
          <div className="activePath">
            <HardDrive />
            <span>
              当前文献库 · {data.count} 篇文献<small>{data.home}</small>
              {data.home !== data.base && <small>根目录 · {data.base}</small>}
            </span>
          </div>
        )}
        {libraries ? (
          <>
            <Choose />
            {data && data.libraries.length > 1 && (
              <>
                <h3>当前根目录下的库</h3>
                {data.libraries.map((id) => (
                  <div className="fileRow" key={id}>
                    <b>{id === "original" ? "原始库" : id}</b>
                    {data.active === id ? (
                      <span>当前使用</span>
                    ) : (
                      <button
                        className="outline"
                        onClick={() => {
                          if (
                            confirm(
                              "切换到 " +
                                id +
                                "？两个库分别保存，切换后请重新连接 MCP。",
                            )
                          )
                            void run("正在切换…", async () => {
                              await api("backups/switch", {
                                library: id,
                                generation: data.generation,
                                confirmed: true,
                              });
                              location.reload();
                            });
                        }}
                      >
                        切换到此库
                      </button>
                    )}
                  </div>
                ))}
              </>
            )}
          </>
        ) : preview ? (
          <>
            <section className="note">
              <b>
                <ShieldCheck />
                备份校验通过 ·{" "}
                {preview.format === 1
                  ? "旧版完整包，仅提取数据库"
                  : "数据库快照"}
              </b>
              <p>
                {preview.file} · {new Date(preview.created).toLocaleString()}
              </p>
              <h3>
                {preview.papers} 篇文献 · {preview.trash} 篇在回收站 ·{" "}
                {preview.reflections} 条随记
              </h3>
              <p>恢复目标 · {preview.target}</p>
              {(
                [
                  ["将移除", preview.removed],
                  ["将回退", preview.changed],
                  ["将重新出现", preview.added],
                ] as const
              ).map(([label, ids]) => (
                <details key={label}>
                  <summary>
                    {label} · {ids.length} 条记录
                  </summary>
                  <p>{ids.join("、") || "无"}</p>
                </details>
              ))}
              <p>
                恢复前将自动备份当前数据库。恢复不会移动或删除任何附件，也无法找回已删除的文件。
              </p>
              {preview.blocked && <p className="error">{preview.reason}</p>}
            </section>
            <Report data={preview} />
            <div className="actions">
              <button
                className="outline"
                onClick={() => {
                  show(null);
                  say("");
                }}
              >
                返回列表
              </button>
              <button
                className="primary"
                disabled={preview.blocked}
                onClick={restore}
              >
                恢复数据库
              </button>
            </div>
          </>
        ) : (
          data && (
            <>
              <div className="actions">
                <button className="primary" onClick={backup}>
                  <DatabaseBackup />
                  备份数据库
                </button>
                <button
                  className="outline"
                  onClick={() =>
                    void run("核对原文、译文及回收站…", async () =>
                      report(await api("attachments/check", {})),
                    )
                  }
                >
                  核对附件
                </button>
                <button
                  className="outline"
                  onClick={() => input.current?.click()}
                >
                  <FolderOpen />
                  选择备份 ZIP
                </button>
                <input
                  hidden
                  ref={input}
                  type="file"
                  accept=".zip"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    e.target.value = "";
                    if (!f) return;
                    const body = new FormData();
                    body.append("file", f);
                    void run("正在校验并预览…", async () => {
                      show(await api("backups/import", body));
                      await load();
                    });
                  }}
                />
              </div>
              <p>数据库备份含私人笔记，不含原文、译文和配图。请另存附件。</p>
              {check && <Report data={check} />}
              <div className="fileRow">
                <span>
                  备份位置<small>{data.folder}</small>
                </span>
                <button
                  className="link"
                  onClick={() => void run("刷新中…", load)}
                >
                  刷新列表
                </button>
              </div>
              {!data.backups.length && <p>还没有备份。</p>}
              {data.backups.map((b) => (
                <div className="fileRow" key={b.file}>
                  <span>
                    <b>{b.file}</b>
                    <small>
                      {new Date(b.modified * 1000).toLocaleString()} ·{" "}
                      {size(b.bytes)}
                    </small>
                  </span>
                  {b.file.endsWith("-INCOMPLETE.zip") ? (
                    <span className="attention">不完整，仅供抢救</span>
                  ) : (
                    <button
                      className="outline"
                      onClick={() =>
                        void run("正在校验和对比…", async () =>
                          show(
                            await api(
                              "backups/verify?name=" +
                                encodeURIComponent(b.file),
                              {},
                            ),
                          ),
                        )
                      }
                    >
                      校验并预览
                    </button>
                  )}
                </div>
              ))}
            </>
          )
        )}
      </div>
      <footer>
        <span className="feedback" role="status">
          {busy ||
            msg ||
            (libraries ? "切换后请重新连接 MCP" : "仅恢复数据库，附件保持原位")}
        </span>
        <button className="outline" disabled={!!busy} onClick={close}>
          完成
        </button>
      </footer>
    </Modal>
  );
}
