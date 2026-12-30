# ActiLCA 0.3.0 · 版本使用说明 / Version guide

[发行状态 / Releases](https://github.com/William-Lebert/ActiLCA/releases) · [从源码安装 / Build and install](quick-start.md) · [变更 / Changes](../CHANGELOG.md)

## 运行范围 / Scope

ActiLCA 是本地 Python 科研工具。一个 wheel 提供命令行与 Python API。正式发行状态以对应版本的 GitHub Release 为准。开发分支和 CI 产物供工程核验。使用前记录完整提交、wheel 的 SHA-256、解释器版本和操作系统。相同文件名或版号可能对应不同构建。

ActiLCA provides a local CLI and Python API in one wheel. Check GitHub Releases for publication status. Development branches and CI artifacts are for engineering checks. Record the full commit, wheel SHA-256, Python version and operating system. A filename or version alone cannot identify a build.

|检查范围 / Test scope|Python|运行方式 / Delivery|
|---|---|---|
|macOS ARM64 · Windows Server 2022|3.11|Python wheel|
|Ubuntu 24.04|3.11, 3.12|Python wheel|
|补充检查 / Additional checks · macOS Intel / ARM64|3.11 / 3.12|Python wheel|

表列验收目标，实际结果按对应提交的[测试记录](acceptance.md)核对。Windows 单独验证控制台中断与进程清理。安装需已有可用的 Python、venv 和 pip。程序无第三方 Python 运行依赖。此表不承诺其他平台、后续所有 Python 版本或原生桌面安装器。

These are test targets. Check the [protocol](acceptance.md) and the results for the specific commit. Windows uses separate console interruption and process cleanup checks. Python with venv and pip must be available. The application has no third-party Python runtime dependencies. Other platforms, later interpreters and native desktop installers are outside this matrix.

- `inspect`、`import`、`review` 与同版 `verify-run` 可离线使用。复读需另存的摘要才能核对原件。材料、化学与有限元仅核对给定结果和服务声明。
- [可选原生计算](preparation.md)仅登记 A13 合成水处理配对，使用外置 PiezoLCA v2.7.0（`3173b507dfae048765da70c382cd39fcedeb70ee`）。只准备输入时使用 `--prepare-only`。电耗比较仅覆盖指定服务口径，不能证明完整生命周期影响、实测达标或工艺优劣。
- Inspect, import, review and matching-version verification work offline. Retain a separate digest to check package identity. Materials, chemistry and finite element examples review supplied results and service definitions.
- [Optional native computation](preparation.md) is limited to synthetic pair A13 and the external PiezoLCA 2.7.0 commit above. Use `--prepare-only` to stop before calculation. The electricity comparison cannot establish full life cycle impacts, measured compliance or process rankings.

## 离线试用 / Offline trial

在空目录放置已核对的 `dist/actilca-0.3.0-py3-none-any.whl` 和同版 `examples/`。在 macOS 或 Linux 上先运行 `python3.11 -m venv trial` 和 `source trial/bin/activate`。Windows PowerShell 用 `py -3.11 -m venv trial` 和 `.\trial\Scripts\Activate.ps1`。也可以将下列 python 替换为虚拟环境内的解释器绝对路径。

Place the verified wheel under `dist/` and matching `examples/` in a fresh directory. Create and activate the environment with the commands above for your OS, or use the full path to its interpreter. Check the wheel against an independently retained digest before installing.

~~~sh
python -I -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('dist/actilca-0.3.0-py3-none-any.whl').read_bytes()).hexdigest())"
python -I -m pip --isolated --disable-pip-version-check install --no-index --no-cache-dir dist/actilca-0.3.0-py3-none-any.whl
python -I -m actilca --version
python -I -m actilca review examples/review/14-water/source.json --spec examples/review/14-water/review.json --output-dir water
python -I -m actilca review examples/domains/bracket/source.json --spec examples/domains/bracket/review.json --output-dir bracket
python -I -m actilca inspect examples/invalid/wrong-unit.csv
~~~

检查版本 `ActiLCA 0.3.0` 和两份 `report.html`。最后一条命令故意使用错误单位，应返回 2 并定位第 5 行。复算请换新目录。[示例解读](domains.md)和源码包含公开参考结果，独立首算时需隔离。

Check the version and both HTML reports. The last input deliberately uses an invalid unit. Expect exit code 2 at line 5. Choose new directories for repeats. The [guide](domains.md) and source include reference answers. Keep them separate from any independent first calculation.

## 迁移、卸载与恢复 / Migration, removal and recovery

保留原环境、对应 wheel、输入、声明、[运行包与外存回执](run-package.md)，新建环境安装目标版本。若出现差异，先核对服务定义、版本和摘要。保留首错目录，另开目录重试。确认当前解释器属于试用环境后，用 `python -I -m pip --isolated --disable-pip-version-check uninstall -y actilca` 卸载试用副本。回退时在独立环境安装已验证的旧包，只使用它支持的功能。0.2.5 可复核原有中立表，不能验证 0.3.0 运行包。若故障也影响旧版，暂停相关结论。

Keep the old environment, wheel, inputs, specifications, [run package and external receipt](run-package.md). Install the target in a fresh environment. For discrepancies check service definitions, versions and digests. Preserve the first failure and retry elsewhere. Use the uninstall command above only in the trial environment. Restore a verified older wheel separately for its supported functions. Version 0.2.5 can review its neutral tables but cannot verify 0.3.0 run packages. Withhold affected conclusions if both versions are affected.

## 引用与许可 / Citation and license

Pu, Xiaoyu. *ActiLCA* (version 0.3.0) [Software]. [Repository](https://github.com/William-Lebert/ActiLCA) · [ORCID](https://orcid.org/0009-0002-3687-7560) · [CITATION.cff](../CITATION.cff)

[MIT](../LICENSE) 适用于 ActiLCA 自有代码、文档与获准公开的自有合成示例。外部软件和第三方材料沿用各自条件。研究数据和独立复核材料不在授权范围内。使用外部计算时请分别记录并引用提供方。反馈问题请向 [Issues](https://github.com/William-Lebert/ActiLCA/issues) 提交可独立复现的合成示例，去除私有路径和研究内容。

The [MIT license](../LICENSE) covers original ActiLCA code, documentation and approved original public synthetic examples. External software and third-party material retain their own terms. Research data and independent review materials are excluded. Record and cite any external calculation provider separately. Report problems via [Issues](https://github.com/William-Lebert/ActiLCA/issues) using synthetic reproductions without private paths or research content.
