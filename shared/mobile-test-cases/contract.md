# 执行清单

正式场景放在 `test-cases/<domestic 或 oversea>/<版本>/<ios 或 android>/cases.json`。每端独立维护。参考[国内 iOS 用例](../../test-cases/domestic/2.1.7/ios/cases.json)和[国内 Android 用例](../../test-cases/domestic/2.1.7/android/cases.json)。

- 顶层的 `market`、`version` 和 `platform` 与路径一致，`commit` 是核实的完整提交号，`groups` 列出该端适用的需求组。依据来自本版正式文档与对应原生代码，另在版本说明列明不适用项。
- 每个 `cases` 条目包含稳定 `id`、需求序号 `group`、优先级 `priority`、标题 `title`、前置条件 `pre`、步骤 `steps`、功能预期 `function`、界面预期 `ui`、来源 `source`。来源为原生仓唯一可匹配的文件相对路径或路径后缀和行号。行号应指向关键路径，不能只引用一个恰好存在的文件。
- 在仓库根目录执行下列命令，用本机登记的原生仓位置和私有输出目录。清单保留市场、版本、平台和内容摘要。每个场景生成 F 与 UI 两行。静态校验只检查结构和来源存在，业务含义由测试工程师逐项复核。执行表保存在技能仓库外。

```sh
python3 shared/mobile-test-cases/scripts/plan.py test-cases/domestic/2.1.7/ios/cases.json \
  --repo "$IOS_REPO" --output "$RUN_DIR/plan.json"
```
