# 日报周报服务

这里是可独立审阅的源码副本。下载仓库和安装技能都不会创建群绑定、启动进程或发送消息。仓库不带运行目录、账号、群名、签名、工作记录或历史报告。

## 先做离线检查

用 macOS 或 Linux 的 Python 3.9 及以上版本，在仓库根目录运行以下命令。

```sh
python3 -B -m unittest discover -s tests -p 'test_work_report_service.py' -v
```

测试在独立进程和临时用户目录中运行，禁用网络和子进程。用合成报告检查定时任务、用量分桶、修订、原群授权和附件回执。测试不依赖钉钉、Codex 登录或私有项目。

## 已授权机器上的运行条件

| 功能 | 需要的本机依赖 |
| --- | --- |
| 启动 | POSIX 文件锁、已有的 `agent-qa/codex_boot.py`。常驻进程等本次开机内检测到 Codex 后才工作。 |
| 日报和周报 | Git、已授权的 Codex CLI、`daily-work-report` 与 `stylist-weekly-report`。模型只读本地证据，生成结构化草稿。 |
| 用量 | `usage.py` 调用单独安装的 `~/.codex/skills/daily_used_report/scripts/read_usage.py`，不包含该技能或其认证信息。测试使用模拟返回值。 |
| 通知和收件 | 原群已配置的签名机器人，及持有人已授权的钉钉 Workspace CLI。正文和附件使用不同的发送身份。 |
| 附件 | [共享附件模块](../../shared/dingtalk_attachments/README.md)。默认取仓库内 `shared/`，单独部署可将 `WORK_REPORT_SHARED` 设为含 `dingtalk_attachments/` 的可信绝对目录。 |
| 截图 | 可选的 `WORK_REPORT_IMAGE_HOST` 只填核实过的图片域名。未配置时不选外链图。优先核对 PNG 哈希，需比较经转码的图片时安装 Pillow。 |

服务先检查显式配置的 `$CODEX_HOME/skills`，再按顺序查找 `~/.codex/skills`、默认安装位置 `~/.agents/skills`。未安装时可直接读取 `WORK_REPORT_SHARED` 或仓库自带的 `shared/`。本机指定路径须为绝对路径。允许安装器将技能目录链接到已知来源，技能文件本身须为本人所有、他人不可写的普通文件。

`WORK_REPORT_BACKEND` 可指定可信后端工作区绝对路径，默认从用户主目录下的 `workspace/backend` 读取。本地 Git 工程名为 `ai_closet_stylist`、`statistics`、`user-feedback`、`online-risk`。周报可用 `ai_closet_report/local-reports` 下的已核实发布记录。未取得证据时明确缺项。更换工作区不会切换接收群。

私有状态沿用 [固定绑定](../../shared/dingtalk_attachments/bindings.py) 的 `work-report` 目录，即用户主目录下的 `workspace/backend/work-report-bot/var`。目录仅限本人读写访问，权限为 0700，配置文件为 0600。需已在本机完成下列配置与授权核验。

- `group.json` 包含已核实的 `owner`、`bot`、`group`、`profile`、`dws` 和起始时间戳 `start`。附件发送前按原通道重新核对绑定。
- `robot.json` 保存正文机器人的 `token` 和 `secret`。部署者须先核对机器人与收件群一致。

不要在仓库内填写真实值、复制运行目录或重新绑定。若缺少已授权的本机配置，只运行离线检查。

## 启动与送达

仅在原服务已停止、确需替换实例且具备相应授权时，在此目录以两个独立进程分别运行 `python3 -B run.py schedule` 和 `python3 -B run.py listen`。**这两个入口会执行真实任务并可能发群消息**，启动后可能补发最近一期未处理的报告。每个进程复用对应的本机排他锁。需要 macOS 启动配置示意时，`python3 -B install.py schedule` 或 `python3 -B install.py listen` 只向标准输出打印未启用的模板，不写文件、不注册或重启服务。

- 按北京时间每天 22 点出日报，周五 22 点另出本周一至周五的周报。每天 10 点另按日期顺序出前五天的用量报告，缺失或重复账单不算零。
- 只接收绑定群中经核实的本人真实提及。修订另发并保留原稿。按明确请求取回一份已成功发送的日报或周报时，程序重新生成纯文本或 Markdown 附件，去掉私人信息、图片链接和内部元数据。用量报告不参与修订和取回。
- 正文回执只说明接口受理。附件需核对任务、目标和消息回执。出现 `unknown` 时按原请求号核对，禁止删除记录或换号重发。两种回执均不代表已读。
