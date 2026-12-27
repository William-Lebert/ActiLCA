# ActiLCA

面向催化水处理研究的离线生命周期评价（LCA）结果复核工具。支持核对过程贡献与方案差异，并按合格出水净量计算单位处理电耗。

ActiLCA is an offline tool for reviewing life cycle assessment (LCA) results in catalytic water treatment. It checks process contributions, compares scenarios and calculates electricity use per cubic metre of treated water meeting a specified quality target.

**v0.2.2** · [版本说明 / Version notes](docs/maintenance.md) · [跨平台测试 / CI](https://github.com/William-Lebert/ActiLCA/actions/workflows/acceptance.yml)

## 快速开始 / Quick start

使用 Python 3.11 或 3.12，按[安装指南 / Installation guide](docs/quick-start.md)构建并安装。激活环境后，在仓库根目录运行以下合成示例，打开 `review-14/report.html` 查看结果。

Install ActiLCA with Python 3.11 or 3.12. Run the synthetic example from the repository root in the activated environment, then open `review-14/report.html`.

```sh
python -m actilca review examples/review/14-water/source.json --spec examples/review/14-water/review.json --output-dir review-14
```

本例中，目标方案每批少用 0.20 kWh，按合格出水净量折算后每立方米多用 0.05 kWh。每次复算请使用新目录。

The target uses 0.20 kWh less per batch and 0.05 kWh more per qualifying cubic metre. Use a new output directory for each run.

## 文档 / Documentation

- [数据格式与示例 / Input formats and examples](docs/quick-start.md) · [复核指南 / Review guide](docs/review.md)
- [验收流程 / Acceptance protocol](docs/acceptance.md) · [合成案例 / Synthetic cases](examples/review)

ActiLCA 核验已导出的数据及比较条件，运行时无需大模型或外部 LCA 引擎。

ActiLCA reviews exported data and comparison criteria. It runs without a language model or an external LCA engine.
