# ActiLCA 0.3.0.dev1 · 本地输入准备 / Local input preparation

仅供开发验收。已有的 inspect、import 和 review 可在无 PiezoLCA、模型或网络时继续使用。本阶段只读核对程序文件，绑定合成 A13 请求，并在独立进程中复查输入。未开放原生预检、计算或运行包复读。

This development build checks a local program registration and seals a synthetic A13 input snapshot. The existing offline commands remain independent. There is no native preflight, provider execution, scientific result or run-package verification in the preparation path.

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

与三份合成输入放在一起的 request.json 如下。仅接受相对引用。单步超时为 1 至 86400 的整数秒，每次明示。首段只接受所列原始清单及其绑定案例。

Save request.json beside the synthetic files. Only the pinned manifest and its two inputs are admitted. Specify a per-step timeout in whole seconds from 1 to 86400. Each reference stays within the request directory.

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
- 不加 `--prepare-only` 时不会自动降级。A valid request for native execution stops with code 3. No old output is returned.
- 每步原始输出、错误流及参数保存在本机。The private evidence directory includes absolute paths in argv.json. Do not publish it. Failed attempts can leave .incomplete, diagnostics or failure.json. A directory alone never indicates success.
- 先保留最初问题与原件，再用新目录重试。If storage is exhausted, keep the console receipt even if failure.json cannot be written.

| 退出码 / Exit | 含义 / Meaning |
| --- | --- |
| 0 | 程序身份核对或输入准备完成 / Checked or prepared |
| 1 | 执行、超时、文件或一致性错误 / Execution, timeout, I/O or evidence error |
| 2 | 用法、输入或版本错配 / Usage, invalid input or unsupported identity |
| 3 | 缺条件或本阶段未开放 / Missing dependency or unavailable operation |
| 130 | 用户中断 / Interrupted |

## 3　独立接收演练 / Receiver check

从本分支根目录执行，替换归档位置。验收工具复制合成样例并在自己的临时副本上改动脚本，验证被拒绝。它同时用现有中立输入另跑三次离线核算。不能将此对照解释为双仓联调、实测工程效益或独立人员签回。

Run from the checkout using the installed interpreter and a private unused output directory. The test changes copies only. The exchange/1 control uses an existing neutral fixture separately from the prepared job. This exercise does not certify native computation, external validation or human review.

~~~sh
python -I tools/accept_preparation.py --source-root /path/to/locked-archive --output-dir /path/to/private/receiver-01
~~~
