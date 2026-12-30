# Mobile Skills · 产品、数据、Agent 工程、用户反馈与移动端测试

当前提供六个角色和九项共用技能。PM 维护的**画圈文档就是正式产品需求文档（PRD）**。开发和测试都按同一版本、同一条目验收。

- `roles/product-manager/` 是产品经理入口。
- `roles/product-feature-news/` 是 PM 的调研助手，负责调研、记录和按既有授权回传钉钉。
- `roles/data-analyst/` 是数据分析师入口，小名 data。按[本机登记](roles/data-analyst/references/routing.md)定位统计工程，核对环境后只读查询。
- `roles/agent-engineer/` 是资深 Agent 工程师入口。按[工程登记](roles/agent-engineer/references/routing.md)区分各市场的开发分支、独立主线与后端，负责故障定位、代码维护和回归。
- `roles/feedbacker/` 是用户反馈核查员入口。按[本机登记](roles/feedbacker/references/routing.md)定位原反馈工程，按需与 data 核对事实，交付有证据的 HTML 报告。原有 `user-feedback` 工程、技能链接和归档继续保留。
- `roles/test-engineer/` 是测试工程师入口，称呼 tester。负责按市场和版本分别准备 iOS、Android 功能与 UI 用例，并按证据跟踪问题与复测结果。
- `shared/` 存放测试用例生成、用例验收、画圈文档、版本文档监控、红圈标注、OSS 上传和报告发布。已有项目继续使用其专用生成器。
- [版本文档监控](shared/latest-version/SKILL.md)仅跟踪国内版已上线的画圈文档，按授权推送变更。它与 QA 核验独立，可单独调用或接入工作流。安装技能不会启动后台进程或发送通知。
- [工作日报](shared/daily-work-report/SKILL.md)按天梳理可核实进展、工时与明日计划。[项目周报](shared/stylist-weekly-report/SKILL.md)按周核对版本、截图、反馈和风险。手动起草与[定时服务](services/work-report-bot/README.md)分开，安装技能不会自动发群。
- [钉钉附件](shared/dingtalk_attachments/README.md)供已接入的本机服务共用。新机器人登记原群后可自动复用同一持有人的唯一授权账号。文件按原群授权发送，回执逐份核对，群配置与历史报告留在本机。
- 既有机器人的收件、鉴权、加密交付和日报仍由项目自己的服务运行。技能包不启动第二个收件服务。

> PM，清单国内版 2.1.8，只改第 3 条。把右上角的「＋」换成「新建」，点击后打开的页面不变。先给我看画圈文档。

在已接入的钉钉、终端或能访问同一工作区的 ChatGPT 里都可以这样说。PM 先按项目、市场和版本找到工程、分支和已有文档，核实当前线上体验与改动的可行性，只改指定内容并保留其他截图。证据缺失或发现异常时[主动上报](roles/product-manager/references/review.md)。

> data，国内正式昨天 10 点到 11 点有多少条用户输入？其中多少条有保存的回复正文？

data 核对统计范围、时间和数据完整性。查询指定账号的 Agent 会话时走已授权的 `/ops` 入口。跨账号的时段汇总使用统计项目的用户输入查询。安装技能后，每台机器需单独登记统计来源和已有授权，安装包不包含凭证。

> feedbacker，帮我核查这条反馈，看看是哪一轮开始出错的，再请 data 查查同类问题影响了多少人。

feedbacker 先确认反馈和账号归属，再按需[与 data 核对证据](roles/feedbacker/references/evidence.md)。个案核查默认用 `roles/feedbacker/scripts/report.py` 生成 HTML，列出结论、依据和待查项，涉及对话时可直接定位异常轮次。有发布授权时，按原项目 CI 发布经审核的脱敏版本，打开核验后返回链接。明确只在本地处理或缺少发布授权时，报告仅保存在本机。仅查记录不发布报告。

> Agent 工程师，帮我查一下海外 1.0.0 换外套后为什么会丢掉指定的内搭，先复现，暂不修改。

工程师先定位对应市场的工作树和业务后端，再验证当前对话、选中单品、工具返回和最终卡片。安装后需在本机登记工程。按[发布规则](roles/agent-engineer/references/deployment.md)核对正式镜像、自动部署和同机测试环境。定位只读，不自动切换分支、访问真实用户数据或部署。

工程师与 data 的[早晚复盘](roles/agent-engineer/references/prompt-review.md)按北京时间 08:00 和 22:00 划分时段。本机读取已授权的国内正式 Prompt 报表，在 `~/workspace/backend/agent-reviews/index.html` 汇总带图表和脱敏证据的 HTML。定时任务和取数适配器在本机单独配置，安装角色不会产生新的定时任务。

> tester，按清单国内版 2.1.7 的正式需求，分别整理 iOS 和 Android 的功能与界面用例。先列出源码差异和需要实测的地方。

测试工程师用 `roles/test-engineer/scripts/route.py` 核对[项目和版本登记](roles/product-manager/references/routing.md)，分别记录两端的确切提交。[编写用例](shared/mobile-test-cases/SKILL.md)时，用 `shared/mobile-test-cases/scripts/plan.py` 将已审查的场景拆成独立的功能和界面检查项，保留前置条件、操作步骤和预期。功能与业务规则以已确认的 PRD 为准，界面样式优先对照同版本 UI 稿。有冲突时遵照需求，并说明差异。优先支持国内项目，海外项目单独登记和验收。

[验收用例](shared/mobile-test-acceptance/SKILL.md)时，先用 `shared/mobile-test-acceptance/scripts/check.py` 核对执行记录和证据归属，再按实际结果分端判断。区分源码检查、模拟结果与设备实测。缺少证据时标明待测或阻塞，不能用一端的结果替另一端验收。测试使用模拟资料，不写业务环境。有发布授权时，按原项目 CI 发布脱敏的问题报告，核实链接后交付。安装技能不会自动测试、发布、部署 App 或发送群消息。

[分市场和平台查看移动端测试用例](test-cases/README.md)

## 目录导航

```text
mobile-skills/
├── roles/
│   ├── product-manager/           需求、版本、环境检查、正式文档同步
│   ├── product-feature-news/      调研、记录和日报
│   ├── data-analyst/              统计、指标复核与异常分析
│   ├── agent-engineer/            国内与海外 Agent 维护、排障与回归
│   ├── feedbacker/                用户反馈核查、归档与 HTML 报告
│   └── test-engineer/             分端测试、问题跟踪与复测
├── services/work-report-bot/     日报周报服务源码与离线测试
├── shared/
│   ├── daily-work-report/         工作日报
│   ├── stylist-weekly-report/     项目周报
│   ├── dingtalk_attachments/       钉钉文件交付与回执
│   ├── mobile-test-cases/         分端功能与 UI 用例
│   ├── mobile-test-acceptance/    用例验收与证据核对
│   ├── final-version-comparison/  画圈文档
│   ├── latest-version/            国内版线上需求文档监控与通知
│   ├── red-circle-docs/           红圈标注
│   ├── oss-upload/                图片上传与回验
│   └── report-publish/            报告发布
├── tests/                        离线测试
├── .github/workflows/            GitHub CI
├── install.command               Mac 双击安装
└── install.py                    安装与去重
```

每个技能从 `SKILL.md` 进入。PM 的 `scripts/bootstrap.py` 检查工作区，`scripts/credential_status.py` 可单独[检查 OSS 凭证](roles/product-manager/references/environment.md#检查-oss-上传凭证)。例如在已绑定的本机或产品群说「PM，检查清单国内版 2.1.8 的 OSS 上传凭证有没有过期」。缺配置时按中文提示在本机补齐，不要把凭证发进聊天。

## 一次安装

若有仓库的 SSH 访问权限，新电脑可用以下命令获取并安装。已有本地仓库时直接在该目录安装。

```sh
git clone git@github.com:AndyAdolf2100/mobile-skills.git "$HOME/workspace/mobile-skills" && "$HOME/workspace/mobile-skills/install.command"
```

macOS 或 Linux 需要 Python 3.9 及以上版本。先把整个文件夹放在准备长期保留的位置。Mac 可双击 [install.command](install.command)，也可以在文件夹里运行以下命令。

```sh
python3 install.py
```

默认安装到 `~/.agents/skills`。显式设置其他 `CODEX_HOME` 时安装到该目录下的 `skills`。同时检查上述目录和 `~/.codex/skills`，按技能声明名称跳过已有版本，只为缺少的技能创建软链接。重复运行保留已有技能和个人指令。已有同名的项目专用技能继续按原项目使用。勿删除或移动被链接的目录。若此前安装过其他来源的 PM，核对是否提供 `scripts/route.py`。

默认在个人 `AGENTS.md` 追加一次 PM、调研助手、data、Agent 工程师、feedbacker 和 tester 的入口约定。只装技能可用 `python3 install.py --without-rules`。在新的 Codex 会话用 `/skills` 核对。每项都能单独调用。

| 技能 | 什么时候用 |
| --- | --- |
| [产品经理](roles/product-manager/SKILL.md) · `$product-manager` | 称呼 PM 或交代版本需求，按项目定位、调研、核对可行性并协调交付 |
| [产品调研](roles/product-feature-news/SKILL.md) · `$product-feature-news` | 研究产品现状、用户反馈或竞品动态，保存依据，并向已授权的原钉钉群交付一次 |
| [数据分析师](roles/data-analyst/SKILL.md) · `$data-analyst` | 称呼 data，按指定环境核实业务指标、Agent 会话与时段内的用户输入，交付脱敏结论 |
| [资深 Agent 工程师](roles/agent-engineer/SKILL.md) · `$agent-engineer` | 维护国内、海外穿搭 Agent，核对分支和接口，复现并修复故障，验证市场隔离 |
| [用户反馈核查员](roles/feedbacker/SKILL.md) · `$feedbacker` | 按反馈编号、反馈 ID 或账号核对原始记录，调查个案、按日归档或整理反馈周报 |
| [测试工程师](roles/test-engineer/SKILL.md) · `$test-engineer` | 称呼 tester，核对目标市场、版本和双端测试范围，跟踪问题与复测 |
| [编写测试用例](shared/mobile-test-cases/SKILL.md) · `$mobile-test-cases` | 按正式需求和两端源码，生成各自的功能与 UI 检查项 |
| [验收测试用例](shared/mobile-test-acceptance/SKILL.md) · `$mobile-test-acceptance` | 结合各端证据核对结果，记录问题、待测项和复测结论 |
| [画圈文档](shared/final-version-comparison/SKILL.md) · `$final-version-comparison` | 对比线上现状与改后效果，同源生成网页、Markdown 和离线版 |
| [工作日报](shared/daily-work-report/SKILL.md) · `$daily-work-report` | 核对当天工作、工时和后续计划 |
| [项目周报](shared/stylist-weekly-report/SKILL.md) · `$stylist-weekly-report` | 按版本整理进展、截图、问题与下周计划 |
| [版本文档监控](shared/latest-version/SKILL.md) · `$latest-version` | 检查国内版线上画圈文档的变化，按授权推送通知，不触发 QA 核验 |
| [红圈标注](shared/red-circle-docs/SKILL.md) · `$red-circle-docs` | 在脱敏副本画圈、标子项编号。实际画图需要 Pillow 10.1 或更高版本 |
| [OSS 上传](shared/oss-upload/SKILL.md) · `$oss-upload` | 独立处理审核过的文件，按目标和内容复用，增量上传并回读核验 |
| [报告发布](shared/report-publish/SKILL.md) · `$report-publish` | 核实读者权限，准备发布文件，核对报告 CI 及线上结果 |

## 在多台电脑更新技能

软链接指向本机的仓库。修改链接指向的文件会改变这台电脑上的技能。只有把审核过的通用改动提交并推送到 GitHub，其他电脑才可以拉取。安装程序不会自动推送或定时拉取。项目专用的同名技能独立保留。要共享其中的改进，先把通用部分整理到本仓库，去掉项目资料和凭证。

本机已有同名项目技能时，先核对其专用脚本和调用路径。指定要关联的技能可将原目录完整保留到仓库外的 `~/.local/share/mobile-skills/local/<技能名>/`，再把原安装位置链接到对应的 `shared/<技能名>/`。画圈文档保留旧项目的字典调用，红圈标注支持 Playwright 截图和静态图编号，报告发布继续使用项目自己的授权工具。按原项目验证后再投入使用。专用工具、项目模板与凭证不随 Git 分发。

其他电脑在已有仓库内运行 `git pull --ff-only` 后重开 Codex 会话。若增加了新技能，再运行 `python3 install.py` 补齐。遇到分支分叉或本地冲突时保留两边修改，核对后再更新。

## 统一的产品经理入口

称呼 PM 或同时要调研和定方案时，`$product-manager` 牵头。它负责[需求登记、长期偏好、规划、交互方案、验收和交付回顾](roles/product-manager/references/product-work.md)。已有渠道的私有材料由原服务保管。[渠道交接脚本](roles/product-manager/references/prd.md#从渠道清单接续)按项目和版本将可核对的文字变化整理成私有修改单。PM 按原意和授权更新同一份正式稿，避免重复登记和误发。

只想了解同类产品时可直接说「调研一下同类应用最近怎么做首次引导」。`$product-feature-news` 核查事实、记录结论，再按[既有授权向原钉钉群交付一次](roles/product-feature-news/references/delivery.md)。查询记录、PM 内部核对、明确不发或缺少绑定时不发群。日报沿用原服务。PM 决定是否将研究建议提交用户确认，调研助手不写正式需求。

PM 可按实际任务读写本地项目文件、读取已授权的数据和做分析。支持[查看或调整 PM 的模型和思考等级](roles/product-manager/references/access.md)，可只改本次，也可设置后续默认值。生效范围是接入该设置的新 PM 执行任务。安装技能不会改变系统权限。

## 维护一份正式 PRD

按[正式产品文档的维护与交接](roles/product-manager/references/prd.md)登记原项目生成器读取的条目源。**获准修改正式稿后，PM 默认同步同一份画圈文档。** 界面变化时主动补齐对应截图，其余条目和图片保持原样。查询、仅登记和预览不触发同步。明确只保存在本地时用 `--apply --local-only`。

每个项目按[自动同步说明](roles/product-manager/references/prd.md#正式改稿后自动同步)接入本机私有适配器。未配置或未核验线上结果时，只报告实际完成的步骤。在技能仓库根目录可分别只读检查源稿和当前修订的同步回执。

```sh
python3 roles/product-manager/scripts/prd.py --project lists-cn --version 2.1.8
python3 roles/product-manager/scripts/sync_prd.py --project lists-cn --version 2.1.8
```

## 让各入口找到同一版本

先按[环境构建](roles/product-manager/references/environment.md)和[项目登记](roles/product-manager/references/routing.md)在执行机上配一次本地路径。每个项目和版本共用一份私有登记。不同市场分开。消息正文不能指定可执行命令、凭证或授权。重复消息先核对已有记录。

换电脑只需重装一次技能，按新机器实际路径恢复项目登记。仓库包含日报周报服务源码和共享附件模块。私有配置、业务项目源码、运行状态、上传与同步适配器和授权不会随包复制。钉钉或微信需要[接入已验权的收件服务](roles/product-manager/references/mobile-setup.md)，ChatGPT 需要连接相应本机工作区。公开文档、群内加密清单和应用部署各走自己的授权流程。

取图按 [iOS → Android → H5](shared/final-version-comparison/references/screenshots.md) 核对各端起止版本和同一状态。仅缺失的原生图才用匹配的 H5 补图。已有项目按[文档交付](roles/product-manager/references/version-delivery.md)续写，使用原生成器和原链接。

## 本地演练

需 Git 2.31 及以上版本。在技能仓库根目录执行。以下命令创建独立工作区，演练使用虚构资料。再次演练选择未使用的输出目录。

```sh
WS="$HOME/.local/share/product-manager/my-list"
python3 roles/product-manager/scripts/bootstrap.py --workspace "$WS"
"$WS/.venv/bin/python" roles/product-manager/scripts/simulate.py --output "$WS/artifacts/demo-01"
```

打开 `$WS/artifacts/demo-01/site/index.html`。同目录还有离线版和 Markdown，上一级有模拟记录 `trace.json`。仓库 CI 只测试并保存虚构样例，不会发送群消息、上传 OSS 或部署真实报告。
