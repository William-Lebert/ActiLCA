"""Deterministic offline report and two-way links for registered water studies."""

from html import escape

from . import review
from ._native import require
from .exchange import digest, encoded
from .provider import document
from .records import parse
from .spec import bind


def independent_report(water):
    raw, spec = water["source.json"], water["review.json"]
    rows, trace, counts = parse(raw, "json")
    declaration = bind(spec, digest(raw), rows)
    result = review.compute(declaration, rows, trace, counts, digest(raw), digest(spec))
    return {"review/" + k: v for k, v in review.artifacts(result).items()}


def trace_index(core, orig):
    c = core["water_comparison"]
    allowed = c["local_status"] == "comparable"
    entries = []
    for record in orig["records"]:
        _, cid, kind = record["key"]
        side = orig["sides"][cid]
        ids = ["intensity/" + cid, "total_difference"]
        if kind == "E":
            ids.append("batch_energy_difference")
        src = "evidence/source/" + record["from_file"]
        entries.append(
            {
                "key": record["key"],
                "sha256": record["sha256"],
                "source": src + "#" + record["pointer"],
                "original": record["original"],
                "normalized": record["normalized"],
                "unit": record["unit"],
                "basis": "per_batch",
                "native_run_id": side["run_id"],
                "sample_id": side["sample_id"],
                "terminal": src + "#" + side["terminal_pointer"],
                "delivery_id": side["delivery_id"],
                "attempt_id": side["attempt_id"],
                "batch_id": side["water_batch_id"],
                "metering": side["covered"],
                "row": "evidence/water/source.json#" + record["to"]
                if allowed
                else None,
                "declaration": "evidence/water/review.json#/cases/" + cid
                if allowed
                else None,
                "claims": ids if allowed else [],
            }
        )
    claims = {}
    if allowed:
        for name, unit in [
            ("total_difference", "kWh/m3"),
            ("batch_energy_difference", "kWh/batch"),
        ]:
            claims[name] = {
                "result": "review/result.json#/" + name,
                "table": "review/differences.csv",
                "unit": unit,
                "keys": [e["key"] for e in entries if name in e["claims"]],
                "terminal_refs": [e["terminal"] for e in entries if e["key"][2] == "V"]
                if name == "total_difference"
                else [],
            }
    return {
        "schema_version": "actilca.run-mapping/1",
        "study_id": core["study_id"],
        "run_id": core["run_id"],
        "pair": orig["pair"],
        "shared_case_ids": core["scientific_result"]["shared_case_ids"],
        "pair_source": "evidence/" + c["native_source"],
        "mapping_rule": orig["rule"],
        "comparison": c["local_status"],
        "direction": c["direction"],
        "restrictions": c["issues"],
        "review_status": "included" if allowed else "withheld",
        "input_sha256": orig["input_sha256"],
        "spec_sha256": orig["spec_sha256"],
        "records": entries,
        "claims": claims,
    }


def page(title, body):
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>ActiLCA · """
        + title
        + """</title>
<style>*{box-sizing:border-box}body{margin:0;background:#f1f5f4;color:#193b46;font:16px/1.7 system-ui,sans-serif;overflow-wrap:anywhere}
header{background:#163c44;color:white}main,header div{margin:auto;max-width:1000px;padding:20px}header b{font-size:22px;letter-spacing:-.7px}header span{color:#cbe1d9}
h1{line-height:1.35;font-size:clamp(24px,4vw,32px)}h2{color:#17605e;font-size:19px;margin-top:26px}
section{border:1px solid #dce5e3;background:white;padding:18px;border-radius:12px;margin:14px 0}small{font-size:14px;color:#49616c}
strong{font-size:20px;color:#155f5c}a{color:#076960}p{margin:9px 0}.scope{border-left:5px solid #b29257;padding-left:13px}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{text-align:left;padding:8px;border-bottom:1px solid #dce5e3}th{font-size:14px}code{font-size:13px}details{margin:12px 0}
@media(max-width:560px){td,th{font-size:12px;padding:3px}main,header div,section{padding:12px}}@media print{body{background:white}section{break-inside:avoid}}</style>
<header><div><b>ActiLCA</b>　<span>A13 · 合成情景 / Synthetic scenario</span></div></header><main><h1>"""
        + title
        + "</h1>"
        + body
        + """<p class="scope">仅核对运行电量，仍需科研审查。未做实测节电认证、环境排名、LCIA 或第三方签回。<br>
<small>Operating electricity only. Review required. No measured savings, environmental ranking, LCIA or independent sign-off.</small></p></main></html>"""
    ).encode()


def numbers(c):
    if c["local_status"] != "comparable":
        return "<strong>不可比 / Not comparable</strong><p>出水门槛不同 / Different thresholds · PC 3 mg/L · PPC 3.1 mg/L</p><p>每批 / Batch　—　　每立方米 / Service　—</p>"

    def signed(x):
        return ("+" if not x.startswith("-") and x != "0" else "") + escape(x)

    return (
        "<p>每批电量差 / Batch　<strong>"
        + signed(c["batch_difference_kwh"])
        + " kWh</strong></p><p>每立方米合格水电耗差 / Service　<strong>"
        + signed(c["service_difference_kwh_per_m3"])
        + " kWh/m³</strong></p>"
    )


def home(core, water, mapping, changes):
    decision = core["water_comparison"]
    allowed = mapping["review_status"] == "included"
    orig = document(water["origins.json"])
    calc = document(water["calculation.json"])
    pair = mapping["pair"]
    rows = ""
    for cid in (pair["pc"], pair["ppc"]):
        facts = orig["sides"][cid]
        cols = [
            cid,
            facts["recorded_kwh"],
            facts["qualified_m3"],
            calc["intensities"][cid]["value"],
            facts["sample_id"]
            + " · "
            + str(facts["terminal_sample"]["time_min"])
            + " min",
        ]
        rows += (
            "<tr>" + "".join("<td>" + escape(str(c)) + "</td>" for c in cols) + "</tr>"
        )
    history = core["steps"][-1]["ended"]
    body = f"""<small>历史记录 / Saved record · {escape(history)} · {escape(core["pair_id"])}<br>
Run <code>{escape(core["run_id"])}</code> · v{escape(core["software_version"])}</small>
<p>打开本页不执行验包或计算。Opening this page does not verify or rerun the study.</p>
<p>四环素 · 反应启动至分离 · 130 min 内的终端样 · PPC 减 PC<br>
<small>Tetracycline · Reactor through separation · Terminal sample within 130 min · PPC − PC</small></p>
<p>本页展示历史核验。打开页面不会重新核验或计算。<br><small>Static record only. Viewing does not recheck or rerun.</small></p>\n<h2>01　原生历史记录 / PiezoLCA 2.7.0</h2>
<section>原生状态 / Recorded status　{escape(decision["native_status"])}<br>
服务差原文 / Recorded service difference　{escape(decision["origin_constraints"]["difference"] or "—")} kWh/m³</section>
<h2>02　原量与独立核算 / ActiLCA calculation</h2>
<section><table><thead><tr><th>工艺<br>Case</th><th>批电量<br>kWh</th><th>净量<br>m³</th><th>强度<br>kWh/m³</th><th>终端样<br>Sample</th></tr></thead><tbody>{rows}</tbody></table>"""
    if allowed:
        d = calc["service"]
        check = next(
            t
            for key, t in document(water["comparison.json"])["checks"].items()
            if key.endswith("/ppc_minus_pc_kwh_per_m3")
        )
        body += f"""<p>服务差 / Service　{escape(str(d["numerator"]))}/{escape(str(d["denominator"]))} kWh/m³</p>
<p>绝对误差 / Absolute error　{escape(str(check["error"]))} kWh/m³<br>方向 / Sign　{check["native_direction"]} = {check["local_direction"]}</p>
<a href="review/report.html">独立七件报告 / Neutral review</a>
<p>仅复算中立声明。The inner report does not certify native execution.</p>"""
    else:
        body += "<p>两侧条件不同。未导出中立输入或七件报告。Different conditions. Neutral export and report withheld.</p>"
    body += (
        "</section><h2>03　可解释的结论 / Permitted interpretation</h2><section>"
        + numbers(decision)
        + "</section>"
    )
    if changes:
        body += (
            "<p>上次研究与本轮 / Parent comparison　"
            + escape(changes["kind"])
            + ' · <a href="changes.json">差异 / Changes</a></p>'
        )
    body += '<details open><summary>双向追溯 / Trace · <a href="mapping.json">JSON</a></summary>'
    for rec in mapping["records"]:
        body += (
            "<p><b>"
            + escape(" / ".join(rec["key"]))
            + "</b> · "
            + escape(" · ".join(rec["claims"]) or "受限 / Restricted")
            + "<br><code>"
            + escape(rec["source"])
            + "<br>"
            + escape(rec["terminal"])
            + "</code></p>"
        )
    body += "</details><p>私有完整包，请勿转发日志。Private bundle. Do not forward execution logs.</p>"
    return page("合格水处理电耗 / Water treatment electricity", body)


def reports(core, water, changes):
    mapping = trace_index(core, document(water["origins.json"]))
    outputs = {
        "mapping.json": encoded(mapping),
        "index.html": home(core, water, mapping, changes),
    }
    if changes:
        outputs["changes.json"] = encoded(changes)
    if mapping["review_status"] == "included":
        outputs.update(independent_report(water))
        result = document(outputs["review/result.json"])
        decision = core["water_comparison"]
        require(
            result["comparison"] == "comparable"
            and result["total_difference"]["value"]
            == decision["service_difference_kwh_per_m3"]
            and result["batch_energy_difference"]["value"]
            == decision["batch_difference_kwh"],
            "neutral_disagreement",
        )
    return outputs
