# 来源、授权与依赖许可

## 业务与数据

- 栖木工坊是虚构机构；8 位学员姓名、邮箱域 `example.test`、6 门课程、18 条初始报名与收费记录均为本题包原创合成数据。
- 课程代码 `QM-101` 至 `QM-106`、所有金额、时间锚点与演示账单由 `enrollments/management/commands/seed_demo.py` 确定性生成。
- 不含真实客户名称、生产数据、手机号、身份证号、支付账号、有效凭证或其他个人隐私。
- 所有业务规则、接口契约、页面文案、Django 代码、迁移、verifier、两套参考实现与三个规避实现均由本次交付原创编写，未复制第三方项目源码。

## 授权范围

- 项目原创代码与文档采用仓库根目录 `LICENSE` 的 MIT 许可。
- 交付方允许将本题包用于 AI 模型训练、评测、改写加工及衍生任务包制作；依赖组件继续遵循各自上游许可。
- 未打包、未分发任何真实生产数据或无权对外交付的第三方内容。

## 实测依赖

以下版本由任务虚拟环境中的 `importlib.metadata` 读取，许可证为已安装包元数据声明的值：

| 组件 | 版本 | 许可 | 用途 |
|---|---|---|---|
| Python | 3.10.11 | PSF-2.0 | 运行环境 |
| Django | 5.1.15 | BSD-3-Clause | Web 框架、ORM、迁移、模板 |
| psycopg | 3.3.11 | LGPL-3.0-only | PostgreSQL 驱动 |
| psycopg-binary | 3.3.11 | LGPL-3.0-only | 驱动二进制轮子 |
| PostgreSQL | 17.6 | PostgreSQL License | 数据库 |
| asgiref | 3.12.1 | BSD-3-Clause | Django 依赖 |
| sqlparse | 0.6.1 | BSD-3-Clause | Django 依赖 |
| typing_extensions | 4.16.0 | PSF-2.0 | 类型扩展 |
| tzdata | 2026.6 | Apache-2.0 | 时区数据 |
| playwright | 1.66.1 | Apache-2.0 | 仅截图/DOM 证据脚本（requirements-evidence.txt，非运行依赖） |

仓库只固定直接依赖 `Django==5.1.15` 与 `psycopg[binary]==3.3.11`；上游组件未修改、未复制进源码树，其许可与版权归各自项目所有。

## 验收资产来源

- `verifier/` 为独立编写的 45 个断言，公开接口与页面契约是唯一依据；并发夹具只使用 PostgreSQL 标准触发器与事务，不导入被测实现的内部函数。
- 两套正确实现由同一任务规格独立设计，内部锁、表结构、快照字段、聚合与退款记账机制不同。
- 三个规避实现是在 `solution-ref` 上各注入一处可解释的缺陷，用于验证 verifier 能定位单一规则失守。
