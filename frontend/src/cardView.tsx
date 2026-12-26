import { useEffect, useRef, useState, ReactNode } from "react";
import { Paper } from "./api";

export function CardTitle({ title }: { title: string }) {
  const [expanded, expand] = useState(false);
  const [long, setLong] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const el = heading.current!;
    const observer = new ResizeObserver(() => {
      if (!expanded) setLong(el.scrollHeight > el.clientHeight + 1);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [expanded, title]);
  return (
    <>
      <h2 ref={heading} className={expanded ? "expandedTitle" : ""}>
        {title}
      </h2>
      {long && (
        <button
          className="link titleToggle"
          aria-expanded={expanded}
          onClick={() => expand(!expanded)}
        >
          {expanded ? "收起标题" : "展开标题"}
        </button>
      )}
    </>
  );
}

export function CardView({ paper, tab }: { paper: Paper; tab: number }) {
  const hit = useRef<HTMLElement>(null);
  useEffect(() => {
    hit.current?.scrollIntoView({ block: "center" });
  }, [tab, paper.match_point]);
  const { meta: m, reading: r, personal, collection } = paper;
  const item = (label: string, value: ReactNode) => (
    <div>
      <dt>{label}</dt>
      <dd>{value || <span className="dim">未填写</span>}</dd>
    </div>
  );
  if (tab === 0)
    return (
      <dl className="cardInfo">
        {item("中文译名", m.title_zh)}
        {item("作者", m.authors)}
        {item("年份", m.year)}
        {item("期刊或来源", m.source)}
        {item("卷期与页码", m.issue)}
        {item("文献类型", m.kind)}
        {item("学科分类", m.discipline)}
        {item("DOI", m.doi)}
        {item(
          "关键词",
          m.keywords.length ? (
            <div className="tags">
              {m.keywords.map((word, i) => (
                <span key={i} className="tag">
                  {word}
                </span>
              ))}
            </div>
          ) : null,
        )}
        {item("原始摘要", m.abstract)}
      </dl>
    );
  if (tab === 1)
    return (
      <>
        <dl className="cardInfo">
          {item("AI 阅读状态", r.status)}
          {item("精读推荐", r.grade || "未评级")}
          {item("实际阅读范围", r.scope)}
          {item("推荐理由", r.reason)}
        </dl>
        <h3 className="pointTitle">知识点 · {r.points.length}</h3>
        {r.points.map((p, i) => (
          <section
            ref={i === paper.match_point ? hit : undefined}
            className={i === paper.match_point ? "note hit" : "note"}
            key={i}
          >
            <b>
              {i + 1} · {p.category}
            </b>
            <p>{p.text}</p>
            <div className="dim">{p.location || "原文位置待核查"}</div>
            {p.uses.map((use) => (
              <span className="tag" key={use}>
                {use}
              </span>
            ))}
          </section>
        ))}
      </>
    );
  if (tab === 2)
    return (
      <dl className="cardInfo">
        {item("个人阅读状态", personal.status)}
        {item("综合精读笔记", personal.notes)}
        {item("重点疑问与讨论结论", paper.discussion)}
      </dl>
    );
  return (
    <dl className="cardInfo">
      {item(
        "原文状态",
        paper.has_md
          ? paper.has_pdf
            ? "MD 文件夹和 PDF"
            : "MD 文件夹"
          : paper.has_pdf
            ? "PDF"
            : "原文需要下载",
      )}
      {item(
        "我的译文",
        [
          paper.translation?.has_md && "MD 文件夹",
          paper.translation?.has_pdf && "PDF",
        ]
          .filter(Boolean)
          .join(" 和 ") ||
          (paper.translation?.registered ? "译文待补" : "未添加"),
      )}
      {item(
        "我的收藏",
        collection.cited
          ? "旧版永久保护"
          : collection.favorite
            ? "已收藏"
            : "未收藏",
      )}
    </dl>
  );
}

export function MergePreview({
  draft,
  target,
}: {
  draft: Paper;
  target: Paper;
}) {
  return (
    <div>
      <h3>相同 DOI · 合并预览</h3>
      <p>
        请确认两张卡片属于同一篇、同一版本。合并后保留 {target.id}，旧编号{" "}
        {draft.id} 将指向它。此操作无法在网页撤销。
      </p>
      <div className="cols">
        {[target, draft].map((p, i) => (
          <section key={p.id} className="note">
            <b>
              {i === 0 ? "保留的主卡" : "当前卡片及本次修改"} · {p.id}
            </b>
            <h3>{p.meta.title}</h3>
            <p>
              {[p.meta.authors, p.meta.year, p.meta.source, p.meta.issue]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <p>DOI {p.meta.doi}</p>
            <p>
              {[
                p.has_pdf && "PDF",
                p.has_md && "MD",
                p.translation?.registered && "译文",
                p.collection.cited && "旧版保护",
                p.collection.favorite && "已收藏",
                p.review_required && "待复核",
              ]
                .filter(Boolean)
                .join(" · ") || "无原文"}
            </p>
            <p>
              {p.reading.status} · {p.reading.points.length} 条知识点 ·{" "}
              {p.personal.notes.length} 字笔记 · {p.discussion.length} 字讨论
            </p>
          </section>
        ))}
      </div>
      <p>
        主卡已有的题录和评级优先，空项由当前卡补齐。合并关键词、知识点、笔记、讨论、随记关联和收藏状态。阅读进度保留较高一项，双方历史保留。两边都登记过同类原文或译文时会停止合并。
      </p>
    </div>
  );
}
