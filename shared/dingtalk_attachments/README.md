# 钉钉附件

本机服务在确认本人当前要求、授权范围、接收群和文件内容后，调用同一套钉钉 Workspace CLI 上传与回执查询逻辑。通过原群绑定的个人授权账号发送文件，文字仍由原机器人回复。安装技能不会登录、创建机器人或发消息。

| 本机通道 | 绑定来源 |
| --- | --- |
| `product-rd` | 产品研发服务的私有收件配置 |
| `pmo` | PMO 的媒体通道和经授权的桥接持有人。五个协作角色只共用已核实的原群 |
| `qa`、`fixqa`、`monitor`、`adviser` | QA 原群。每个角色独立记账 |
| `latest-version` | 版本核验原群。与收件服务核对同一授权人 |
| `work-report` | 日报周报服务的原群 |

各通道的本地配置位置见 [bindings.py](bindings.py)。缺少有效绑定时停止，不能改投其他群。通用发送器不赋予聊天模型执行权限，不接受从群消息中拼出的路径、群号或命令。群中可提出的任务以各收件服务支持的能力为准。

## 新增机器人

新服务只保存一份已核实的原群收件配置。共享模块在每次调用时读取，无需修改通道名单或重启。由本机受信的绑定程序在 `~/.config/dingtalk-bots/<通道名>/group.json` 写入 `owner`、`group`、`bot` 三个不同的标识。通道名以小写英文字母开头，只含小写英文字母、数字和短横线，最长 49 位。通道目录权限为 0700，配置文件为 0600。内置通道保留原绑定，不能用同名配置覆盖。

- 同一持有人在既有内置通道中只使用一个有效账号时，自动复用其 `dws` 和 `profile`。未匹配或匹配多个账号时，在本机同时指定两项。接收群和机器人标识始终来自新服务自己的绑定。设置 `attachments` 为 `false` 可单独关闭附件。
- 在仓库的 `shared/` 目录执行 `python3 -B -m dingtalk_attachments.check` 可检查所有本地通道，增加 `--channel design` 只看指定通道。仅输出本机配置状态及缺项，不连接钉钉。未部署的内置通道也会显示缺项。
- 新服务套用下方调用方式。先验明本人在本群真实提及该机器人，按本轮完整语义确认文件要求。将绑定摘要和稳定请求号随任务保存。路径由服务从已审核的本次产物中选出。不要把聊天文本或模型生成的路径传给发送器。

```python
from dingtalk_attachments import outbox

# 配置名固定。收件字段均来自已验权的消息元数据。
pin = outbox.receiver_binding("design", owner=sender_id, group=conversation_id, bot=mentioned_bot_id)
# 仅在本次文件交付获明确授权、产物经核对后执行。
states = outbox.deliver("design", request_id, approved_files, expected_binding=pin)
```

需要逐份检查是否撤回时，传入无参回调 `before_send`，仅在明确返回 `True` 时发送下一份。添加或撤销绑定在下次调用生效，已接收的任务不能随身份变更转投。自动配置只接通发送和查回执的能力。收件服务负责界定本角色可发的内容，未经接入的第三方机器人不会被扫描或修改。

## 本机调用

在仓库的 `shared/` 目录运行。下面的示例使用虚构请求号与占位路径。完整文件路径须指向当前用户所有、没有软链接和额外硬链接的普通文件。只传已经核对并允许向该群交付的文件。模型输出和群聊原文不得作为调用参数。

```sh
python3 -m dingtalk_attachments --channel work-report --request-id example-001 --file /absolute/path/weekly.pdf
python3 -m dingtalk_attachments --channel work-report --request-id example-001 --status
```

第一行只在本机验证配置、文件和大小，不能证明远端权限有效。仅在用户明确授权该次投递时才加 `--deliver`。重复的 `--file` 表示同一请求的多份附件。第二行只核对已经提交的任务，不上传文件。支持网页、视频、图片、常用办公文档和文本，单件上限 50 MiB，单批最多 10 件、合计 100 MiB。具体服务可限制类型和数量。

原有服务可导入 `dingtalk_attachments.outbox`。在收件验权时保存 `fingerprint(config)`，通过 `deliver(channel, request_id, paths, expected_binding=...)` 核对交付前的授权和群是否一致。附件接口只处理受信调用方已经审查过的文件，不替代脱敏或授权检查。

## 回执

本机在 `~/.local/state/dingtalk-attachments/` 保留私有回执。每次授权固定一个请求号。先保存文件摘要和待核状态再提交，取得任务号后立即保存。只有投递成功、会话匹配且存在消息 ID 时才记为成功。成功不表示用户已读。部分失败或回执不明时停止处理剩余文件，按原请求号查证。重复请求不会再次上传，换文件或换群不能沿用原请求号。确定需要重新投递时，应只选择未送达的文件并取得新的明确授权。
