# 正式构建与同机测试

先从技能目录查看目标。以下命令只检查登记和本地 Git，不读任何环境文件，不探测线上。`live_verified` 始终为假。

```sh
python3 scripts/route.py --market domestic --environment prod
python3 scripts/route.py --market oversea --environment prod
python3 scripts/route.py --market domestic --environment dev
python3 scripts/route.py --market domestic --environment test
```

## 两条 main 都会自动上线

国内 main 和海外 main 分别绑定自己的私有 ACR。更新远端 main 会触发该市场的镜像构建和 Kubernetes 自动部署。用户只要求本地提交时保留本地。如果要求只推代码且不部署，不能直接推这两条 main。先说明自动上线影响，按授权使用不会触发发布的目标。已经明确授权对应市场上线时不再重复请求。不要重复触发手动发布。

1. 核对正确远端和提交、`deploy/market`、根 `Dockerfile`、`.dockerignore` 与 `deploy/docker/prod/prepare.sh`。用仓库根作构建上下文，最终阶段为 `prod`。`deploy/docker/prod/Dockerfile` 是旧工具。保持根 Dockerfile 可直接生成能独立启动的正式镜像，不能依赖测试机目录、临时文件、额外手工拷贝或启动后补配置。
2. 检查 Agent、H5、运行依赖、Nginx、市场标识、启动校验和进程管理脚本都进入同一镜像。市场对应的私有 `embedded/env.prod` 由原准备脚本校验并写入镜像。仅国内保留手机号登录公钥。海外不能复制国内配置或公钥。两边的私有目录绝不互相同步。已有构建允许缺配置时产出镜像，所以仅凭构建成功不能判断内容完整。
3. 检查默认入口能读取内置配置。没有明确迁移要求时保留此方式。外部完整覆盖会跳过默认值，不能用半套环境变量拼接。仅核对所需项是否齐备和目标是否匹配，不输出环境变量值，不读取、打包或分发无关文件、凭证和用户数据。镜像与构建日志按私有资料管理。
4. 优先用合成配置和隔离依赖跑 `tests/test_prod_embedded_config.py`、`tests/test_market_release.py` 等已有测试。真实构建与发布后分别核实 ACR 对应的源提交和镜像摘要、Kubernetes 工作负载实际使用的摘要、滚动更新、就绪及同市场业务入口。区分「已构建」「已部署」「已验证」。旧说明与自动发布约定有出入时按自动上线风险处理，另查实际发布记录。

## 国内 dev 和 test 在同一台服务器

`DEPLOY_ENV` 决定目标环境。开发和测试各自使用一份配置，不能沿用另一环境的连接或内置 prod 配置。两个数据库都要分开验证，不能只看其中一个。按项目 `docs/CI_TEST_DEV.md` 核对下表以及本机登记的逻辑库名。

| 环境 | 国内配置 | 端口 | MySQL | PostgreSQL |
| --- | --- | --- | --- | --- |
| dev | `dev.env` | 8466 | 国内 dev，只读业务数据 | 国内 dev，Agent 状态 |
| test | `test.env` | 8465 | 国内 test，只读业务数据 | 国内 test，Agent 状态 |

- 对照当前发布指针、配置来源、Server 与 MCP 的市场和环境。在已授权的容器网络里分别查真实目标及库名，核对 PostgreSQL 检查点、只读结构和 MySQL 只读权限。库名相同或目标错误时停止受影响操作，禁止换环境重试。不要用 Git 分支、进程运行模式或端口推断实际数据库。
- 国内 dev/test 使用 `deploy/ci/Dockerfile.offline`。同次发布国内和海外候选时，从同一提交分别构建，国内和海外配置、卷和登录态分开。海外 dev 与 test 分别用 `global_dev.env`、`global_test.env`，或同一环境唯一的海外专属目录配置，端口分别为 9466、9465。当前海外两环境共用海外正式库，按正式数据保护，不套用国内开发或测试库。实际目标未确认时不得写入。
- 两个候选都通过才替换原容器。复核国内 `/app/` 和海外 `/oversea/` 的版本、就绪、登录隔离和匿名鉴权。失败按相同市场和环境的既有回滚方案处理，不自动迁移、补数据或向另一个市场回退。
