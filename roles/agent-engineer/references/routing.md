# 工程定位

从技能目录执行。`--list` 只列本机登记的版本。用户询问某一市场的主线时才用 `--main`。比较两个市场时分别运行。

```sh
python3 scripts/route.py --list
python3 scripts/route.py --market domestic --version 2.1.8
python3 scripts/route.py --market oversea --version 1.0.0
python3 scripts/route.py --market domestic --main
python3 scripts/route.py --market oversea --main
```

- `market` 是业务市场，`source_market` 是代码仓的构建标识。`shared_development` 为真时，版本开发树与正式主线不在同一仓。海外请求仍只到 Global Server。不得按目录名、设备语言、当前分支或所在机器来猜市场。
- `agent` 和 `server` 分别列出仓库、远端别名、本地分支、提交、实际检出目录、是否有本地改动。只读命令不切分支、不拉取、不访问接口。`server.branch` 是本地参考分支，不保证与 App 版本或已部署后端一致，尤其不能把 dev 分支当作 dev 环境。核验接口时另查所要求的版本与实际环境。
- `worktree` 为空时使用 `git -C <repo> show <head>:<文件>` 查目标提交。编辑前在正确仓库为目标分支准备独立工作树并复查。`dirty` 为真时先查相关差异，不重置、覆盖或提交用户的其他工作。缺少市场标识、错误分支或登记冲突时先查证，禁止换用另一市场或版本。
- 接版本需求时先用 PM 的 `scripts/route.py` 核对项目、版本、渠道和文档。两套登记可能覆盖不同范围。正式稿与代码不一致时报告具体差异，不能擅自改变需求。机器人身份和渠道绑定由受信入口验权，本脚本不承担鉴权。

使用 `--environment` 单独查看[发布环境和数据库分工](deployment.md)。本机 `databases` 仅登记国内开发和测试使用的逻辑库名，禁止登记密码、连接串和其他认证信息。

## 本机登记

在 `~/.local/share/mobile-skills/local/agent-engineer/` 保存 `profile.json`。目录 0700，文件 0600，均由当前用户持有。仅登记核实过的本地 Git 根目录、远端别名、项目名和目标分支。仓库名填远端末段，去掉 `.git`。不要填访问地址、凭证或用户资料。示例使用虚构工程。

```json
{
  "domestic": {
    "project": "demo-cn",
    "agent": {"path": "~/code/cn-agent", "remote": "company", "name": "cn-agent"},
    "server": {"path": "~/code/cn-server", "remote": "origin", "name": "cn-server", "branch": "dev"},
    "databases": {
      "dev": {"mysql": "demo_dev", "postgresql": "demo_agent_dev"},
      "test": {"mysql": "demo_test", "postgresql": "demo_agent_test"}
    },
    "versions": {"2.1.8": {"branch": "2.1.8"}}
  },
  "oversea": {
    "project": "demo-global",
    "agent": {"path": "~/code/global-agent", "remote": "origin", "name": "global-agent"},
    "server": {"path": "~/code/global-server", "remote": "origin", "name": "global-server", "branch": "master"},
    "versions": {"1.0.0": {"branch": "oversea-1.0.0", "source_market": "domestic", "server_branch": "oversea-1.0.0"}}
  }
}
```

两条主线各有独立 Git 历史。只有明确登记的海外开发版本才能在国内源码仓使用 `oversea-<版本>` 分支。其他版本默认在同市场仓。`server_branch` 可指定该版本的后端参考分支。新建分支后按实际归属补登记，不沿用上一版本的路径或提交。
