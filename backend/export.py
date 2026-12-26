def markdown(d, reflections, *, private=False):
    m, r, p = d["meta"], d["reading"], d["personal"]
    lines = [
        f"# {d['id']} · {m['title']}",
        m["title_zh"],
        "**原文版本待复核，引用前请核实页码、图号和结论。**"
        if d.get("review_required")
        else "",
        " · ".join(
            filter(None, [m["authors"], m["source"], m["year"], m["issue"], m["kind"]])
        ),
        "https://doi.org/" + m["doi"] if m["doi"] else "",
        m["discipline"] + " · " + " / ".join(m["keywords"]),
        f"AI {r['status']} · "
        + (f"个人{p['status']} · " if private else "")
        + (
            " + ".join(
                s
                for s, available in [("MD", d["has_md"]), ("PDF", d["has_pdf"])]
                if available
            )
            or "需要下载"
        ),
        "## 原始摘要",
        m["abstract"] or "未收录",
        "## 阅读范围与建议",
        r["scope"],
        r["grade"] + " " + r["reason"],
        "## 知识点",
    ]
    for point in r["points"]:
        lines += [
            f"- **{point['category']}** {point['text']}（{point['location']}） {' / '.join(point['uses'])}"
        ]
    if not private:
        return "\n\n".join(x for x in lines if x.strip()) + "\n"
    lines += [
        "## 综合精读笔记",
        p["notes"],
        "## 讨论结论",
        d["discussion"],
        "## 问题与灵感",
    ]
    for item in reflections:
        if d["id"] in item["papers"]:
            lines += [
                f"- {item['category']} · {item['origin']} · {item['status']} — {item['text']}",
                item["progress"],
            ]
    return "\n\n".join(x for x in lines if x.strip()) + "\n"
