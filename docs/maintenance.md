# ActiLCA 版本维护 / Version maintenance

| 版本线 | 基线与职责 |
| --- | --- |
| 0.1.x | 从 b34bb65c97468cf75af6fc4c287fa87021246053 维护。保留 exchange/1、inspect、import、Python API、退出码及回执。基线通过 [六项 CI](https://github.com/William-Lebert/ActiLCA/actions/runs/51971319548)。 |
| 0.2.x | 保留 0.1 的正常与失败路径，新增独立核验。review-spec/1 和 review-result/1 分开管理。 |

对影响已交付版本的缺陷，在最早受影响的维护线上保留最小失败样本、修复和对应测试，再将适用修复带到新版本。修改单位、服务、精度或证据含义时先列出影响并复核受影响的输出。补丁需有实际修复，不预占版本。发布前从同一干净提交独立构建两次并核对字节，运行平台矩阵并保存每次运行的提交、安装包摘要与差异。历史研究输出与原安装包单独留存。标签、Release 和归档按维护者授权办理。

The 0.1 line preserves the original exchange and import contract. Reproduce shared defects on the earliest affected line and forward the fix and regression test. Recheck scientific outputs and preserve the original inputs and wheel. A passed test run does not publish a release.

### 0.3.x

安装、版本隔离与回退见[使用说明](release.md)。发现错误归因、单位偏差、覆盖原件或泄露时，停止使用受影响结果，保留原证据。先用独立合成样例复现。记录受影响版本、修复范围、重算方法及平台复验结果。安装或回退失败时暂停推荐对应平台。

See [compatibility and recovery](release.md). If attribution, units, integrity or confidentiality are in doubt, withhold affected results and preserve the originals. Reproduce with synthetic inputs and document affected versions, fixes, recalculation steps and platform checks. Suspend a platform recommendation if installation or rollback fails.

### 0.2.1

保留 0.2.0 的中立输入、命令、七件输出和闭合公式。新增证据与身份检查，见[复核指南](review.md)。修复只影响 review、验包及验收工具。共享的 exchange/1 读写保持不变。

The patch retains exchange/1, report formats and arithmetic. See the [review guide](review.md) for the stricter checks on identity, evidence and package contents.

### 0.2.2

水处理核验保留每批电量差的精确值和状态，见 HTML 末尾的主张表。若原表净交付量为零且声明了另一数值，同时报告零分母和净量冲突。未提供净量仍按缺证处理。两个问题均可在 0.2.0 和 0.2.1 复现。公式、输入格式和七件输出结构不变。

The HTML claim table now includes the exact batch electricity difference and its status. A zero recorded volume and a conflicting declared net volume produce both diagnostics. Missing volume remains distinct from zero. These fixes apply to reviews made with 0.2.0 and 0.2.1. Preserve the original report and rerun affected cases in a new directory.

新增公开算例必须独立合成。实验数据、论文提取值、盲算文件及可反推原始数据的输出留在获准的本地空间。提交前逐项审核样例来源、提交范围和实际构建产物。

Use independently constructed synthetic inputs for new public examples. Keep experimental records, literature extracts, blind tests and identifiable derivatives in authorized local storage. Review provenance, outgoing commits and built artifacts before sharing.

### 0.2.3

当声明的净交付量为零，而原表水量缺失、低于检测限或定量限，或为正数时，新增 `zero_declared_volume` 诊断。原表若没有精确水量，保留缺证原因，比较从证据不足改为不可比。声明不能替代计量。已记录的零值仍使用 `zero_volume`。批电差、强度公式和文件格式不变。

A zero net volume in the declaration now triggers `zero_declared_volume` when the source volume is missing, censored or positive. Without an exact source volume the comparison changes from insufficient evidence to not comparable, retaining the original evidence gap. A recorded zero still uses `zero_volume`. Batch electricity, intensity formulas and file formats are unchanged.

### 0.2.4

同一案例中，多条贡献记录共用一个过程编号时，过程差保留全部原始出处，不再选取其中一条作为唯一操作数。若清单中同一编号被重复声明，明细不再沿用最后一条声明的名称和阶段。两种歧义仍阻断过程差，符合条件的独立总量差可以单独复核。不同案例可以使用相同的过程编号。

When several contributions share a process ID within one case, the comparison retains every source reference and leaves the ambiguous operand key empty. Duplicate declarations no longer assign a name or stage by input order. Both cases still block process attribution. Independently supported totals remain eligible for review. Matching IDs across distinct cases are valid.

### 0.2.5

过程编号一致时，只有双方均声明了过程，且阶段已知、相同，才标为匹配。缺少过程声明显示 `undeclared_process`。任一阶段为空值或 `unknown` 时显示 `unknown_stage`。只有已知阶段不同时才显示 `stage_mismatch`。这些情况仍阻断过程归因，不影响有独立证据的总量差。旧报告请保留，在新目录复核受影响的配对。

Matching process IDs require declarations on both sides and equal, known stages. An absent declaration yields `undeclared_process`. A null or `unknown` stage yields `unknown_stage`. Only different known stages yield `stage_mismatch`. These cases still block attribution without suppressing independently supported total differences. Keep earlier reports and rerun affected pairs in a new directory.
