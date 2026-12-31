# ActiLCA · 版本变化 / Changelog

[发行状态 / Release status](https://github.com/William-Lebert/ActiLCA/releases) · [兼容范围与回退 / Compatibility and rollback](docs/release.md)

## 0.3.0

首发前修正了保存完成时取消可能留下相反回执的问题。遇到无法确认的保存状态，请按[恢复说明](docs/run-package.md)保留现场并核验。计算公式和证据限制保持不变。

A late cancellation now checks the saved receipt before reporting an outcome. Keep any uncertain directory for verification. Arithmetic and evidence limits are unchanged.

相对 0.2.5，保留 exchange/1 导入和离线复核。新增以下能力。

- 可选调用固定的本地 PiezoLCA v2.7.0，为登记的合成水处理案例 A13 计算两种工艺的原始结果。仅准备输入需显式指定 `--prepare-only`。
- 从原始电量和合格净水量独立复算，分别判断批次和单位处理服务可比性。缺证时保留原因。
- 保存运行包和独立回执，支持同版离线复读。补充材料、化学与有限元结果的合成对照，以及超时、中断、重复写入和恢复测试。

Compared with 0.2.5, the exchange/1 import and offline review paths remain available.

- Optionally run the registered synthetic water pair A13 with a pinned local PiezoLCA 2.7.0 copy. Specify `--prepare-only` for preparation alone.
- Recalculate from electricity and qualifying net volume, check batch and service comparisons separately and explain missing evidence.
- Retain a run package and an external receipt for matching-version offline verification. Additional synthetic checks cover materials, chemistry, finite element results, timeouts, interruptions, concurrent writes and recovery.

## 0.2.5 及以前 / Earlier versions

[维护记录 / Maintenance history](docs/maintenance.md) 记录输入、证据、过程匹配和归因规则的变化。研究进度与安装包版本分别记录。

See the maintenance history for changes to input handling, evidence, process matching and attribution. Research milestones are tracked separately from package versions.
