# 分端核对

按 [PM 项目登记](../../product-manager/references/routing.md)为每个市场和版本绑定独立的项目 ID、正式 PRD、原生工程与固定提交。核对目标远端与设备包号。工作区有其他修改时用精确提交的导出，不改开发者的检出。不要因版本号相同就共用国内和海外代码。

在 `~/.local/share/mobile-skills/local/test-engineer/profile.json` 单独登记测试仓。目录 700、文件 600、归当前用户，示例如下。未接入的市场省略。登记不提供发布权限。

```json
{
  "domestic": {"project":"lists-cn","repo":"~/workspace/tester","branch":"tester"},
  "oversea": {"project":"lists-global","repo":"~/workspace/global-tester","branch":"tester"}
}
```

在角色目录运行 `python3 scripts/route.py --project lists-cn --market domestic --version 2.1.7`。脚本只读核对本机登记与分支。按实际市场核对正式页面、语言、账号与服务配置。跨版本沿用的场景重新检查，已变化的需求按新版重写。必要时保留旧用例编号的映射。

通用技能库的 `test-cases/<市场>/<版本>/<平台>/` 只保存经审核的可复用用例。缺陷证据、报告与执行资料按项目规则保管。使用原测试仓的说明和检查器，先核对输出、脱敏、历史版本和回退能力。获得授权后只推送指定测试分支，核实 CI 发布的版本号、提交与内容。分别验证两端入口、问题链接、筛选和移动端换行。提交技能或更新测试目录不会自动授权发群。
