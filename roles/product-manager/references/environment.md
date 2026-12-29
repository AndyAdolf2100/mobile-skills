# 环境构建

先读取用户指定项目的约定。以下命令由助手在技能仓库根目录执行。从技能软链接进入时，先解析 `SKILL.md` 的真实路径，从 `roles/product-manager/SKILL.md` 回到仓库根目录。每个产品、市场、版本使用独立工作区。先查项目约定的路径，再查 `~/.local/share/product-manager/` 下对应产品的已有目录。核对产品名、市场和版本，不跨项目套用配置。保留用户配置和历史报告。不要把真实项目路径、群标识和密钥写进技能仓库。

## 准备本机

1. 检查 `python3 --version`、`git --version` 和可用空间。支持 macOS 或 Linux、Python 3.9 以上（含 venv）、Git 2.31 以上。PM 脚本只用标准库，实际标注图片另需 Pillow 10.1 或更新版本。缺组件时优先找已有兼容版本，通过用户允许的系统包管理工具补齐。原生构建按对应仓库锁定的工具链，不用本机默认版本替代项目要求。
2. 新机器需要全局发现时运行 `python3 install.py`。新会话用 `/skills` 核对。同名技能保留原安装，专用技能只用于指定项目。按[跨入口定位](routing.md)登记项目。仓库内模拟固定使用随附版本，演练无需安装额外插件。
3. 为工作区选择仓库外的新目录。下面用虚构产品为例。第一次执行会创建隔离环境、资料目录和空配置模板。重复执行不会覆盖已有项目文件。

```sh
WS="$HOME/.local/share/product-manager/my-list"
python3 roles/product-manager/scripts/bootstrap.py --workspace "$WS"
"$WS/.venv/bin/python" roles/product-manager/scripts/bootstrap.py --workspace "$WS" --check
```

`private/` 仅本人可访问。首次建档时从 `private/project.example.json` 复制一份为 `private/project.json`，只在文件不存在时创建。配置文件权限设为 0600。已有配置按项补充，未知值留空。检查结果中 `ready` 只说明本地工具齐备，`clarify` 和 `native_issues` 分别指出待查信息和双端路径问题。

| 配置项 | 填写依据 |
| --- | --- |
| `product`、`version`、`platforms` | 产品、用户指定版本名（字符串，例如 `2.1.8`）、本轮目标端 |
| `ios_repo_path`、`android_repo_path` | 分别填两端工程根目录，绝对路径或相对工作区的路径。共用仓库时填不同的工程子目录 |
| `report_repo`、`source_branch`、`publish_branch` | 经核实的报告仓库、文档源分支、实际触发发布的分支 |
| `ci`、`site`、`reader_permissions` | 流水线、报告入口、读者权限 |
| `channel`、`inbound`、`outbound` | 渠道、已授权的收件服务和回传服务的配置名称 |
| `conversation`、`authorized_senders`、`receive_from` | 会话、成员授权范围、接入起始时间和时区 |
| `permissions`、`secret_refs` | 本项目已确认的操作边界与凭证引用名。实际权限以用户和项目约定为准。不要填密钥、令牌、带签名的地址 |

需要正式稿自动同步时，按[项目接入与回执](prd.md#项目接入与回执)配置工作区私有适配器。环境检查核对随包脚本及本地上传条件，真实生成、发布和回传需分别验证。

新项目仓库放在 `repos/`，独立版本工作树放 `worktrees/`，临时证据及核对过的报告放 `artifacts/`。已有本地仓库直接引用。只提供远端时，核实项目和访问权限后克隆到新目录。缺地址、访问权限或目标版本信息时按[接入与验收](mobile-setup.md)只问缺项。

## 检查 OSS 上传凭证

`bootstrap.py --check` 的 `oss_credentials` 单列上传条件。也可只运行[凭证检查脚本](../scripts/credential_status.py)。这个入口不会登录、上传或推送消息。不要为了完成检查打开凭证文件。

```sh
python3 roles/product-manager/scripts/credential_status.py --workspace "$WS"
```

- 用本机已确认的环境在工作区配置 `private/oss-check.json`，内容如 `{"environment":"dev"}`。只支持 `dev` 和 `test`，不能用它推断生产环境。私有目录归本人所有，权限为 0700，配置为 0600 普通文件。不要在此文件放密钥、账号、命令或路径。
- 本机项目管理员单独提供 `~/.local/share/mobile-skills/local/report-publish/scripts/check_oss.py`。工具及其安装目录归当前用户所有，不能让其他人写入。工具只接收一个环境名，使用 Python 标准库离线检查本机配置，只向标准输出写一个约定的状态码，退出码为 0。不得登录、联网、修改配置或打印凭证。该工具和私有配置不随仓库分发。
- `ok` 只表示本地格式和有效期通过。测试环境的 `fallback` 只表示已有备用账号文件。两者均未验证远端上传权限。已配置的凭证过期或失效时不换账号，开发环境不借用测试环境账号。
- `missing_env`、`wrong_env`、`missing_token`、`expired`、`invalid`、`missing_account`、`permissions`、`denied` 表示具体配置或授权问题。`unconfigured` 表示工作区未接入，`unavailable` 表示检查器不可用或无法判断。按 `message` 和 `setup` 在本机核对。单独检查遇到问题会以非零退出。本地开发就绪状态 `ready` 独立计算。
- 已绑定的手机服务核实本人、原群及版本后，调用 `check_oss(workspace)` 并仅用 `credential_message(code)` 生成固定提示。不要转发检查器原文、本机绝对路径、账号或凭证。新机器需单独恢复本机工具及已授权配置。

## 核对移动端工程

先按已有配置检查两个项目，再从各自的分支、标签、版本计划和远端引用核实目标版本。脚本只读本地，不自动更新引用。支持分别传入 `--ios-ref` 和 `--android-ref`，值为完整引用或完整提交号。未传时只列当前工作树，不能当作指定版本。对比两版要分别解析起止端点。目标与当前 HEAD 不同时，使用指定提交只读调研或独立工作树。不要覆盖未提交内容。

```sh
"$WS/.venv/bin/python" roles/product-manager/scripts/inspect_mobile.py --workspace "$WS"
```

- iOS 核对 Xcode 工程或工作区、目标应用及构建配置。需要运行时检查 macOS、Xcode、依赖、可用模拟器与项目指定方案。
- Android 核对 Gradle 工程、应用模块、对应构建变体。需要运行时检查 JDK、Android SDK、项目 Gradle Wrapper 和模拟器。
- 先看本地项目脚本及现有测试方式。需要访问服务时先用模拟数据。运行环境缺失时照常做源码调研，标明未实测。某端尚未立项时记录本端待提供，继续另一端及独立的文档工作。
- 报告验收优先复用已安装浏览器和项目的 Playwright。有条件时用 Chromium 和 WebKit，在窄屏、常用手机宽度及桌面检查实际操作。没有浏览器时可以先校验条目、资源及离线文件，注明未做视觉验收。

## 从本地演练到 CI

```sh
"$WS/.venv/bin/python" -m unittest discover -s tests -v
"$WS/.venv/bin/python" roles/product-manager/scripts/simulate.py --output "$WS/artifacts/demo-01"
```

模拟在临时 Git 仓库建立基线、比较一条按钮需求、创建文档工作树，调用画圈文档渲染器，合入临时报告分支并逐文件核对导出内容。再次演练使用新目录。模拟群消息及临时提交不会发到真实群或远程仓库。

需要真实试部署时优先沿用已授权的独立测试站点。下列 GitLab 示例仅限三份已审查的虚构演练文件，不用于任何真实报告。GitHub 上的技能仓库 CI 只留演练产物。

1. 先确定独立的预览分支、空路径、可信 Runner、SSH 主机身份、已授权的部署账号和 HTTPS 静态目录。Runner 需要 Bash、OpenSSH、curl、GNU coreutils，部署端需要 Bash 和 GNU coreutils。缺少时先澄清。不要更改正式入口或沿用其他项目的授权。
2. 将[预览模板](../assets/gitlab/preview.yml)复制到独立调试仓库的 `.gitlab-ci.yml` 和 `.gitlab.yml`。用唯一的 `pm-preview-<标识>` 替换 `PREVIEW_BRANCH`，用可信 Runner 标签替换 `PREVIEW_RUNNER`。将[打包脚本](../assets/gitlab/package.sh)和[安装脚本](../assets/gitlab/activate.sh)放进 `ci/`。设置受控变量 `PM_SSH_TARGET`、`PM_DOCS_ROOT` 和 `PM_DOCS_URL`，分别对应已授权 SSH 目标、现有静态目录和无尾斜杠的 HTTPS 根地址。使用 CI 已配置的身份，不把凭证写进仓库。
3. 只从演练的 `site/` 复制 `index.html`、`assets/before.svg`、`assets/after.svg` 到 `public/`。检查脚本和文件清单，执行 `bash ci/package.sh`。在授权范围内推送该独立预览分支。模板只创建新目录，已有同名站点会拒绝覆盖。再次试部署使用新标识。
4. 等待部署并回读 `<PM_DOCS_URL>/<分支名>/index.html` 和两张图，逐字节比较并用手机宽度验证。线上报告实际可见、流水线状态、机器人送达分开记录。正式文档按[版本交付](version-delivery.md)采用项目的发布和回退方案。
