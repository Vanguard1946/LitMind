"""Queries and queue membership shared by the web, CLI and MCP clients."""

import json
import re
import unicodedata
from collections import Counter


def normalize(s):
    return unicodedata.normalize("NFKC", s).casefold()


def search_terms(query):
    """A PDF page is a single search term, independent of digits in a paper ID."""
    patterns = []
    for token in re.findall(r"pdf\s*\d+(?=\s|$)|\S+", normalize(query)):
        page = re.fullmatch(r"pdf\s*(\d+)", token)
        patterns.append(
            re.compile(r"pdf[ \t]*" + page[1] + r"(?!\d)" if page else re.escape(token))
        )
    return patterns


def evidence(point):
    return " ".join(
        [point["text"], point["location"], point["category"], *point["uses"]]
    )


def match_excerpt(segments, points, terms):
    """Prefer the best matching point when the remaining terms match the card."""
    shared = normalize("\n".join(segments))
    needed = [t for t in terms if not t.search(shared)]
    texts = [evidence(p) for p in points]
    if needed:
        all_points = normalize("\n".join(texts))
        if not all(t.search(all_points) for t in needed):
            return None
    hit = None
    score = (0, 0)
    for index, text in enumerate(texts):
        location = normalize(points[index]["location"])
        body = normalize(text)
        if not all(t.search(body) for t in needed):
            continue
        n_location = sum(bool(t.search(location)) for t in terms)
        n_total = sum(bool(t.search(body)) for t in terms)
        if (needed or n_location) and (n_total, n_location) > score:
            hit = index
            score = (n_total, n_location)
    if hit is not None:
        best = texts[hit]
    else:
        best = max(
            segments + texts,
            key=lambda x: sum(bool(t.search(normalize(x))) for t in terms),
        )
    start = min(m.start() for t in terms if (m := t.search(normalize(best))))
    result = {"match": best[max(0, start - 28) : start + 92]}
    if hit is not None:
        result["match_point"] = hit
    return result


def sections(d):
    yield "全部文献"
    if d.get("queue") == "pending":
        yield "待 AI 粗读"
    elif d.get("queue") == "missing":
        yield "待补原文"
    if d["reading"]["grade"] in ("S", "A"):
        yield "推荐精读"
    if d["personal"]["status"] == "已精读":
        yield "已精读"
    if any(d["collection"].values()):
        yield "我的收藏"
    if d["collection"]["cited"]:
        yield "正式引用"


def matches_source(d, source, section):
    return {
        "已引用待补 PDF": d["needs_citation_pdf"],
        "版本待复核": d["review_required"],
        "有原文": d["local"],
        "有译文": d["translation"]["has_md"] or d["translation"]["has_pdf"],
        "需要下载": d["needs_citation_pdf"]
        if section == "正式引用"
        else not d["local"],
    }.get(source, False)


def summary(d):
    d["meta"].pop("abstract")
    d["point_count"] = len(d["reading"].pop("points"))
    d["personal"].pop("notes")
    d.pop("discussion")
    d["reading"].pop("scope")
    return d


class Catalog:
    def pending(self, queue="pending"):
        if queue not in ("pending", "missing", "citation_pdf", "review"):
            raise ValueError("未知的阅读队列")
        return [
            d["id"]
            for d in self.search(limit=10000)["items"]
            if d["queue"] == queue
            or (queue == "citation_pdf" and d["needs_citation_pdf"])
            or (queue == "review" and d["review_required"])
        ]

    def overview(self):
        counts = Counter()
        groups = set()
        with self.session() as c:
            for row in c.execute(
                "select * from papers where merged_into is null and trashed_at is null"
            ):
                data = json.loads(row["data"])
                if row["review_required"] or data["reading"]["status"] in (
                    "未读全文",
                    "部分阅读",
                ):
                    data = self.describe(row, detail=False)
                counts.update(sections(data))
                counts["知识点"] += len(data["reading"]["points"])
                if data["meta"]["discipline"]:
                    groups.add(data["meta"]["discipline"])
            counts["回收站"] = c.execute(
                "select count(*) from papers where trashed_at is not null and not purged"
            ).fetchone()[0]
            for r in c.execute("select data from reflections"):
                counts[json.loads(r["data"])["category"]] += 1
        return {
            "counts": dict(counts),
            "disciplines": sorted(groups),
            "active": self.active,
        }

    def search(
        self,
        q="",
        limit=100,
        offset=0,
        *,
        section="全部文献",
        discipline="",
        source="",
        sort_year=False,
    ):
        terms = search_terms(q)
        items = []
        total = 0
        with self.session() as c:
            links = {}
            if terms:
                for r in c.execute(
                    "select id,merged_into from papers where merged_into is not null"
                ):
                    links.setdefault(f"L{r['merged_into']:06}", []).append(
                        f"L{r['id']:06}"
                    )
                for r in c.execute("select data from reflections"):
                    item = json.loads(r[0])
                    for pid in item["papers"]:
                        links.setdefault(pid, []).extend(
                            [item["text"], item["progress"]]
                        )
            sql = "select * from papers where merged_into is null and trashed_at is null order by updated desc,id desc"
            if (
                not terms
                and not source
                and not discipline
                and section == "全部文献"
                and not sort_year
            ):
                # A list query needs attachment checks only for the requested page.
                total = c.execute(
                    "select count(*) from papers where merged_into is null and trashed_at is null"
                ).fetchone()[0]
                for r in c.execute(sql + " limit ? offset ?", (limit, offset)):
                    items.append(summary(self.describe(r, detail=False)))
                return {"total": total, "items": items}
            rows = c.execute(sql)
            if sort_year:
                rows = sorted(
                    rows,
                    key=lambda r: json.loads(r["data"])["meta"]["year"],
                    reverse=True,
                )
            for r in rows:
                data = json.loads(r["data"])
                m, a = data["meta"], data["reading"]
                if discipline and m["discipline"] != discipline:
                    continue
                pid = f"L{r['id']:06}"
                if terms:
                    segments = [
                        pid,
                        m["title"],
                        m["title_zh"],
                        m["authors"],
                        m["doi"],
                        m["year"],
                        m["source"],
                        m["issue"],
                        a["scope"],
                        m["discipline"],
                        m["kind"],
                        *m["keywords"],
                        m["abstract"],
                        a["reason"],
                        data["personal"]["notes"],
                        data["discussion"],
                        *links.get(pid, []),
                    ]
                    haystack = normalize(
                        "\n".join(segments + [evidence(p) for p in a["points"]])
                    )
                    if not all(t.search(haystack) for t in terms):
                        continue
                detail = (
                    self.describe(r, detail=False)
                    if source or section in ("待 AI 粗读", "待补原文")
                    else None
                )
                if section not in sections(detail or data) or (
                    source and not matches_source(detail, source, section)
                ):
                    continue
                if offset <= total < offset + limit:
                    d = detail or self.describe(r, detail=False)
                    if terms:
                        d.update(match_excerpt(segments, a["points"], terms) or {})
                    items.append(summary(d))
                total += 1
        return {"total": total, "items": items}

    def knowledge(self, query="", category="", use="", offset=0, limit=30):
        """Only match text from the same point, with shared paper metadata."""
        terms = search_terms(query)
        hits = []
        total = 0
        with self.session() as c:
            for row in c.execute(
                "SELECT id,data,review_required,version FROM papers WHERE merged_into is null and trashed_at is null ORDER BY updated DESC,id DESC"
            ):
                doc = json.loads(row["data"])
                m = doc["meta"]
                pid = f"L{row['id']:06}"
                shared = [
                    pid,
                    m["title"],
                    m["title_zh"],
                    m["discipline"],
                    *m["keywords"],
                ]
                for index, point in enumerate(doc["reading"]["points"]):
                    if category and point["category"] != category:
                        continue
                    if use and use not in point["uses"]:
                        continue
                    text = normalize("\n".join([*shared, evidence(point)]))
                    if all(t.search(text) for t in terms):
                        total += 1
                        if not offset < total <= offset + limit:
                            continue
                        hits.append(
                            {
                                "paper_id": pid,
                                "title": m["title"],
                                "version": row["version"],
                                "point_index": index,
                                "review_required": bool(row["review_required"]),
                                **point,
                            }
                        )
        return {"total": total, "items": hits}
