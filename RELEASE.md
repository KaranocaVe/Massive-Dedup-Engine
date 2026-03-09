# Public Release Notes

## 2026-03-09

这是仓库的首个公开整理版本，目标是将原本偏私有、偏竞赛实战的工作区，整理成可公开阅读与复用的代码仓库。

### 本次公开化处理包含

- 从 Git 历史中移除 `.env` 与含敏感 token 的旧脚本版本
- 匿名化 Git 作者 / 提交者元数据
- 将真实资源标识替换为模板变量或环境变量入口
- 增加 `.env.example` 作为公开配置模板
- 增加 `repo_env.py` 统一处理环境变量与辅助解析
- 为状态诊断 / 清理脚本补充 `SESSION_ID`、`RUN_TAG`、`ODPS_TABLE_NAME`、`OSS_OBJECT_PREFIX` 等公开版参数入口
- 将清理脚本默认改为更安全的 `DRY_RUN` 流程
- 补充仓库首页 `README.md`

### 与私有开发版相比的主要变化

- 不再保留真实 `.env`
- 不再保留真实 Logview token URL
- 不再在脚本中写死实例 ID、外表名、OSS 路径
- 不再提交日志、运行目录、打包产物、一次性维护脚本

### 对使用者的影响

如果你是第一次阅读这个仓库：

- 直接从 `.env.example` 开始配置即可
- 优先阅读 `README.md`、`Analysis/README.md`、`Competition/README.md`

如果你之前看过私有版或旧克隆：

- 需要重新同步重写后的 Git 历史
- 需要重新准备本地 `.env`
- 某些脚本的使用方式已改为显式传入环境变量上下文

### 公开版保留的核心价值

- 100GB 级文本去重的分析与落地思路
- 本地分析到 MaxFrame 迁移的工程链路
- 参数演进与效果记录
- 与 MaxCompute / MaxFrame 相关的配套脚本与资料索引
