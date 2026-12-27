"""Pure projections of one result. No JavaScript, remote resources or file paths."""

import csv
import io
import json
import re
from fractions import Fraction
from html import escape


def string(v):
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def table_csv(rows, columns, common):
    buf = io.StringIO(newline="")
    fields = list(dict.fromkeys([*common, *columns, *(k for row in rows for k in row)]))
    writer = csv.DictWriter(buf, fields)
    writer.writeheader()
    for row in rows:
        cells = {}
        for k, v in {**common, **row}.items():
            text = string(v)
            if text.lstrip().startswith(("=", "+", "-", "@")) and (
                k
                not in {
                    "value",
                    "numerator",
                    "display",
                    "raw_value",
                    "subtotal",
                    "positive",
                    "negative",
                    "residual",
                    "process_sum",
                    "share_percent",
                }
                or not re.fullmatch(r"-[0-9]+(?:[.][0-9]+|/[0-9]+)?", text)
            ):
                text = "'" + text
            cells[k] = text
        writer.writerow(cells)
    return b"\xef\xbb\xbf" + buf.getvalue().encode()


def tables(result):
    spec = result["declaration"]
    common = {
        k: spec[k] for k in ("study_id", "reference", "target", "profile", "scope")
    }
    common.update(
        input_sha256=result["input_sha256"],
        spec_sha256=result["spec_sha256"],
        comparison=result["comparison"],
        limitations=result["limitations"],
    )
    totals = []
    details = []
    for s in result["sides"]:
        for k in ("total", "energy", "water"):
            if k not in s:
                continue
            r = s[k]
            entry = dict(
                r,
                raw_value=r["raw"]["value"],
                raw_unit=r["raw"]["unit"],
                raw_limit=r["raw"]["limit"],
                context=spec["cases"][s["case_id"]],
            )
            if k == "total":
                entry.update(
                    {
                        f: s[f]
                        for f in [
                            "coverage",
                            "closure",
                            "gaps",
                            "threshold",
                            "origin",
                            "missing",
                            "extra",
                            "duplicates",
                        ]
                    }
                )
                for key in ("positive", "negative", "subtotal", "residual"):
                    entry[key] = s[key]["value"]
                    entry[key + "_status"] = s[key]["status"]
            totals.append(entry)
        if "intensity" in s:
            totals.append(
                dict(case_id=s["case_id"], metric_id="intensity", **s["intensity"])
            )
        for r in s.get("details", []):
            details.append(
                dict(
                    r,
                    raw_value=r["raw"]["value"],
                    raw_unit=r["raw"]["unit"],
                    raw_limit=r["raw"]["limit"],
                    coverage=s["coverage"],
                    closure=s["closure"],
                    residual=s["residual"]["value"],
                    share_percent=r["share"]["value"],
                    share_status=r["share"]["status"],
                    share_reasons=r["share"]["reason_codes"],
                    name=(r["process"] or {}).get("name"),
                    stage=(r["process"] or {}).get("stage"),
                )
            )
    differences = [
        result[k]
        for k in ("total_difference", "relative_change", "batch_energy_difference")
        if k in result
    ]
    for pair in result["pairs"]:
        differences.append(
            dict(pair["difference"], process_id=pair["process_id"], match=pair["match"])
        )
    if not result["pairs"]:
        differences.append(
            {
                "claim_id": "process_difference",
                "value": None,
                "status": "not_applicable"
                if "batch_energy_difference" in result
                else "blocked",
                "reason_codes": [result["attribution"]],
                "unit": result["total_difference"]["unit"],
                "operands": [],
                "source_refs": [],
            }
        )
    differences.append(result["attribution_check"])
    return {
        "totals.csv": table_csv(
            totals, ["case_id", "metric_id", "value", "unit", "state", "status"], common
        ),
        "contributions.csv": table_csv(
            details,
            ["case_id", "process_id", "value", "unit", "share_percent", "share_status"],
            common,
        ),
        "differences.csv": table_csv(
            differences, ["claim_id", "status", "value", "unit", "reason_codes"], common
        ),
        "issues.csv": table_csv(
            result["issues"], ["case_id", "code", "affects", "location"], common
        ),
    }


CSS = """
*{box-sizing:border-box}body{background:#edf3f3;color:#173448;font:16px/1.65 system-ui,sans-serif;margin:0;overflow-wrap:anywhere}main{max-width:1050px;margin:auto;padding:3%}
header,section{padding:clamp(14px,3vw,32px);border:1px solid #d5e1e0;border-radius:16px;background:white;margin:0 0 16px}
header{color:#effffc;background:#183847}small{font-size:.85rem}h1,h2,h3,p{margin:0 0 .65em}h1{font-size:clamp(23px,4vw,36px)}
h2{font-size:20px}h3{font-size:16px;color:#166b68}.value{font-size:1.65rem;font-weight:650;color:#a5efda}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,350px),1fr));gap:12px}
.box{background:#f1f6f5;border-radius:12px;padding:14px;min-width:0}
table{width:100%;table-layout:fixed;border-collapse:collapse;font-size:.88rem;margin-bottom:16px}
td,th{text-align:left;vertical-align:top;border-bottom:1px solid #dce6e6;padding:6px}
.axis{height:14px;margin:5px 0 12px;position:relative;background:#fff;border-radius:4px}
.axis:after{content:"";position:absolute;left:50%;height:100%;border-left:1px solid #385765}
.bar{position:absolute;height:100%;background:#26877c}.neg{background:#ae5d47}
pre{white-space:pre-wrap;font:12px/1.45 monospace}
@media(max-width:540px){td,th{font-size:12px;padding:4px}h2{font-size:17px}}
@media print{body,header,section,.value{background:white;color:black;font-size:10pt}header,section{border:none;padding:5px}main{padding:0}.grid{display:block}.box,tr,h2,h3{break-inside:avoid}.bar{print-color-adjust:exact}h2{break-after:avoid}}
"""


def esc(v):
    return escape(string(v) if v is not None else "—")


def show(c):
    if c["status"] != "available":
        return esc(c["status"] + " · " + ", ".join(c["reason_codes"]))
    return esc(c["display"] + " " + c["unit"])


def table(head, rows):
    return (
        "<table><thead><tr>"
        + "".join("<th>" + esc(x) + "</th>" for x in head)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join("<td>" + esc(x) + "</td>" for x in row) + "</tr>"
            for row in rows
        )
        + "</tbody></table>"
    )


def html(result):
    d = result
    spec = d["declaration"]
    a, b = esc(spec["reference"]), esc(spec["target"])
    eligibility = {
        "comparable": "条件可比",
        "not_comparable": "条件冲突",
        "insufficient_evidence": "证据不足",
    }[d["comparison"]]
    water = "batch_energy_difference" in d
    if water:
        basis = "每立方米合格水 / Per qualified cubic metre"
        note = "仅比较运行用电 / Electricity only · activity_only"
    else:
        r = d["sides"][0]["total"]
        basis = "参照基准 / Reference basis　" + esc(
            r["fu_value"] + " " + r["fu_unit"] + " · " + r["basis"]
        )
        explanation = (
            "过程差可解释总差"
            if d["attribution_check"]["complete"]
            else "完整归因未获支持"
        )
        note = f"相对变化 / Relative change　{show(d['relative_change'])}<br>{explanation} / Attribution　{esc(d['attribution'])}"
    if any(i["code"] == "scope_evidence_mismatch" for i in d["issues"]):
        note += (
            "<br><strong>声明与输入证据不一致，请逐项核对，不能据此认定为实测。"
            " / Scope differs from input evidence. Check each source before treating a value as measured.</strong>"
        )
    parts = [
        f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
<title>ActiLCA · {b} − {a}</title><style>{CSS}</style></head><body><main>
<header><small>ActiLCA　/　{esc(d["software_version"])}　 ·　{esc(spec["study_id"])}<br>声明范围 / Scope　{esc(spec["scope"])}<br>输入证据 / Evidence　{esc(", ".join(d["evidence_classes"]))}</small>
<h1>{b} − {a}　结果核验 / Review</h1><b>{eligibility} / {esc(d["comparison"])}</b><br>{basis}
<div class="value">{show(d["total_difference"])}</div>
{note}</header>"""
    ]
    if "batch_energy_difference" in d:
        parts.append(
            "<section>每批电量差 / Batch only　"
            + show(d["batch_energy_difference"])
            + "<br>单位服务按合格净量计算。Intensity uses qualified net volume. LCIA · NOT_RUN</section>"
        )
    parts.append(
        "<section><h2>比较条件 / Eligibility</h2>"
        + table(
            ["条件 · Field", spec["reference"], spec["target"], "状态 · Status"],
            [
                [c[k] for k in ("field", "reference", "target", "status")]
                for c in d["conditions"]
            ],
        )
    )
    for msg in d["limitations"]:
        parts.append("<p>" + esc(msg) + "</p>")
    parts.append("</section><section><h2>单侧核算 / Case checks</h2><div class=grid>")
    scale = (
        max(
            [
                abs(Fraction(r["value"]))
                for s in d["sides"]
                for r in s.get("details", [])
                if r["value"] is not None
            ]
            or [0]
        )
        or 1
    )
    for s in d["sides"]:
        parts.append("<div class=box><h3>" + esc(s["case_id"]) + "</h3>")
        if "intensity" in s:
            for k in ("energy", "water"):
                r = s[k]
                parts.append(
                    f"<p>{esc(r['metric_id'])}　{esc(r['value'])} {esc(r['unit'])} · {esc(r['state'])}</p>"
                )
            parts.append("合格水强度 / Intensity　" + show(s["intensity"]))
        else:
            r = s["total"]
            parts.append(
                f"<b>{esc(r['value'])} {esc(r['unit'])} / {esc(r['fu_value'])} {esc(r['fu_unit'])}</b><p>{esc(s['origin'])} · {esc(s['coverage'])} · {esc(s['closure'])}</p>"
            )
            for k, title in [
                ("positive", "正和"),
                ("negative", "负和"),
                ("subtotal", "小计"),
                ("residual", "残差"),
            ]:
                parts.append(f"<div>{title} / {k}　{show(s[k])}</div>")
            parts.append("<p>容差 / Tolerance　" + esc(s["threshold"]) + "</p>")
            for r in s["details"]:
                label = (r["process"] or {}).get("name") or r["process_id"]
                parts.append(
                    f"<p>{esc(label)} · {esc(r['value'])} {esc(r['unit'])}　{show(r['share'])}</p>"
                )
                if r["value"] is not None:
                    q = Fraction(r["value"])
                    width = float(abs(q) * 50 / scale)
                    left = 50 if q >= 0 else 50 - width
                    parts.append(
                        f'<div class=axis><span class="bar {"neg" if q < 0 else ""}" style="left:{left}%;width:{width}%"></span></div>'
                    )
        parts.append("</div>")
    parts.append("</div></section>")
    if "total" in d["sides"][0]:
        check = d["attribution_check"]
        parts.append("<section><h2>过程差与归因 / Process differences</h2>")
        for pair in d["pairs"]:
            parts.append(
                "<p>"
                + esc(pair["process_id"])
                + " · "
                + esc(pair["match"])
                + "　"
                + show(pair["difference"])
                + "</p>"
            )
        parts.append(
            "<p>差值残差 h / Residual　"
            + show(check)
            + "　容差 / Tolerance　"
            + esc(check["threshold"])
            + "</p></section>"
        )
    parts.append(
        "<section><h2>证据缺口 / Issues</h2>"
        + table(
            ["案例 / Case", "原因 / Reason", "影响 / Claim"],
            [[i.get("case_id"), i["code"], i["affects"]] for i in d["issues"]],
        )
        + "</section>"
    )
    parts.append("""<section><h2>独立复算 / Replication</h2>
<p>1　核对原件和声明摘要。Check both input hashes.</p>
<p>2　独立换算原量，按符号加总或除以合格净量。Convert units and sum signed terms or divide by qualified volume.</p>
<p>3　目标减参照，检查差值与容差。Subtract reference from target and check residuals before rounding.</p>
<p>4　在新目录重跑 review，再核对原始依据。Rerun in a new directory and compare the evidence.</p></section>
<section><h2>逐行依据 / Exact evidence</h2>""")
    parts.append(
        f"<p>SHA-256 · Source　{esc(d['input_sha256'])}<br>Spec　{esc(d['spec_sha256'])}</p>"
    )
    for s in d["sides"]:
        parts.append("<h3>" + esc(s["case_id"]) + "</h3>")
        source_rows = (
            [s["energy"], s["water"]] if "energy" in s else [s["total"], *s["details"]]
        )
        lines = []
        for r in source_rows:
            raw = r["raw"]
            where = r["locator"]
            pos = (
                where["pointer"]
                if "pointer" in where
                else f"CSV #{where['record']} · L{where['first_line']}–{where['last_line']} · {where['column']}"
            )
            col = "limit" if r["limit"] is not None else "value"
            lines.append(
                [
                    r["record_id"] + " · " + pos,
                    f"{raw[col] or '—'} {raw['unit']} × {r['factor']}",
                    f"{r[col] or '—'} {r['unit']} · {r['state']}",
                    r["source_ref"] + " · " + r["evidence"],
                ]
            )
        parts.append(
            table(
                ["记录 / Source", "原量 / Raw", "标准量 / Standard", "依据 / Evidence"],
                lines,
            )
        )
        if s.get("missing"):
            parts.append("<p>缺失过程 / Missing　" + esc(s["missing"]) + "</p>")
        c = spec["cases"][s["case_id"]]
        parts.append(
            table(
                ["声明 / Declaration", "取值 / Value"],
                [
                    [k, v]
                    for k, v in c.items()
                    if k not in {x["field"] for x in d["conditions"]}
                ],
            )
        )
    if d["unselected"]:
        parts.append(
            "<p>未使用 / Not used　" + esc([r["key"] for r in d["unselected"]]) + "</p>"
        )
    exact = [d["total_difference"], d["relative_change"], d["attribution_check"]]
    if water:
        exact.append(d["batch_energy_difference"])
    for s in d["sides"]:
        if "intensity" in s:
            exact.append(s["intensity"])
        else:
            exact.extend(r["share"] for r in s["details"])
    exact.extend(p["difference"] for p in d["pairs"])
    parts.append(
        table(
            ["主张 / Claim", "精确值 / Exact", "单位 / Unit", "状态 / Status"],
            [[c["claim_id"], c["value"], c["unit"], c["status"]] for c in exact],
        )
    )
    parts.append(table(["规则 / Rule", "计算 / Formula"], d["rules"].items()))
    parts.append("</section></main></body></html>")
    return "".join(parts).encode()


def render(result):
    return {**tables(result), "report.html": html(result)}
