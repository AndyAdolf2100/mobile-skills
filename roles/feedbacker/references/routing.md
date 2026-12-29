# 本机登记和查询方式

共享技能只定位工程和数据来源。原项目保留只读工具、凭证、归档、图片比对细则和发布流程。已有周报材料可直接在授权目录复核，无需重查生产数据。

## 每台执行机登记一次

在 `~/.local/share/mobile-skills/local/feedbacker/` 创建 `profile.json`。目录归当前用户且权限为 700，文件为 600。示例仅示意路径和别名。用项目自己的解释器，保留虚拟环境路径。不要将凭证写入登记文件。

```json
{
  "project": "lists-cn",
  "market": "domestic",
  "environment": "prod",
  "repo": "~/workspace/user-feedback",
  "branch": "user-feedback",
  "python": "~/workspace/app/.venv/bin/python",
  "statistics_project": "statistics"
}
```

- 当前适配国内正式反馈工程。只用与请求一致、已登记的项目。其他市场或环境未接入时说明缺项，不能切到国内正式库。
- `repo` 是原反馈 Git 工作树根目录。项目应跟踪 `SKILL.md`、`scripts/lookup_feedback.py`，忽略 `records/`，已有归档目录须为本人私有。说明文档可包含本机补充规则。查询脚本有未审查改动时先核对。
- `statistics_project` 对应同一产品的[统计项目或别名](../../data-analyst/references/routing.md)。只查反馈原记录无需登记 data。需要 data 时在本机为相应来源单独配置权限，不能借用另一项目的登记。
- 安装器保留同名技能。原有 `user-feedback` 专用工程与 `feedbacker` 角色各自独立，原有工作树、CI、链接和归档位置全部保留。

## 先在技能目录核对

下例第一条只定位反馈工程。第二条同时核对指定账号会话和业务来源。按需选择，时段汇总使用 `--source prompts`。这些命令不接受反馈正文、编号、账号或密钥，不查业务数据。

```sh
python3 scripts/route.py --project lists-cn --market domestic --environment prod
python3 scripts/route.py --project lists-cn --market domestic --environment prod --source ops --source business
```

逐项核对返回的项目、市场、环境、分支、提交和时区。按 `guide` 读取反馈工程的专用说明，按 `data` 中各来源的说明复核只读工具、真实环境和授权。反馈与 data 的登记需对应同一产品，统计分支有本地改动时核对口径。某来源未登记或无法核验时，单独核对其他可用来源，缺少的部分写「未取得」。定位成功只代表本机工程匹配。

## 只读工具参数

确认查询范围后，以 `repo` 为工作目录，用返回的 `python` 运行 `lookup`。参数按下表选择一种。仅处理本机已核验的标识，禁止把反馈内容拼入 shell 命令。使用工具在本机已有的授权，检查目标环境、实际库与只读事务。若配置或归档位置被环境变量改写，先核实其来源与授权。凭证和原始查询输出不进对话、日志或 Git。

| 用户给出的范围 | 本机工具的参数 |
| --- | --- |
| S 开头的反馈编号 | `--feedback-id S12345`，保留编号中的前导零 |
| 明确的数字反馈 ID | `--feedback-id 12345` |
| 用户 ID | 位置参数 `12345`，可以列多个已获准的账号 |
| 某账号某日的反馈 | `12345 --daily 2025-05-01`，北京时间当日零点至次日零点，含起点不含终点 |

示例编号均为虚构。数字 ID 为十进制正整数。仅拿到一串未注明用途的数字时，先确认是反馈 ID 还是用户 ID。不要混用两种查法。`--daily` 需要账号，不能用它推算全站反馈。全站汇总由 data 按授权范围核对。

单条结果留在原工程的私有 `records/`，按日归档使用日期子目录。先查已有证据是否与目标条目、账号和时间一致。查无记录、原文存在但未关联账号、权限不足、查询失败分别说明。
