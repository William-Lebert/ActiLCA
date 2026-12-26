# ActiLCA

LCA Research Suite · 本地研究数据工具 / Local research data tools

**0.2.1 · 独立结果核验 / Offline result review**

检查并导入研究结果，复核过程贡献和两方案的差值，或按合格净水量核算用电。无需模型、网络、其他仓库或第三方运行库。研究主线为 BiOCl 压电光催化降解四环素。运行程序尚不接受七表采集底稿，不含反应器、训练或真实 LCA 引擎。

Review signed contributions, paired differences and energy per qualified water volume offline. The program requires Python 3.11 or later. It has no model, engine or network dependency. The research case concerns piezophotocatalysis. The seven draft collection tables, interactive simulation and training are outside this build.

## 从源码构建 / Build from a checkout

从 GitHub 下载源码后，在项目根目录先构建 wheel。使用已含 pip 和 setuptools 82.0.1 的 Python 3.11 构建环境。已有本地验收包可跳过此步。

From the repository root, build with Python 3.11, pip and setuptools 82.0.1. Use py -3.11 on Windows. Skip this step if you already have the wheel in dist/.

~~~sh
python3 -m pip wheel --no-build-isolation --no-deps --no-index -w dist .
~~~

[验收流程 / Acceptance protocol](docs/acceptance.md) · [跨平台检查 / CI](https://github.com/William-Lebert/ActiLCA/actions/workflows/acceptance.yml)

## 本地试用

在解压目录使用下列命令。将 python3 换为本地 Python 3.11 或 3.12 解释器。Windows 使用 py -3.11 建环境，将 .venv/bin/python 改成 .venv/Scripts/python.exe。安装目录与源码目录可分开。

~~~sh
python3 -m venv .venv
.venv/bin/python -I -m pip --isolated --disable-pip-version-check install --no-index --no-cache-dir dist/actilca-0.2.1-py3-none-any.whl
.venv/bin/python -I -m actilca inspect examples/valid/generic.csv
.venv/bin/python -I -m actilca import examples/valid/water.json --output-dir run-001
.venv/bin/python -I -m actilca inspect run-001/records.csv
.venv/bin/python -I -m actilca inspect examples/invalid/wrong-unit.csv
~~~

第一份甲乙表应有 2 个案例、6 行、3 次换算。第二份水处理表按批输出 1.2、1 kWh 和 1、0.8 m³，保留 1 m³ 功能单位。检查 run-001 下的 records.csv、records.json 和 receipt.json。重复导入须用新目录。末行是有意失败的例子，应返回 2，定位第 5 行 unit。退出 1 代表读写失败。只读检查不创建结果包。保留原件和首次回执才可追溯初始换算。

## English quick start

Run the commands above in the extracted folder with Python 3.11 or 3.12. On Windows create the environment with py -3.11 and substitute .venv/Scripts/python.exe for .venv/bin/python. See the acceptance log for tested configurations. The first check should report 2 cases, 6 rows and 3 conversions. Import into a new directory, keep the receipt and original input, then inspect either exported records file. The last command intentionally fails with exit code 2 at line 5, column unit. I/O errors return 1.

~~~python
from actilca import inspect_file, import_file

file = "examples/valid/generic.csv"
if inspect_file(file)["status"] == "valid":
    print(import_file(file, output_dir="run-002"))
~~~

Only neutral exchange/1 input is accepted. For an unsupported export, map source fields explicitly to the example columns and retain provenance. Never relabel a native solver package as a neutral table. Successful import says nothing about comparability, external verification, environmental superiority or real-world compliance.

## 复核两份结果 / Review a pair

在首个安装步骤后执行。Windows 将解释器路径换成 .venv/Scripts/python.exe。Use the same environment as above. Choose a fresh output directory on each run.

~~~sh
.venv/bin/python -I -m actilca review examples/review/01-pair/source.json --spec examples/review/01-pair/review.json --output-dir review-01
.venv/bin/python -I -m actilca review examples/review/14-water/source.json --spec examples/review/14-water/review.json --output-dir review-14
~~~

打开对应目录的 report.html。01 的乙减甲为 −0.5 kg CO₂e，变化 −5%。14 的 PPC 每批少用 0.20 kWh，按合格交付量计算却多用 0.05 kWh/m³。两者均为合成算例。退出 0 只说明复核流程完成。

Open report.html inside each output folder. The impact example gives −0.5 kg CO₂e and −5%. The water example uses 0.20 kWh less per batch but 0.05 kWh more per qualified cubic metre. Both are synthetic. Always check eligibility and attribution separately.

[双语复核步骤 / Replication card](docs/review.md) · [版本维护 / Maintenance](docs/maintenance.md)

## 数据约束 / Data constraints

CSV 使用 UTF-8，JSON 的十进制量为字符串，最长 256 字符。两者遵循相同的列定义，详见 examples/valid。保留精确值、缺测、低于检出限、低于定量限、排除和未评价六态。单位允许 g CO2e 到 kg CO2e、Wh 到 kWh、L 到 m3、ug/L 到 mg/L。外部格式须按原始证据手工映射，不自动调用原软件。输入有效不等于可比或达标。

Use decimal strings of at most 256 characters. Write unknowns as explicit states, never zero. Converted values and limits must fit the same length. Retain the service basis and evidence class. Only use fresh output directories with an existing parent, one writer per destination.

## 源码自测 / Source checks

Build from a clean source directory with setuptools and wheel installed. Run tests with the built wheel installed. The synthetic reference check is separate from the application. It reads the input fixtures, writes exact arithmetic results to a fresh directory, then compares with the answer tables only if requested.

~~~sh
python -m pip wheel --no-build-isolation --no-index -w dist .
python -m pip install --no-index --force-reinstall dist/actilca-0.2.1-py3-none-any.whl
python -I -m unittest discover -s tests -v
python -I -B -S research/baseline/recompute.py --out reference-run --compare
~~~

The three result tables contain 60 branch paths, 12 summaries and 161 cost points. Fraction strings are exact. These are synthetic reference checks only.
