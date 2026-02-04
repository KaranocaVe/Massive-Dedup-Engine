本产品（`MaxCompute/2022-01-04`）的OpenAPI采用[ROA](https://help.aliyun.com/zh/sdk/product-overview/roa-mechanism)签名风格，签名细节参见[签名机制说明](https://help.aliyun.com/zh/sdk/product-overview/roa-mechanism)。我们已经为开发者封装了常见编程语言的SDK，开发者可通过[下载SDK](https://api.aliyun.com/api-tools/sdk/MaxCompute?version=2022-01-04)直接调用本产品OpenAPI而无需关心技术细节。如果现有SDK不能满足使用需求，可通过签名机制进行自签名对接。由于自签名细节非常复杂，需花费 5个工作日左右。因此建议加入我们的服务钉钉群（147535001692），在专家指导下进行签名对接。

在使用API前，您需要准备好身份账号及访问密钥（AccessKey），才能有效通过客户端工具（SDK、CLI等）访问API。细节请参见[获取AccessKey](https://help.aliyun.com/zh/ram/user-guide/create-an-accesskey-pair)。

## Quota管理

| API | 标题  | API概述 |
| --- | --- | --- |
| [ListQuotas](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listquotas) | 获取Quota列表 | 获取Quota列表。 |
| [QueryQuota](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-queryquota) | 获取指定一级Quota组信息 | 获取指定一级Quota组信息。 |
| [GetQuota](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getquota) | 获取指定一级Quota组信息 | 获取指定一级Quota组信息。 注意warning: 该接口会在2024年7月31日下线，我们会提供QueryQuota的接口替代，入参，出参，功能完全一样。 |
| 计算Quota配置 | 计算Quota配置 |     |
| [CreateComputeQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createcomputequotaplan) | 创建计算Quota计划 | 创建计算Quota计划。 |
| [UpdateComputeSubQuota](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updatecomputesubquota) | 更新计算Quota基础配置 | 更新MaxCompute的基础配置，包括增加和删除二级Quota，定义二级Quota的基础属性和当前生效的Quota计划的CU配置。 |
| [GetComputeQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getcomputequotaplan) | 获取计算Quota计划详细信息 | 获取单个计算Quota计划的详细信息。 |
| [ListComputeQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listcomputequotaplan) | 列举计算Quota计划 | 列举计算Quota计划。 |
| [UpdateComputeQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updatecomputequotaplan) | 更新Quota计划 | 更新Quota计划。 |
| [DeleteComputeQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-deletecomputequotaplan) | 删除计算Quota计划 | 删除MaxCompute计算Quota计划。 |
| [ApplyComputeQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-applycomputequotaplan) | 立即生效Quota计划 | 立即生效Quota计划。 |
| [GetComputeQuotaSchedule](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getcomputequotaschedule) | 获取计算Quota分时计划 | 获取计算Quota分时计划。 |
| [UpdateComputeQuotaSchedule](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updatecomputequotaschedule) | 更新计算Quota分时计划 | 更新计算Quota分时计划。 |
| [GetComputeEffectivePlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getcomputeeffectiveplan) | 获取当前生效的计算Quota计划 | 获取当前生效的计算Quota计划。 |
| Tunnel Quota分时配置 | Tunnel Quota分时配置 |     |
| 计算Quota配置（旧版，不推荐使用） | 计算Quota配置（旧版，不推荐使用） |     |
| [CreateQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createquotaplan) | 创建Quota计划 | 新增Quota计划。 |
| [GetQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getquotaplan) | 获取Quota计划信息 | 获取Quota计划信息。 |
| [UpdateQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updatequotaplan) | 更新Quota计划 | 更新Quota计划。 |
| [ListQuotasPlans](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listquotasplans) | 获取Quota计划列表 | 获取Quota计划列表。 |
| [DeleteQuotaPlan](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-deletequotaplan) | 删除Quota计划 | 删除Quota计划。 |
| [UpdateQuotaSchedule](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updatequotaschedule) | 更新Quota时间计划 | 更新Quota时间计划信息。 |
| [GetQuotaSchedule](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getquotaschedule) | 获取Quota时间计划信息 | 获取Quota时间计划信息。 |

## 项目管理

| API | 标题  | API概述 |
| --- | --- | --- |
| 基础管理（Project） | 基础管理（Project） |     |
| [CreateProject](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createproject) | 创建项目 | 创建MaxCompute项目。 |
| [ListProjects](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listprojects) | 获取项目列表 | 获取MaxCompute项目列表。 |
| [GetProject](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getproject) | 获取项目信息 | 查询MaxCompute项目的基本信息。 |
| [UpdateProjectBasicMeta](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updateprojectbasicmeta) | 修改项目基本信息 | 修改项目基本信息 |
| [UpdateProjectDefaultQuota](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updateprojectdefaultquota) | 修改项目默认计算Quota | 修改项目默认计算Quota |
| [UpdateProjectIpWhiteList](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updateprojectipwhitelist) | 修改项目IP白名单 | 修改MaxCompute项目IP白名单。 |
| [UpdateProjectModelTier](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updateprojectmodeltier) | 升级项目到支持Schema层级 | 将project的二层模型升级为三层模型 |
| [GetTrustedProjects](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-gettrustedprojects) | 获取受信任项目列表 | 获取当前项目的TrustedProject（受信任项目）列表。 |
| [DeleteProject](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-deleteproject) | 删除项目 | 删除MaxCompute项目。此操作不可逆，请谨慎调用此API |
| 角色权限（Role、User） | 角色权限（Role、User） |     |
| [ListProjectUsers](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listprojectusers) | 获取项目用户列表 | 获取项目用户列表。 |
| [CreateRole](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createrole) | 创建项目级角色 | 创建MaxCompute项目级角色。 |
| [ListRoles](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listroles) | 获取项目级角色列表 | 获取MaxCompute项目级角色列表。 |
| [GetRoleAcl](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getroleacl) | 获取项目级角色ACL授权信息 | 获取项目级角色ACL授权信息。 |
| [GetRoleAclOnObject](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getroleaclonobject) | 获取角色对某对象的ACL授权 | 获取项目级角色对某对象的ACL授权信息。 |
| [GetRolePolicy](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getrolepolicy) | 获取角色Policy授权内容 | 获取项目级角色Policy授权内容。 |
| [ListUsersByRole](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listusersbyrole) | 获取绑定某项目级角色的用户列表 | 获取绑定某项目级角色的用户列表。 |
| [UpdateUsersToRole](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updateuserstorole) | 项目角色添加或删除用户 | 项目角色添加或删除用户 |
| Package | Package |     |
| [ListPackages](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listpackages) | 获取Package列表 | 获取MaxCompute项目下的Package列表。 |
| [UpdatePackage](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updatepackage) | 更新Package | 更新Package内的对象及允许安装的项目列表。 |
| [CreatePackage](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createpackage) | 创建package | 通过调用该接口创建package。 |
| [GetPackage](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getpackage) | 获取Package信息 | 获取package信息。 |
| 表（Table） | 表（Table） |     |
| [ListTables](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listtables) | 获取表列表 | 获取MaxCompute项目内的表列表。 |
| [GetTableInfo](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-gettableinfo) | 获取表信息 | 查看MaxCompute内部表、视图、外部表、聚簇表或Transactional表的信息。 |
| 函数（Function） | 函数（Function） |     |
| [ListFunctions](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listfunctions) | 获取函数列表 | 获取MaxCompute函数列表。 |
| 资源（Resource） | 资源（Resource） |     |
| [ListResources](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listresources) | 获取资源列表 | 获取MaxCompute项目内的资源列表。 |

## 租户管理

| API | 标题  | API概述 |
| --- | --- | --- |
| [ListUsers](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listusers) | 获取用户列表 | 获取租户下的所有用户列表。 |

## 资源观测

| API | 标题  | API概述 |
| --- | --- | --- |
| [QueryQuotaMetric](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-queryquotametric) | 计算资源消耗信息 | 查看quota资源消耗的时序信息 |
| [QueryTunnelMetricDetail](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-querytunnelmetricdetail) | Tunnel资源观测详情数据 | 用于查询指定时间范围内的Tunnel数据传输服务相关详情数据。 |
| [QueryTunnelMetric](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-querytunnelmetric) | Tunnel资源观测时序数据 | 用于查询指定时间范围内的Tunnel数据传输服务相关指标数据。 |
| [GetQuotaUsage](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getquotausage) | 获取Quota资源消耗信息 | 获取Quota资源消耗信息 |
| [ListJobMetric](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listjobmetric) | 获取作业性能指标 | 获取运行结束的作业的性能指标。 |
| [QueryStorageMetric](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-querystoragemetric) | 存储资源观测时序数据 | 查看存储数据的时序指标。 |
| [ListStorageTablesInfo](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-liststoragetablesinfo) | 获取表存储明细 | 获取某个MaxCompute项目内的表存储明细。 |
| [ListStoragePartitionsInfo](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-liststoragepartitionsinfo) | 获取分区存储明细 | 获取某个MaxCompute项目内分区表的各分区存储明细。 |
| [GetStorageSizeSummary](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getstoragesizesummary) | 获取存储用量信息 | 获取存储用量信息。 |
| [GetStorageAmountSummary](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getstorageamountsummary) | 获取存储总量信息 | 获取存储总量信息。 |
| [GetStorageSummaryCompared](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getstoragesummarycompared) | 存储趋势同比变化 | 获取存储趋势同比变化。 |
| [ListStorageProjectsInfo](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-liststorageprojectsinfo) | 获取项目存储明细 | 获取项目存储明细。 |
| [SumStorageMetricsByDate](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-sumstoragemetricsbydate) | 存储用量汇总 | 指定日期查看各个类别的存储信息或各个project的存储信息。 |

## 作业运维

| API | 标题  | API概述 |
| --- | --- | --- |
| [ListJobInfos](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listjobinfos) | 查看作业列表 | 查看作业列表 |
| [ListJobSnapshotInfos](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listjobsnapshotinfos) | 获取作业快照列表 | 获取某个时间点的作业快照数据。 |
| [GetJobInfo](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getjobinfo) | 查看作业的基础信息 | 查看单个作业的基础信息。 |
| [GetRunningJobs](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getrunningjobs) | 获取运行态的作业列表 | 指定时间范围内，所有仍处于“运行中”的作业的运行态数据展示。 |
| [KillJobs](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-killjobs) | 终止作业 | 终止正在运行的作业。 |
| [GetJobResourceUsage](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getjobresourceusage) | 获得作业执行者级别的资源使用列表 | 指定时间范围内，针对已结束的全部作业进行统计，以“天”为级别展示作业执行者级别的资源使用总量。 |

## 数据迁移

| API | 标题  | API概述 |
| --- | --- | --- |
| [CreateMmsDataSource](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createmmsdatasource) | 创建数据源 | 创建数据源，通过MMA将数据源的数据迁移到MaxCompute。 |
| [GetMmsDataSource](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmsdatasource) | 获取单个数据源详情 | 获取单个MMA数据源详情 |
| [ListMmsDataSources](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listmmsdatasources) | 列出数据源 | 列出MMA数据源 |
| [UpdateMmsDataSource](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-updatemmsdatasource) | 更新数据源配置、启/停数据源实例 | 重新拉取MMA数据源的元数据 |
| [DeleteMmsDataSource](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-deletemmsdatasource) | 删除数据源 | 删除MMA数据源，包括数据源的迁移计划、元数据 |
| [CreateMmsFetchMetadataJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createmmsfetchmetadatajob) | 创建“同步数据源元数据”任务 | “拉取数据源元数据”任务会将数据源的元数据拉取出来 |
| [GetMmsFetchMetadataJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmsfetchmetadatajob) | 获取“同步元数据”任务详情 | 获取单个MMA“获取元数据”任务详情 |
| [ListMmsDbs](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listmmsdbs) | 获取数据源内的"数据库"列表 | 列出MMA数据源内的库 |
| [GetMmsDb](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmsdb) | 获取数据源内的某个库 | 获取MMA数据源内的某个库 |
| [ListMmsTables](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listmmstables) | 列出数据源内的表 | 列出MMA数据源内的表 |
| [GetMmsTable](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmstable) | 获取MMA数据源内的某张表 | 获取MMA数据源内的某张表 |
| [ListMmsPartitions](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listmmspartitions) | 列出数据源内的分区 | 列出MMA数据源内的分区 |
| [GetMmsPartition](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmspartition) | 获取数据源内的某个分区 | 获取MMA数据源内的某个分区 |
| [CreateMmsJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-createmmsjob) | 创建数据迁移任务 | 创建数据迁移任务 |
| [ListMmsJobs](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listmmsjobs) | 获取迁移作业列表 | 获取迁移作业列表 |
| [GetMmsJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmsjob) | 获取单个迁移作业详情 | 获取单个MMA迁移计划详情 |
| [GetMmsAsyncTask](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmsasynctask) | 获取数据迁移相关的单个异步任务详情 | 获取MMA单个异步任务 |
| [DeleteMmsJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-deletemmsjob) | 删除数据迁移作业 | 删除MMA的数据迁移计划 |
| [StartMmsJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-startmmsjob) | 启动数据迁移作业 | 开启数据迁移作业 |
| [StopMmsJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-stopmmsjob) | 停止数据迁移作业 | 停止数据迁移作业 |
| [RetryMmsJob](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-retrymmsjob) | 重试数据迁移作业 | 重试数据迁移作业 |
| [ListMmsTasks](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listmmstasks) | 获取数据迁移任务列表 | 获取迁移任务列表 |
| [GetMmsTask](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-getmmstask) | 获取单个迁移任务详情 | 获取单个迁移任务详情。 |
| [ListMmsTaskLogs](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listmmstasklogs) | 列出单个迁移任务的执行日志 | 列出单个迁移任务的执行日志。 |

## 成本分析

| API | 标题  | API概述 |
| --- | --- | --- |
| [ListComputeMetricsByInstance](https://help.aliyun.com/zh/maxcompute/user-guide/api-maxcompute-2022-01-04-listcomputemetricsbyinstance) | 列出后付费作业计算用量 | 列出后付费作业计算用量。 |