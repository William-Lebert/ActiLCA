# ActiLCA 0.3.0.dev5 · 本地双仓联调 / Local native calculation

**从 dev1 升级。** 在有效配置和已登记的合成输入下，`run` 现在会启动本地 PiezoLCA。只需准备时，请显式传入 `--prepare-only` 或 `prepare_only=True`。inspect、import 和 review 保持离线独立，均不查找提供方、网络或模型。

**Migration from dev1.** With a valid registration and approved synthetic input, `run` now invokes PiezoLCA. For preparation alone use `--prepare-only` or `prepare_only=True`. The existing inspect, import and review commands work independently without a model or network.

## 1　准备本地副本 / Local files

使用全新环境安装本分支的 [wheel](quick-start.md)。准备源提交为 `3173b507dfae048765da70c382cd39fcedeb70ee` 的 PiezoLCA v2.7.0 原始归档副本。仅需该副本下的下列内容。不要在当前工作树直接更改分支，不要把本地配置加入版本管理。

Install the [wheel](quick-start.md) in a fresh environment. Use a clean copy of the pinned archive, separate from any working checkout. Only the following files are needed. Keep configuration and output private.

- `piezocatalysis-lca-modeling/scripts/` — 67 个原始文件，含子目录。按相对 POSIX 文件名排序，每行是小写 SHA-256、两个空格、相对文件名、LF。合并后按 UTF-8 求 SHA-256，与内置清单指纹一致才接受。No extra files, caches, links or line-ending changes.
- `piezocatalysis-lca-modeling/assets/examples/synthetic-paired-water-service/` — Copy the three unchanged `paired-batch*.json` inputs into a separate new folder next to the request. 三份输入按原字节复制，不要重排 JSON。

在受控目录另存 local.json，替换以下两个绝对路径。解释器必须与已安装 ActiLCA 的运行解释器相同。运行 `python -c "import sys;print(sys.executable)"` 查看。本地登记的程序路径不接受来自研究输入的覆盖。

Save local.json separately and replace both placeholders with absolute paths. Use the same interpreter as the installed candidate. Use JSON-escaped paths or forward slashes on Windows.

~~~json
{
  "schema_version": "actilca.provider/1",
  "provider_ref": "piezo-270-local",
  "version": "2.7.0",
  "commit": "3173b507dfae048765da70c382cd39fcedeb70ee",
  "source_root": "<absolute path to extracted archive root>",
  "python": "<absolute sys.executable>"
}
~~~

与三份合成输入放在一起的 request.json 如下。仅接受相对引用。单步超时为 1 至 86400 的整数秒，每次明示。常规复验使用原版 A13。下文另列已登记的合成变体。

Save request.json beside the synthetic files. Use the original A13 manifest and both pinned cases for repeatability checks. Specify a per-step timeout in whole seconds from 1 to 86400. Each reference stays within the request directory.

~~~json
{
  "schema_version": "actilca.run-request/1",
  "study_id": "A13",
  "operation": "paired_water",
  "provider_ref": "piezo-270-local",
  "profile": "qualified_water",
  "input": {
    "manifest": "paired-batch.json",
    "sha256": "2a86776c6f96304877cfff41169ad66b675a40a30fa96b82d5745fda35c3e95d",
    "pair_id": "pair-1"
  },
  "timeout_s": 120
}
~~~

## 2　核对和准备 / Check and prepare

在已激活的环境中，假定 local.json 和 inputs 目录在当前目录。每次选择一个从未用过的位置，父目录应已存在。请勿写进已交付的结果目录。

With the environment active, use fresh destinations outside existing result packages. The parent directory must exist.

~~~sh
actilca provider check --config local.json
actilca run inputs/request.json --config local.json --output-dir job-01 --prepare-only
python -m actilca run inputs/request.json --config local.json --output-dir job-02 --prepare-only
~~~

~~~python
from actilca import check_provider, run_study

identity = check_provider("local.json")
if identity["status"] == "checked":
    receipt = run_study("inputs/request.json", config="local.json",
                        output_dir="job-03", prepare_only=True)
    print(receipt["status"], receipt["native_executed"])
~~~

- `checked` 表示程序文件与登记一致。An identity check grants no permission to start a provider.
- `prepared.json` 表示本次输入准备成功。两步分别核对输入副本及上一步输出摘要。每次有独立编号。The receipt binds request, cases and step logs. `native_executed` remains false and `scientific_result` remains null.
- 只在准备模式下写入 prepared.json。Native runs require a fresh directory and never reuse a previous receipt.
- 每步原始输出、错误流及参数保存在本机。The private evidence directory includes absolute paths in argv.json. Do not publish it. Failed attempts can leave .incomplete, diagnostics or failure.json. A directory alone never indicates success.
- 先保留最初问题与原件，再用新目录重试。If storage is exhausted, keep the console receipt even if failure.json cannot be written.

| 退出码 / Exit | 含义 / Meaning |
| --- | --- |
| 0 | 检查、准备或原生核验完成，可含不可比 / Checked, prepared or verified, possibly incomparable |
| 1 | 执行、超时、文件或一致性错误 / Execution, timeout, I/O or evidence error |
| 2 | 用法、输入或版本错配 / Usage, invalid input or unsupported identity |
| 3 | 缺少所需程序或条件 / Missing dependency or unavailable operation |
| 130 | 用户中断 / Interrupted |

## 3　原生核验 / Native verification

~~~sh
actilca run inputs/request.json --config local.json --output-dir native-A
python -m actilca run inputs/request.json --config local.json --output-dir native-B
~~~

~~~python
from actilca import run_study

receipt = run_study("inputs/request.json", config="local.json", output_dir="native-C")
if receipt["status"] == "native_verified":
    c = receipt["water_comparison"]
    print(c["local_status"], c["service_difference_kwh_per_m3"], c["batch_difference_kwh"], c["issues"])
else:
    print(receipt["stage"], receipt["issues"])
~~~

每轮先封存输入，再用独立进程依次预检、计算批次、带证据复核、分别核对所选 PC 和 PPC 的交付。完整批次必须与两侧身份、清单及回执一致。每轮新任务编号与原生实验编号分开记录。请在受信任环境中将程序目录设为只读。

Use a trusted read-only provider directory. The adapter checks the pinned interpreter and script tree around each step. It runs preflight-batch, batch, verify-batch --evidence and verify-delivery on each selected side. It checks the entire batch even when only one pair is requested. The ActiLCA run ID changes between repeats. Native experiment IDs remain stable.

| 位置 / File | 判读 / Interpretation |
|---|---|
| native.json | 只有 native_verified 才是本次有效原生核验。The selected pair, routes and restrictions are in scientific_result. This is a provider result awaiting scientific review. |
| evidence/source | 研究输入快照。The retained request, manifest and all case inputs. |
| evidence/batch-output | 原生完整批次。The batch summary, retained inputs and both delivery packages. |
| evidence 下各步骤 / step folders | argv.json、cwd.json、stdout.bin、stderr.bin 是执行当时的本地记录，含临时路径。Private launch paths reflect the staging directory before it was renamed. Never publish raw logs. |
| failure.json | 首次错误与最后完成步。Use a new directory after correcting the problem. Native code 2 may carry case diagnostics. Partial batch failure is an execution error (ActiLCA 1). |

合成案例的 `operating_difference_evaluated` 只表示单位合格水的运行用电差。`not_comparable` 或 `not_evaluated` 时差值留空。退出 0 不代表实测节能、完成 LCIA 或通过科学审查。dev5 的完整运行包见[离线复读](run-package.md)。

A zero exit can include an incomparable result. Preserve the native issues and null difference. Files marked review_required remain pending. Neither measured savings nor environmental ranking is authorized. See [offline verification](run-package.md) for dev5.

### 复算与对账 / Recalculation and reconciliation

dev3 保留 `scientific_result` 的原生记录。用户判读以成功回执中的 `water_comparison` 为准。原量从受控 A13 输入的按批电表和终端净交付提取，须覆盖处理与分离并追溯到合格终端样。清单中的每功能单位电量禁止再次除以水量。每对均按目标减参照计算。

Use `water_comparison` on a successful receipt for the reconciled decision. `scientific_result` retains the original provider result. Only registered synthetic A13 pairs are supported, with one batch, one attempt and one terminal delivery per side. Coverage includes treatment and separation. The calculator receives the newly constructed exchange and declaration only.

| evidence/water | 内容 / Meaning |
|---|---|
| origins.json | 四项原量、来源指针、终端样、计量覆盖与未覆盖范围。Raw quantities, file digests, sample and scope checks. |
| calculation.json | 独立核算的内部记录。Internal arithmetic and condition checks. A batch difference retained for diagnosis does not override a restricted comparison. |
| comparison.json | 核算摘要、原生原文、误差和方向。Reconciliation checks and the final pair-level decision. |
| source.json, review.json | 仅在可比且一致时写出。Only for comparable, reconciled inputs. |

服务与按批差值是十进制或分数字符串。门槛冲突等限制下两项均为 null。核验冲突退出 1，保留失败证据，不发布本轮有效比较。没有执行 LCIA、实测节电判定或环境排名。原生计算程序不会被导入本地复核器。

Differences are decimal or fraction strings, target minus reference. A valid restriction yields two null differences. Inconsistent evidence stops the operation. For floating-point derived values use absolute tolerance 1e-12 and relative tolerance 1e-9, taking the larger bound. Also check the service-difference sign with a 1e-12 kWh/m³ zero band. These tolerances do not apply to water quality thresholds.

如需脱离提供方复核，复制可比运行的两个中立文件至新目录，执行下列命令。中立报告只复核声明与算术，原生身份与限制以原运行记录为准。To recompute offline, copy the two neutral files to a separate directory. A detached report cannot establish provider identity or relax the source restrictions.

~~~sh
python -m actilca review neutral/source.json --spec neutral/review.json --output-dir offline-review
~~~

## 4　准备模式回归 / Preparation regression

从本分支根目录执行，替换归档位置。验收工具复制合成样例并在自己的临时副本上改动脚本，验证被拒绝。它同时用现有中立输入另跑三次离线核算。不能将此对照解释为双仓联调、实测工程效益或独立人员签回。

Run from the checkout using the installed interpreter and a private unused output directory. The test changes copies only. The exchange/1 control uses an existing neutral fixture separately from the prepared job. This exercise does not certify native computation, external validation or human review.

~~~sh
python -I tools/accept_preparation.py --source-root /path/to/locked-archive --output-dir /path/to/private/receiver-01
~~~

## 5　可选的原生试验 / Optional native checks

~~~sh
python -I tools/accept_native.py --source-root /path/to/locked-archive --output-dir /path/to/private/receiver-02
~~~

只对固定的合成输入运行。除 A13 原版外，工具通过 native_cases.py 创建四份已登记的变体，分别覆盖门槛冲突、双配对、合法换序和共享 PC。共享对照只计一次独立证据。试验在新副本中模拟错件和异常。checks.json 记录各场景的实际状态，需结合工具退出码与具体回执阅读。

The receiver generates the four registered variants locally from the original synthetic files. It uses real native commands, separate parser checks and deliberate fault injection on disposable copies. A shared control is explicitly identified. Input pins are fixed in the package. There is no public bypass option. Keep the entire test directory private.
