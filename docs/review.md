# ActiLCA 0.2 · 复核指南 / Review guide

## 接收方操作卡

1. 使用含 venv 和 pip 的 Python 3.11 或 3.12。核对 wheel 摘要，在两个仓库以外的新目录按 README 离线安装。接收方只需安装包、原表与匹配声明。请勿把密钥、本机绝对路径、受限材料写入字段。程序将显示来源引用与研究条件。
2. 先独立计算。分开核算正负项与总量，检验每侧残差。用目标减参照，再检验过程差之和。水处理要先判断终点、计量与交付是否有效，再用运行用电除以合格净量。
3. 用 README 的 review 命令导入，保存标准输出和退出码。只在一个新目录写入。退出 0 表示完成核验，仍可能不可比。检查 report.html 的证据缺口及 result.json 里的每个主张。
4. 更换空目录重跑，再打开 expected.json 对照。保留首轮输出、差异、运行和软件身份、复核者及日期。独立签审另行记录。

## Receiver card

1. Start outside both repositories. Verify the wheel digest and install offline with Python 3.11 or 3.12 as shown in the README. Supply only the source and its matching declaration. Keep private paths, secrets and restricted material out of labels. Reports include the declared conditions and provenance.
2. Independently normalize units, sum signed terms and check both residuals. Subtract the reference from the target. Check whether matched process differences explain the total change. For water, qualify the endpoint, meter coverage and delivery before dividing energy by net volume.
3. Run review into an unused folder. Save stdout and the exit code. A reviewed result may still withhold the comparison. Read each claim and its reasons in report.html and result.json.
4. Rerun into a fresh folder and only then consult expected.json. Retain the first output, discrepancies, software identity, reviewer and date. Record independent sign-off separately.

## 从样例制作自己的声明 / Preparing a declaration

复制 examples/review 下的 01-pair 或 14-water 到可写目录，用原表的完整字节更新 input_sha256。换编码、换行或格式后都需重新绑定。先检查变更内容，再更新摘要。原样例及预期答案请单独保留。

Copy the closest example and edit a copy of both inputs. Inspect the changed file before computing the new digest. Store that value in input_sha256. Never rebind solely to suppress a mismatch.

~~~sh
python -c "import hashlib,pathlib;print(hashlib.sha256(pathlib.Path('source.json').read_bytes()).hexdigest())"
~~~

| 约定 / Contract | 含义 / Meaning |
| --- | --- |
| actilca.exchange/1 | 每个文件一个 study_id，研究、案例、记录三字段唯一。CSV UTF-8，JSON 十进制为字符串。One study per file. Case and record IDs are case-sensitive. |
| actilca.review-spec/1 | 使用样例字段。reference 和 target 必须不同，cases 只声明选中的两侧。明确未知填 null，不省略键。Use exactly the fields in a matching example. Explicit null preserves unknown conditions. |
| scope | scenario、reported、measured、calculated 或 proxy。声明不替代逐行证据。The declared scope never authenticates the inputs. |
| impact_per_fu | 每功能单位气候变化结果。total_id 选总量，processes 为应有单层互斥清单。只有 separate_report 且来源和背景充分才给主差值。derived_from_detail 和 unknown 不作独立总量。Supply one total ID, independent provenance and the expected direct processes per side. |
| qualified_water | 每批 kWh 和净 m³。按样例位置、direct_lte、有效样本、分离和计量覆盖及交付复核。删失样本可另带正数 sample_limit_mg_L，不能用于精确判定。One selected batch per case. Censored or late samples cannot qualify the denominator. |
| 诊断 / Diagnosis | 条件冲突优先于未知。相对容差 10⁻⁶，绝对容差 0。比较前不舍入。Process IDs and stages must align. Exact rational values drive all checks. A nonzero mismatch against zero fails. |

## 结果与完整性 / Results and integrity

result.json 保留数值、条件、出处和计算规则。四份 CSV 为 totals、contributions、differences、issues。自由文本可能加前导单引号防止公式执行，原文见 JSON。report.html 可单独离线查看。manifest.json 对六件文件绑定摘要，另存的运行回执绑定清单。报告中不可用的数值留空并说明原因。单个写入者使用新目录。中断后保留原输入，换空目录重试。

The manifest binds six outputs. Keep the operation receipt separately and verify the manifest against its digest. This checks file integrity, not data authenticity. All exact values are strings or null. Fractions retain numerator and denominator. A blocked comparison never substitutes zero for missing evidence.

~~~python
from actilca import review_file, verify_package

receipt = review_file("source.json", spec="review.json", output_dir="first-run")
if receipt["status"] == "reviewed":
    assert verify_package("first-run", manifest_sha256=receipt["manifest_sha256"])
~~~

## 证据范围 / Evidence limits

01–13 为合成示例。14 是基于 PiezoLCA v2.7.0 合成 A13 的中立输入，15–17 为人工故障。程序不访问提供方、原生批次或参考答案。以下仅限核对算术和声明，不提供背景数据库或实验数据许可。

These examples contain synthetic inputs and test-side expectations only. The product never loads an answer key, a provider or a database. No physical performance, full LCIA, scientific approval or process ranking is established.

## 0.2.1 维护说明 / Interpreting older data

- 过程 ID、终点样本 ID 和背景数据库版本中的小写完整值 unknown、missing 均表示身份或版本未知。不按子串或大小写折叠。确有同名代号时，在副本按有来源的映射重编码并重新绑定摘要。保留原件。未知过程保留可核算小计及独立总差，停用完整归因与依赖身份的份额。缺失背景版本阻止主差。
- 共享同一终点 ID 且无法区分归属时，双方均不报合格水强度。保留原量和独立有据的按批差。声明与实际选用证据有异时查看 issues.csv 和报告页首。混合来源本身不改变数值。
- 七件文件须为包内常规文件，清单和六件产物均不得使用符号链接。保留独立回执。历史结果需按原始版本回放，重点复核上述条件，禁止直接覆盖。

An exact lowercase unknown or missing in a process ID, terminal sample ID or database version is unresolved. Preserve the original. If the token is a valid local ID, document its mapping in a fresh copy and rebind the digest. Unresolved identities cannot support full attribution. Independently supported totals may remain available. Missing background versions block the primary comparison.

A shared endpoint identifier with no separate assignment blocks both water intensities. Separately metered batch energy can still be checked. Inspect scope_evidence_mismatch before interpreting a mixed source. All seven files including the manifest must be regular files in the package. Keep the independent receipt and replay older results with the original wheel.
