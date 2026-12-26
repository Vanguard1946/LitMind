declare global {
  interface Window {
    chrome?: { webview?: unknown };
    pywebview?: { api: { choose_folder(): Promise<string | null> } };
  }
}
export const desktop = !!window.chrome?.webview;
export type Meta = {
  title: string;
  title_zh: string;
  authors: string;
  year: string;
  source: string;
  issue: string;
  kind: string;
  discipline: string;
  doi: string;
  abstract: string;
  keywords: string[];
};
export type Point = {
  category: string;
  text: string;
  uses: string[];
  location: string;
};
export type Paper = {
  id: string;
  version: number;
  meta: Meta;
  reading: {
    status: string;
    scope: string;
    grade: string;
    reason: string;
    points: Point[];
  };
  collection: { favorite: boolean; cited: boolean };
  personal: { status: string; notes: string };
  discussion: string;
  local: boolean;
  pages: number | null;
  has_pdf: boolean;
  has_md: boolean;
  translation?: {
    registered: boolean;
    has_pdf: boolean;
    has_md: boolean;
    pages: number | null;
    missing: boolean;
    missing_images?: string[];
  };
  queue: "" | "pending" | "missing";
  review_required: boolean;
  release_blocker: string;
  needs_citation_pdf: boolean;
  lost_images: string[];
  broken_links: string[];
  match_point?: number;
  point_count: number;
  match?: string;
};
export type Reflection = {
  id?: number;
  version?: number;
  category: string;
  text: string;
  papers: string[];
  status: string;
  origin: string;
  progress: string;
};
export const base: Meta = {
  title: "",
  title_zh: "",
  authors: "",
  year: "",
  source: "",
  issue: "",
  kind: "期刊论文",
  discipline: "",
  doi: "",
  abstract: "",
  keywords: [],
};
let generation: string | undefined;
export function fileLink(url: string) {
  return generation
    ? url +
        (url.includes("?") ? "&" : "?") +
        "generation=" +
        encodeURIComponent(generation)
    : url;
}
export async function api(url: string, data?: unknown, method?: string) {
  const opts: RequestInit = {
    method: method || (data !== undefined ? "POST" : "GET"),
    headers: { "X-LitMind": "1" },
  };
  if (generation)
    opts.headers = { ...opts.headers, "X-LitMind-Generation": generation };
  if (data instanceof FormData) opts.body = data;
  else if (data !== undefined) {
    opts.headers = { ...opts.headers, "Content-Type": "application/json" };
    opts.body = JSON.stringify(data);
  }
  const r = await fetch("/api/" + url, opts);
  const active = r.headers.get("X-LitMind-Generation");
  if (active && !generation) generation = active;
  if (
    active &&
    active !== generation &&
    !["backups/switch", "backups/restore", "library"].includes(url)
  )
    throw new Error("文献库已切换，请刷新页面");
  if (r.ok && r.headers.get("content-type") === "application/zip") {
    const href = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = href;
    a.download = "LitMind-cards.zip";
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(href), 30000);
    return {};
  }
  const result = await r.json().catch(() => null);
  if (!r.ok)
    throw Object.assign(new Error(result?.error || "无法读取本地文献库"), {
      duplicate: result?.duplicate,
    });
  return result;
}
function attachTarget(
  fd: FormData,
  target?: string,
  translationVersion?: number,
) {
  if (target) fd.append("target", target);
  if (translationVersion !== undefined) {
    fd.append("translation", "true");
    fd.append("version", String(translationVersion));
  }
}
export function upload(
  file: File,
  target?: string,
  translationVersion?: number,
) {
  const fd = new FormData();
  fd.append("file", file);
  attachTarget(fd, target, translationVersion);
  return api("pdf", fd);
}
export function uploadFolder(
  files: File[],
  target?: string,
  translationVersion?: number,
) {
  const fd = new FormData();
  for (const f of files) {
    if (
      !/\.(md|png|jpe?g|gif|bmp|webp|tiff?|pdf)$/i.test(f.name) ||
      /_(layout|span|model|line_sort)\.pdf$/i.test(f.name)
    )
      continue;
    fd.append("files", f);
    fd.append("paths", f.webkitRelativePath);
  }
  if (!fd.has("files")) throw new Error("未找到可导入的文献文件");
  attachTarget(fd, target, translationVersion);
  return api("md-folder", fd);
}
