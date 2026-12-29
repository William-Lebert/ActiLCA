# 领域核验与中断恢复 / Domain checks and recovery

在新的工作目录使用本地安装的 ActiLCA。合成样例位于源码包的
[examples/domains](../examples/domains)，水处理沿用 [例 14–17](../examples/review)。
只需复制选定输入与声明。下例的样例目录名为 domains，输出目录必须尚不存在。请把回执另存到包外的新路径。

Use the installed application in a fresh workspace. Copy the selected example files.
Keep each operation receipt outside its result directory. Use a new name for each attempt.

~~~sh
actilca inspect domains/energy.json
actilca import domains/energy.json --output-dir electricity
actilca review domains/bracket/source.json --spec domains/bracket/review.json --output-dir check-01 > receipt-01.json
~~~

|输入 / Input|交付条件与单位 / Service|手算与限制 / Manual checks|
|---|---|---|
|14-water|四环素 ≤3 mg/L、130 min 内，按合格净出水 / qualified net water|PPC − PC = 1/0.8 − 1.2/1 = +0.05 kWh/m³. Per batch −0.20 kWh. 15–17 缺证、超窗、零量时停止服务比较 / withhold the service difference.|
|material-4, material-5|每个预定义服务单元 / one standardized service unit|4 − 4 = 0. Separately, 3.8 − 3.4 = +0.4 kg CO₂e. 外部已均摊，不再除以轮数 / do not divide again.|
|chemical|同级干品每 kg / per kg dry product, same grade|7 − 8 = −1 kg CO₂e (−12.5%). 制备 / preparation −2, 分离 / separation +1. Do not offset recirculated mass.|
|energy.json|每批已积分用电 / external integral per batch|100 Wh = 0.1 kWh. 峰值和时序不作积分 / no power integration, no impact factor.|
|design|同级部件 2 kN、5 年 / equivalent design per item|4 − 5 = −1 kg CO₂e (−20%). 外部独立总量，无过程分解 / external totals only, unrelated to energy.json.|
|bracket|每件支架 1 kN、10 年 / one rated bracket|5.4 − 6 = −0.6 kg CO₂e (−10%). 制备与使用 / fabrication and use −0.8 + 0.2. No water data or provider required.|

## 先核研究目标 / Check eligibility first

在包外记录研究目标、甲乙实际保证值与来源、功能单位、边界、分配及两份输入摘要。核对研究身份和质量证据后才能引用差值。
例如把 material-5 的乙侧 quality 改成 guaranteed 3 cycles 是已知冲突，改为 JSON null 是证据不足。
两侧都写三轮仍不满足五轮要求。通用声明比较双方文字，无法证明寿命、纯度、载荷、收敛或电表覆盖。
同工艺控制策略需另有适用规则。请勿将待核原量解释成策略收益。
独立总量有据但明细不闭合时只保留有依据的总差。不能将同源小计当作独立总量。

Document the target, guarantees and sources, functional unit, boundaries, allocation and both input digests separately.
Compare reported guarantees with the target before using the output. Equal labels can both fall short.
A three-cycle guarantee conflicts with five cycles. A null guarantee lacks evidence.
Never count missing values as zero. Service identity, lifetime, chemical quality, solver validity and meter overlap
require separate evidence. Do not infer control policy benefits. Check independent totals and component closure separately.

## 中断后 / After interruption

- 退出 0 仍须查看 comparison、reasons 和各项 status。1 检查读写与执行问题，2 核对请求、登记和输入，3 补齐所需条件，130 保留中断现场。复核普通文件和读取同版完整运行包均可离线进行。
- Inspect each claim even on exit 0. Check I/O and execution on 1, inputs or registration on 2, prerequisites on 3 and interrupted work on 130.
- 提交前失败须保留现场。先排查磁盘和权限，再向全新目录重做，不拼接新旧文件。调用端未收到通知时，先辨明是否已完整落盘，避免自动重算。禁止在旧结果内创建输出。
- If incomplete, keep the evidence and retry in a fresh location. If the acknowledgement is missing, examine the original destination before starting another job. Never combine remnants or write inside a result.
- 对普通报告，用当时另存的回执核对。示例仅适用于成功保留回执的情况。核对通过表示清单及六个成员与回执一致。还须核对输入身份、声明和算术。丢失独立依据时不要从待验目录补造。
- For ordinary reports use the independently saved receipt, if available. This checks the manifest and six files. Also check input identity, declaration and arithmetic. Do not derive the trusted digest from the folder being checked.

~~~python
import json
from pathlib import Path
from actilca import verify_package

receipt = json.loads(Path("receipt-01.json").read_bytes())
print(verify_package("check-01", manifest_sha256=receipt["manifest_sha256"]))
~~~

完整原生包用[同版离线核对](run-package.md)。没有独立根摘要只能核内部一致。dev4 包请用 dev4 读取。需要重新计算原生输入时才显式指定锁定的 PiezoLCA。支架等五组中立案例始终走普通核验。

Use the matching version to [verify a native run](run-package.md). Without an external digest, only internal consistency can be checked. Keep dev4 for dev4 packages. Only a new native calculation needs the pinned provider.
