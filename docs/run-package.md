# 合成研究运行包 / Synthetic run packages

一个完整的 `run` 写入一个全新私有目录。立即另存标准输出回执，尤其是 `run_manifest_sha256`。以下为本机开发示例。配置与 A13 输入见[原生计算](preparation.md)。

Each complete run creates a fresh private directory. Keep the stdout receipt, especially its root digest, separately from the directory. Use the [registered input and local configuration](preparation.md).

```sh
actilca run inputs/request.json --config local.json --output-dir R0 > R0.receipt.json
R0_SHA256=$(python -c 'import json; print(json.load(open("R0.receipt.json"))["run_manifest_sha256"])')
actilca verify-run R0 --expected-sha256 "$R0_SHA256"
python -m actilca verify-run R0
```

## 阅读与核对 / Read and verify

- 双击 `index.html` 查看历史记录。静态页不会启动程序。只打开可信副本。定位单条数据时，按 `mapping.json` 的研究、案例与记录键回查包内相对位置、终端样和电表。
- Open the offline page for historical facts. Use a trusted copy. Trace the study, case and record keys through the mapping to the terminal sample and meter.
- 同版 ActiLCA 的 `verify_run("R0", expected_sha256=retained_digest)` 只读核对文件、历史证据、登记输入与独立算术。复读不需要 PiezoLCA 配置。核对后查看 `comparison`、`restrictions` 和 `assurance`。未传外存摘要只能判内部一致，不能识别整个自洽目录被调换。即便摘要匹配也不能证明作者身份。
- Verification uses the matching ActiLCA version, saved evidence and fresh in-memory arithmetic. No provider or model is invoked. Without the separately retained digest, only internal consistency can be checked. Even a matched digest does not authenticate the author.
- `run.json` 列普通成员并记录 `native.json` 去掉根摘要后的固定编码摘要。先写根清单，最后写回执。保留整个原目录。禁止修改其内容、执行私有日志中的命令或在内部写入新的结果。
- The root binds all ordinary members and the receipt projection without its root digest. The receipt is written last. Keep the entire directory intact. Never run historical log commands or nest new outputs inside a run.
- 运行电量按 PPC 减 PC。原版示例每批少用 0.20 kWh，每立方米合格水多用 0.05 kWh。按批电表与合格水量一起决定单位电耗。3 与 3.1 mg/L 门槛冲突时两项正式差值均空，无法导出中立对和七件报告。受控内部算术不作可用差值。
- Original PPC minus PC gives −0.20 kWh per batch and +0.05 kWh per qualified m³. Unequal thresholds withhold both differences, the neutral pair and review files. The seven neutral artifacts verify only the declared arithmetic. No measured savings, ranking, LCIA or third-party review is established.

锁定的成功步骤应当没有标准错误输出。若出现诊断，保留原始流并中止封存。The pinned successful steps are expected to have empty stderr. Any diagnostic is preserved and blocks completion.

## 新算与本地预览 / Rerun and local preview

```sh
actilca run inputs/request.json --config local.json --output-dir R1 --parent-run R0 --parent-sha256 "$R0_SHA256"
python -m actilca.preview R0 --expected-sha256 "$R0_SHA256" --policy notice --output-dir notice
```

新算需要锁定的 v2.7.0 提供方与包外新输入。省略两个父参数即可独立新算。关联时先验证父包，再独立执行并另存 `changes.json`。单独复读子包时，父关系只作记录。预览限本机，需明确许可。仅准说明用 `notice`，准许合成条件和可用结论才用 `synthetic`。两项预览文件无法复算，原始日志与私有输入不外发。

Fresh runs require the pinned provider and external inputs. Omit both parent options for independent runs. A linked run first checks the parent, performs fresh computation and writes a change record. A standalone child reader only reports the historical reference. Local previews require explicit permission. Choose notice for limitations alone or synthetic for permitted scenario results. Neither preview supports replay. Keep private logs and inputs local.

|退出 / Exit|含义 / Meaning|
|---|---|
|0|操作成功，可含合法不可比 / Completed, possibly incomparable|
|1|数据或输出异常，保留原件后从完整副本重验 / Check evidence or output and restore a clean copy|
|2|参数、格式或登记错误 / Invalid request, format or registration|
|3|所需条件、历史功能或许可缺失 / Missing prerequisite, capability or permission|
|130|中断，保留未完成证据 / Interrupted, retain partial evidence|

准备记录、失败目录、预览都没有完整运行包资格。dev3 仍用原版查看原始结果，不能就地升级。

Prepared, failed and preview folders are ineligible. Read dev3 artifacts with their original tools. No in-place upgrade.

## 保存时取消 / Cancellation during save

| 现场 / Observation | 处置 / Action |
|---|---|
| 计算中或最终改名前取消，退出 130 / Cancelled before the final rename | 保留现场，在全新目录重试。网页和根清单可能已出现。Keep this directory and retry in a fresh one. A page or manifest alone is insufficient. |
| 回执已保存，取消到达较晚 / Receipt already saved | 程序核对本次记录后返回原成功回执和 0。仅有 prepared.json 表示输入准备完成，没有科研结果。A confirmed receipt retains its original success status. Preparation alone produces no scientific result. |
| 保存失败，退出 1 / Save failed | 先排除占用或空间不足。保留失败目录，换目录重试。Check space and file locks. Keep the failed attempt and use a different output directory. |
| publication_unconfirmed 或终端断开 / Uncertain delivery or lost terminal | 先用上方 verify-run 核对，切勿自动重算或修改旧目录。没有独立留存的摘要只能判断内部一致。Verify before retrying. Without a separately retained digest, only internal consistency can be checked. |
| 同一目录既有成功回执又有 failure.json / Conflicting receipts | 停止引用，保留全部文件。不要删除失败标志。若需重算，在新目录显式运行。Withhold the result. Never remove the failure marker. Recompute explicitly in a new directory if needed. |

一次正常取消不会把已经确认的成功改写为失败。回执写成后若终端中断，输出和进程退出状态可能无法送达。无论能否打开页面，科研结论仍受服务条件和证据范围限制。未验证掉电、强制结束进程或网络盘场景。

A late cancellation cannot reverse a confirmed save. A disconnected terminal can still lose the response. Check service conditions and evidence limits before citing results. Power loss, forced termination and network storage fall outside these checks.
