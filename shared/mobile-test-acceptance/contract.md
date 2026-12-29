# 复验记录

按端、按包、按轮次单独保存私有执行记录。不得把执行记录或原始图片提交到技能仓库。使用项目现有系统时保留其原始记录，按需转换成以下格式。

- 从[本轮清单](../mobile-test-cases/contract.md)复制顶层 `market`、`version`、`platform`、`commit`、`revision`。另填非空字符串 `run`（轮次）、`time`（含时区）、`build`、`device`、`os`、`deviceType`（真机或模拟器）。
- `results` 是执行项数组。每条含清单中的 `id`、`status`（通过、失败、阻塞或待测）和 `actual`（实际结果或阻塞原因）。失败要有 `issue` 问题编号。缺项自动归入待测，不能重复填报同一个编号。
- 每条已执行结果需要 `evidence`，由一个或多个含 `path`、`sha256` 的对象构成。路径相对于本次记录的私有目录。功能证据可用脱敏日志。UI 填 `design` 标明对应设计依据，至少保留常态、边界态两张不同的 PNG 或 JPEG，检查图片能解码、内容对应、无隐私。文件摘要与类型检查不能证明图片内容正确。
- 在仓库根目录运行 `python3 shared/mobile-test-acceptance/scripts/check.py "$CASES" "$RUN_DIR/results.json"`。退出码 2 表示数据无效，1 表示还有未通过项或只有模拟器证据，0 表示当前端真机记录完整且填报通过。最终结论仍需逐条看证据，并核对另一端、缺陷复验和项目门禁。
