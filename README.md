# Massive Dedup Engine

面向 **大规模语料去重** 场景的比赛方案与工程化实验仓库。

当前公开版仓库对应一次已经脱敏的发布版本，保留了本地分析、MaxFrame 落地、参数演化记录与配套文档，适合作为：

- 大规模文本去重方案的参考实现
- MaxCompute / MaxFrame 文本处理实践样例
- 比赛型算法从本地验证迁移到云上执行的工程模板

## 当前状态

- 公开版本：`v12_brute_force_safe`
- 历史最好成绩：`0.7465`
- 公开仓库已移除：真实密钥、真实项目名、真实桶名、历史 token / Logview 链接、运行产物与一次性私有脚本

更详细的版本说明见 `RELEASE.md` 和 `FINAL_DELIVERY_CONFIG.md`。

## 仓库结构

- `Analysis/`：本地分析、原型验证、打分与方法建模
- `Competition/`：可迁移到 MaxFrame 的比赛方案与提交入口
- `Docs/`：MaxCompute / MaxFrame / PyODPS 官方文档摘录与本地参考资料
- `repo_env.py`：公开版统一环境变量加载与辅助解析
- 根目录若干 `check_*.py` / `clean_*.py`：云上运行诊断、状态查询与安全清理脚本

建议阅读顺序：

1. `语料去重赛题.md`
2. `Analysis/README.md`
3. `Competition/README.md`
4. `FINAL_DELIVERY_CONFIG.md`
5. `Docs/`

## 方法概览

公开版方案大致分为两层：

1. **候选召回**：对长文本和短文本分别做分桶 / LSH / 近邻候选生成
2. **精确校验**：对召回候选做编辑距离 / Jaccard 等更严格的核验，尽量避免误合并

核心思路包括：

- 短文本使用更保守的拓扑与阈值控制，优先保护 F 类安全性
- 模板 / boilerplate 识别与裁剪，减轻页面骨架噪声
- 长文本使用 MinHash / LSH 做高召回候选生成，再做精确确认
- 本地先验证，再迁移到 MaxFrame 执行，保证端到端一致性

## 快速开始

### 1. 准备环境变量

复制模板并填写你自己的云资源参数：

```bash
cp .env.example .env
```

至少需要填写：

- `MC_ACCESS_ID`
- `MC_ACCESS_KEY`
- `MC_PROJECT`
- `MC_ENDPOINT`
- `OSS_BUCKET`（如果你要走 OSS 外表提交流程）

公开仓库不会包含任何真实配置；`.env` 已被 `.gitignore` 忽略。

### 2. 安装提交侧依赖

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e Competition
pip install rapidfuzz xxhash
```

说明：

- `Competition/pyproject.toml` 中保留了 MaxFrame / ODPS 基础依赖
- 某些本地分析脚本可能还需要额外数据科学库，请按 `Analysis/` 子目录说明补充安装

### 3. 运行本地分析

参考：`Analysis/README.md`

例如：

```bash
./Analysis/.venv/bin/python Analysis/prototype_dedup.py --num-files 2 --docs-per-file 2000
```

### 4. 运行云上提交

提交入口在：`Competition/dedup_starter.ipynb`

自动化提交 / 监控脚本包括：

- `Competition/submit_100g_daemon.py`
- `check_status.py`
- `check_progress.py`
- `check_logview.py`

## 公开版约定

为了便于开源公开，当前仓库遵循以下约定：

- 不提交 `.env`、日志、运行目录、外表提交结果、交付压缩包
- 不保留历史中的真实凭证、资源标识、一次性访问 token
- 诊断脚本统一通过环境变量读取 `SESSION_ID`、`RUN_TAG`、`ODPS_TABLE_NAME`、`OSS_OBJECT_PREFIX` 等上下文
- 破坏性清理脚本默认采用 `DRY_RUN=1` 的保守模式

## 常用环境变量

除了基础鉴权参数，公开版脚本还支持以下辅助变量：

- `SESSION_ID`：诊断某个 MaxCompute / MaxFrame 实例时使用
- `RUN_TAG`：按运行标签推导外表名、OSS 前缀
- `ODPS_TABLE_NAME`：显式指定外表名，优先级高于 `RUN_TAG`
- `OSS_OBJECT_PREFIX`：显式指定 OSS 前缀，优先级高于 `RUN_TAG`
- `CURRENT_EXT_TABLE`：清理旧外表时保留的当前表
- `CACHE_TAG`：清理旧缓存表时保留的缓存标签
- `DRY_RUN`：清理脚本是否只打印不执行，默认建议为 `1`

模板见 `.env.example`。

## 文档入口

- 比赛与交付参数：`FINAL_DELIVERY_CONFIG.md`
- 公开发布说明：`RELEASE.md`
- 本地分析说明：`Analysis/README.md`
- 提交侧说明：`Competition/README.md`
- 官方参考文档：`Docs/`

## 已知限制

- 原始比赛数据、私有账号配置、线上缓存表均不在公开仓库中
- 某些根目录辅助脚本偏运维诊断用途，默认假定你已具备阿里云与 MaxCompute 运行环境
- 公开版优先保留“可理解、可复现、可迁移”的主线，不保证包含所有历史试验分支

## 致谢

这个仓库最初用于比赛场景中的快速迭代与工程验证；公开版本重点保留了可复用的方法、结构与经验沉淀。
