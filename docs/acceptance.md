# ActiLCA 0.3.0.dev5 acceptance

[本地原生计算 / Local native runs](preparation.md) 仅支持登记的合成样例。离线复核可独立使用。The optional native path requires a pinned local PiezoLCA 2.7.0 copy. Use --prepare-only to stop before calculation.

The candidate implements AL-0.2/1.0.0 with AL-0.1/1.1.0 regression coverage. The exchange/1 commands and base receiver tests need no provider, solver, model server or network. A passed import certifies format and internal record consistency only. The optional research fixtures have no runtime dependency on the package.

## Receiver protocol

Start with a clean Git checkout. Use Python 3.11 and setuptools on the build machine. Build once and use the same wheel for every receiver. Set SOURCE_DATE_EPOCH to the last source or packaging commit timestamp for a repeatable build. A new directory is required for each imported case. Do not install an editable checkout.

~~~sh
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct -- src pyproject.toml)
python -m pip wheel --no-build-isolation --no-index -w dist .
python -I tools/accept.py dist/actilca-0.3.0.dev5-py3-none-any.whl --commit "$(git rev-parse HEAD)" --report acceptance.json
~~~

On Windows use a fresh PowerShell window in the checkout. When using a portable interpreter substitute its full executable path for py -3.11.

~~~powershell
$sha = git rev-parse HEAD
Get-FileHash .\dist\actilca-0.3.0.dev5-py3-none-any.whl -Algorithm SHA256
py -3.11 -I .\tools\accept.py .\dist\actilca-0.3.0.dev5-py3-none-any.whl --commit $sha --report acceptance.json
if ($LASTEXITCODE -ne 0) { throw "Acceptance failed" }
~~~

The harness copies only the wheel and synthetic valid and invalid inputs to a temporary receiver. It builds a new virtual environment outside the checkout, runs the module and console entry points, repeats the import through Python with a dead provider configuration, and checks the hashes of exported records. Test-side reference files are read after the receiver work. The final test phase needs the test suite and synthetic research data. The macOS check uses a system sandbox and tests denial of networking, installation writes and repository reads. On other systems record network isolation separately. A report may contain local paths and should be reviewed before sharing.

## 证据判定

- B01–B06 核对 wheel、pip、安装位置、禁网、只读、卸载重装。B07–B11 验证帮助、版本、错误码和命令行与 Python 语义。
- B12–B17 检查同义输入、六种数量状态、单位与父子关系。B18–B23 保存带来源的结果与回执，检查重试、改源、错误注入和结果混用。
- B24–B28 只检验已有外部结果能否被中立表承载，禁止推断已完成原生联调。XB01–XB08 复核环境、材料、化学与装置能耗的兼容范围。
- B29–B32 分别核对接收端、平台矩阵、双语操作及交付范围。按提交、wheel 和标准记录的摘要比对 macOS 3.11、Windows 3.11、Linux 3.11 和 3.12。独立第三方审查及发布另行登记。

原表只接受 exchange/1，另以 review-spec/1 提供声明。普通十进制文本及其归一化结果上限为 256 个字符。单个标识或来源字段至多 131072 个字符。UTF-8 CSV 以逗号分隔，含双引号的字段整体用双引号包围，字段内双引号写两次。首版不接受跨行字段。JSON 的空值使用 null，CSV 使用空字段。输入中的来源引用应使用可分享的逻辑标识。请勿把私人绝对路径、凭据或受限数据写进标识。


## Review acceptance

Run tools/accept.py as above. The wheel receiver runs all 17 synthetic review cases using only source files and matched specifications before opening test-side expectations. Check all 119 artifact hashes across the four environments. The test suite supplies further negative and domain-specific variants. The review command is the only new CLI operation. Read [the review guide](review.md) for manual replication and limitations. A second reviewer signs only the steps they performed.

## Candidate identity / 候选身份

The runtime section records the receiving interpreter, prefix, installed package, metadata, CLI path and CLI, module and API versions before running cases. If they disagree, use a fresh environment with the intended wheel. Keep the prior environment intact. Compare scientific fields across versions and all artifact bytes within a version. A passing software run cannot certify actual research data or independent review.

验收前核对接收端解释器、安装目录、包元数据、命令行、模块、API 及回执版本。混用环境时换空目录安装同一候选。跨版逐项对照科学语义，同版对照文件摘要。实数试点及第二人独立复核需另行记录。

## Run packages

Use the [offline check and rerun card](run-package.md) with a fresh synthetic run. Keep the receipt outside the package. Check both comparable and restricted cases. Unit tests alone do not prove provider execution or offline isolation.
