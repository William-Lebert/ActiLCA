# ActiLCA

面向压电光催化水处理的离线生命周期评价（LCA）结果复核工具。支持核对过程贡献与方案差异，并按合格出水净量计算单位处理电耗。

ActiLCA is an offline tool for reviewing life cycle assessment (LCA) results in piezophotocatalytic water treatment. It checks process contributions, compares scenarios and calculates electricity use per cubic metre of treated water meeting a specified quality target.

**0.3.0** · [发行状态 / Releases](https://github.com/William-Lebert/ActiLCA/releases) · [版本变化 / Changes](CHANGELOG.md) · [兼容范围与引用 / Compatibility and citation](docs/release.md) · [工程测试 / CI](https://github.com/William-Lebert/ActiLCA/actions/workflows/acceptance.yml)

导入、复核和同版运行包验证都可独立运行，无需联网或大模型。只有显式运行登记的合成水处理案例 A13 才需要本地 PiezoLCA v2.7.0。只准备输入时使用 `--prepare-only`。

Import, review and verification of matching run packages work offline without a language model. Only the optional native calculation for synthetic water case A13 needs a local PiezoLCA 2.7.0 copy. Use `--prepare-only` to stop before calculation.

## 快速开始 / Quick start

使用 Python 3.11 或 3.12，按[安装指南 / Installation guide](docs/quick-start.md)构建并安装。激活环境后，在仓库根目录运行以下合成示例，打开 `review-14/report.html` 查看结果。

Install ActiLCA with Python 3.11 or 3.12. Run the synthetic example from the repository root in the activated environment, then open `review-14/report.html`.

```sh
python -m actilca review examples/review/14-water/source.json --spec examples/review/14-water/review.json --output-dir review-14
```

本例中，目标方案每批少用 0.20 kWh，按合格出水净量折算后每立方米多用 0.05 kWh。每次复算请使用新目录。

The target uses 0.20 kWh less per batch and 0.05 kWh more per qualifying cubic metre. Use a new output directory for each run.

## 研究方向 / Research direction

在只能观测部分反应状态的虚拟反应器中，多测一次水质，能否减少达到同一出水目标所需的环境负担？ActiLCA 的长期研究方向是基于仿真的具身智能，以生命周期评价指导主动感知与序贯决策。当前版本提供离线结果复核，虚拟反应器与策略学习仍在规划中。

In a partially observable virtual reactor, can one more water quality measurement reduce the environmental burden of meeting the same effluent target? Our research direction is simulation-based embodied AI, with LCA guiding active sensing and sequential decision-making. ActiLCA 0.3.0 supports offline review. Virtual reactors and policy learning are planned.

## 文档 / Documentation

- [数据格式与示例 / Input formats and examples](docs/quick-start.md) · [复核指南 / Review guide](docs/review.md)
- [验收流程 / Acceptance protocol](docs/acceptance.md) · [合成案例 / Synthetic cases](examples/review)
- [原生计算 / Native runs](docs/preparation.md) · [运行包复读 / Verify a run](docs/run-package.md) · [领域核验与恢复 / Domain checks](docs/domains.md)
- [许可 / License](LICENSE) · [引用 / Cite ActiLCA](CITATION.cff) · [维护记录 / Maintenance](docs/maintenance.md)
