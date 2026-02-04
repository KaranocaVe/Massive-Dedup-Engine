PyODPS是阿里云开发的Python SDK，方便开发者通过代码使用MaxCompute进行大数据处理和分析。本文将介绍如何在本地环境上使用PyODPS进行表操作、数据加载和运行SQL查询。

## 前提条件

-   本地已[安装PyODPS](https://help.aliyun.com/zh/maxcompute/user-guide/install-pyodps#title-goj-a5k-upn)，并[设置环境变量](https://help.aliyun.com/zh/maxcompute/user-guide/install-pyodps#c764374ff2kzw)。
    
-   已准备数据集**pyodps\_iris**。您可参考[使用示例](https://help.aliyun.com/zh/maxcompute/user-guide/use-pyodps-in-dataworks#4f01ce702b0on)下载数据集、创建**pyodps\_iris**表并写入数据，文档中的操作示例即以此表作为示例数据，演示基本操作。
    

## 主要流程

1.  打开Python编辑器，并创建一个Python文件。
    
    **说明**
    
    若本地未安装Python编辑器，可直接创建一个后缀名为`.py`的文件。
    
2.  开发PyODPS任务代码。
    
    创建完成后，参考下文内容学习简单示例的操作，了解PyODPS的主要能力。
    
    -   [初始化ODPS入口](#title-be4-32d-gz1)
        
    -   [执行SQL](#title-avg-kwm-w9i)
        
    -   [DataFrame](#227a8951501bl)
        
    -   [设置运行参数hints](#title-llm-d37-dw1)
        
    
    更多PyODPS的使用指导请参见[基本操作概述](https://help.aliyun.com/zh/maxcompute/overview-18#concept-wnh-bmf-cfb)、[DataFrame](https://help.aliyun.com/zh/maxcompute/user-guide/dataframe-13/#concept-tpg-yr4-cfb)。也可以参考示例文档：[使用PyODPS节点进行结巴中文分词](https://help.aliyun.com/zh/dataworks/user-guide/use-a-pyodps-node-to-segment-chinese-text-based-on-jieba#task-1079380)，实现端到端的简单操作。
    
3.  保存Python文件，并在本地运行。
    

## 初始化ODPS入口

**重要**

-   **确保**[**已设置环境变量ALIBABA\_CLOUD\_ACCESS\_KEY\_ID和ALIBABA\_CLOUD\_ACCESS\_KEY\_SECRET**](https://help.aliyun.com/zh/maxcompute/user-guide/install-pyodps#c764374ff2kzw)。
    
-   （不推荐）若未设置环境变量，可以使用显式指定方式替代，单击链接[获取access\_id及secret\_access\_key](https://ram.console.aliyun.com/profile/access-keys)。
    

手动定义ODPS入口，代码示例如下。

```
import os
from odps import ODPS

o = ODPS(
    # （推荐）确保已设置环境变量。
    # 确保ALIBABA_CLOUD_ACCESS_KEY_ID环境变量设置为用户 Access Key ID。
    access_id=os.getenv('ALIBABA_CLOUD_ACCESS_KEY_ID'),
    # 确保ALIBABA_CLOUD_ACCESS_KEY_SECRET环境变量设置为用户Access Key Secret。
    secret_access_key=os.getenv('ALIBABA_CLOUD_ACCESS_KEY_SECRET'),
    
    # （不推荐）若未设置环境变量，请使用如下格式替代。
    # access_id='your-aliyun-access-key-id',
    # secret_access_key= 'your-aliyun-access-key-secret',
    
    project='your-default-project',
    endpoint='your-end-point',
)
```

| **参数** | **填写说明** |
| --- | --- |
| **your-default-project** | 填写MaxCompute项目名称，登录[MaxCompute控制台](https://maxcompute.console.aliyun.com/cn-hangzhou/project-list)获取项目列表。 |
| **your-end-point** | 填写所在地域和所在网络环境下的[Endpoint](https://help.aliyun.com/zh/maxcompute/user-guide/endpoints#section-pqw-e8y-9x1)。 例如杭州地域的公网Endpoint，请填写`**https://service.cn-hangzhou.maxcompute.aliyun.com/api**`。 **重要** 请确保选择正确的网络类型，否则将无法正常连接。 |

完成上述配置后，可以在本地环境中使用PyODPS，例如对于ODPS对象的基本操作`list`、`get`、`exist`、`create`、`delete`等。更多PyODPS的使用指导请参见[基本操作概述](https://help.aliyun.com/zh/maxcompute/overview-18#concept-wnh-bmf-cfb)、[DataFrame](https://help.aliyun.com/zh/maxcompute/user-guide/dataframe-13/#concept-tpg-yr4-cfb)。

## 执行SQL

1.  **在PyODPS节点中执行SQL命令。**
    
    在PyODPS节点中可以使用传统模式或[查询加速（MCQA）](https://help.aliyun.com/zh/maxcompute/user-guide/maxcompute-query-acceleration)执行SQL命令，当前主要支持运行DDL、DML类型的SQL命令。与传统模式相比，加速查询模式（MCQA）会将作业的运行结果写入临时缓存中。当后续执行相同的查询作业时，MaxCompute会优先返回缓存中的结果，加快执行速度，相关计费规则请参见[计算费用（按量付费）](https://help.aliyun.com/zh/maxcompute/product-overview/billing-1)，可根据需要选择相应的模式执行。
    
    **说明**
    
    可以执行的SQL语句并非都可以通过入口对象的`execute_sql()`和`run_sql()`等方法执行。
    
    在调用非DDL或非DML语句时，请使用其他方法。例如，调用创建表语句时，请使用`create_table`方法；调用API命令时，请使用`run_xflow`或`execute_xflow`方法。
    
    ## 使用传统模式执行SQL命令
    
    可以使用execute\_sql()/run\_sql()来执行SQL命令，示例如下：
    
    使用`create_table`方法创建一个新的表。
    
    ```
    o.create_table('my_t', 'num bigint, id string', if_not_exists=True)
    ```
    
    使用`execute_sql`方法执行SQL查询。
    
    ```
    result = o.execute_sql('SELECT * FROM pyodps_iris LIMIT 3')
    with result.open_reader() as reader:
        for record in reader:
            print(record)
    ```
    
    ## 使用加速查询模式（MCQA）执行SQL命令
    
    [MCQA](https://help.aliyun.com/zh/maxcompute/user-guide/maxqa-mcqa/)是MaxCompute提供的查询加速功能，支持使用独立资源池对中小规模数据进行加速。PyODPS从V0.11.4.1版本开始支持以下方式通过MCQA执行SQL。
    
    execute\_sql\_interactive(fallback='all')：通过MCQA执行SQL并返回MCQA Instance。如果MCQA无法执行相应的SQL，会自动回退到传统模式。此时，函数返回的Instance为回退后的Instance。
    
    ```
    o.execute_sql_interactive('SELECT * FROM dual', fallback='all')
    ```
    
    如果不希望回退，可以指定参数`fallback=False`。也可以指定为回退策略（或回退策略的组合，使用逗号分隔的字符串）。可用的策略名如下，默认策略为`unsupported,upgrading,noresource,timeout`。为使回退一直生效，建议设置为`all`，即`generic,unsupported,upgrading,noresource,timeout`的组合。
    
    | **回退策略** | **描述** |
    | --- | --- |
    | generic | 指定时，表示发生未知错误时回退到传统模式。 |
    | noresource | 指定时，表示发生资源不足问题时回退到传统模式。 |
    | upgrading | 指定时，表示升级期间回退到传统模式。 |
    | timeout | 指定时，表示执行超时时回退到传统模式。 |
    | unsupported | 指定时，表示遇到MCQA不支持的场景时回退到传统模式。 |
    
    例如，下述代码表示通过MCQA执行SQL，如果遇到不支持MCQA的场景或资源不足问题，回退到传统模式。
    
    ```
     o.execute_sql_interactive('SELECT * FROM dual', fallback="noresource,unsupported")
    ```
    
2.  **在PyODPS节点中读取SQL运行结果。**
    
    可以使用open\_reader()读取SQL命令运行结果。具体操作请参见[读取SQL执行结果](https://help.aliyun.com/zh/maxcompute/user-guide/sql#section-uv2-1pm-cfb)。
    

更多PyODPS节点的SQL相关操作详情请参见[SQL](https://help.aliyun.com/zh/maxcompute/user-guide/sql#concept-hqh-5vf-cfb)。

## DataFrame

PyODPS提供了DataFrame API，支持使用DataFrame进行数据处理，更多DataFrame的操作示例请参见[DataFrame](https://help.aliyun.com/zh/maxcompute/user-guide/dataframe-13/#concept-tpg-yr4-cfb)。

-   执行
    
    [DataFrame](https://help.aliyun.com/zh/maxcompute/user-guide/dataframe-quick-start#concept-odx-wwf-cfb)的执行需要显式调用[立即执行的方法](https://help.aliyun.com/zh/maxcompute/user-guide/execution#concept-hv4-mx4-cfb)（如`execute`、`persist`等）。示例代码如下。
    
    ```
    # 调用立即执行的方法，处理每条Record，打印出表pyodps_iris中iris.sepalwidth小于3的所有数据。
    from odps.df import DataFrame
    iris = DataFrame(o.get_table('pyodps_iris'))
    for record in iris[iris.sepalwidth < 3].execute():  
      print(record)
    ```
    
-   打印详细信息
    
    默认情况下，本地环境的PyODPS节点运行过程不会打印Logview等详细过程。您可以手动设置`options.verbose`选项，开启打印Logview等详细过程。
    
    ```
    from odps import options
    options.verbose = True
    ```
    

## 设置运行参数hints

运行任务时如果需要设置运行时参数，可以通过设置`hints`参数来实现，参数类型是dict。

```
o.execute_sql('SELECT * FROM pyodps_iris', hints={'odps.sql.mapper.split.size': 16})
```

也可以对全局设置sql.setting，设置后后续每次运行时都会添加相关的运行时参数。

```
from odps import options
options.sql.settings = {'odps.sql.mapper.split.size': 16}
# 会根据全局配置添加hints
o.execute_sql('SELECT * FROM pyodps_iris')
```

## **完整示例**

1.  本地创建`test-pyodps-local.py`文件。
    
2.  写入示例代码。
    
    ```
    import os
    from odps import ODPS
    
    o = ODPS(
        # （推荐）确保已设置环境变量。
        # 确保ALIBABA_CLOUD_ACCESS_KEY_ID环境变量设置为用户 Access Key ID。
        access_id=os.getenv('ALIBABA_CLOUD_ACCESS_KEY_ID'),
        # 确保ALIBABA_CLOUD_ACCESS_KEY_SECRET环境变量设置为用户Access Key Secret。
        secret_access_key=os.getenv('ALIBABA_CLOUD_ACCESS_KEY_SECRET'),
        
        project='your-default-project',
        endpoint='your-end-point',
    )
    
    # 以直接指定字段名以及字段类型的方式创建非分区表my_new_table。
    table = o.create_table('my_new_table', 'num bigint, id string', if_not_exists=True)
    
    # 向非分区表my_new_table中插入数据。
    records = [[111, 'aaa'],
               [222, 'bbb'],
               [333, 'ccc'],
               [444, '中文']]
    o.write_table(table, records)
    
    # 读取非分区表my_new_table中的数据。
    for record in o.read_table(table):
        print(record[0], record[1])
    
    # 以运行SQL的方式读取表中的数据。
    result = o.execute_sql('SELECT * FROM pyodps_iris LIMIT 3;', hints={'odps.sql.allow.fullscan': 'true'})
    
    # 删除表以清除资源。
    table.drop()
    
    print('使用open_reader方式读取pyodps_iris表数据：')
    
    # 读取SQL执行结果。
    with result.open_reader() as reader:
        for record in reader:
            print(record[0], record[1])
    ```
    
3.  运行Python代码。
    
    ```
    python test-pyodps-local.py
    ```
    
    运行结果：
    
    ```
    111 aaa
    222 bbb
    333 ccc
    444 中文
    使用open_reader方式读取pyodps_iris表数据：
    4.9 3.0
    4.7 3.2
    4.6 3.1
    ```