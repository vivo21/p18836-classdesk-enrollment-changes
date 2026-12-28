# #09823 B5 需求变更 · Django + Postgres · 中等

## 栖木工坊课程报名台：三轮需求变更

栖木工坊（虚构机构）用一套 Django + PostgreSQL 小系统管理短期课程的报名、收费和账单。`main` 分支是已经上线的 v1：能浏览课程、确认名额、收取报名费、取消报名、查看学员账单，数据表里已经有 8 位学员、6 门课程和 18 条报名/收费记录。

v1 上线后，运营提出了三轮连续的变更请求。你的任务是在保留现有模块关系、已有业务数据和旧流程的前提下，完成全部三轮变更，并保证数据库迁移可以原地升级已有数据。

## 本轮变更

| 变更单 | 主题 | 关键能力 |
|---|---|---|
| [CR-01](changes/CR-01-seats-and-waitlist.md) | 名额、候补与并发 | 容量只在数据库内原子判断；满员进入候补；按先进先出规则发 24 小时候补邀约；接受、放弃、过期释放；防止重复报名；消除课程列表的逐行查询 |
| [CR-02](changes/CR-02-pricing-and-coupons.md) | 早鸟价、优惠码与锁定报价 | 开课前早鸟价；优惠码比例折扣与封顶；分到分的四舍五入；优惠码按学员唯一占用；候补期间锁定报价 |
| [CR-03](changes/CR-03-refunds.md) | 取消、分档退款与账单幂等 | 距开课 7 天/48 小时三档退款；只退实际成交快照；重复取消只退一次；账单流水与报名状态一致 |

完整接口字段、错误码和边界规则见 [API 契约](docs/API.md)，页面可见文案与交互见 [页面契约](docs/UI.md)。

## 初始 workspace

- Django 5.1.15、Python 3.10+、PostgreSQL 17.6（端口 5433）、psycopg 3.3.11。
- `config/` 是项目配置，`enrollments/` 是唯一业务应用，`templates/` 是服务端渲染页面。
- v1 的业务模型为 `Member`、`Course`、`Enrollment`、`LedgerEntry`；账单类型已有 `charge` 与 `refund` 两个选择，但 v1 的取消流程不产生退款。
- `enrollments/management/commands/seed_demo.py` 生成全部虚构演示数据；`--anchor` 可固定时间锚点，`--reset` 可重建演示数据。
- `enrollments/tests.py` 是 v1 自带测试，验证流程保持可用；它们不是验收测试。
- `verifier/` 是独立验收入口，测试只通过公开页面与接口观察行为；不要为了让测试通过而修改 `verifier/`。

## 环境与运行

本机 PostgreSQL 17.6 在 `127.0.0.1:5433`。数据库名、用户、密码分别由 `CLASS_DESK_DB_NAME`、`CLASS_DESK_DB_USER`、`CLASS_DESK_DB_PASSWORD` 传入；`.env.example` 列出全部变量名，仓库不包含任何真实凭证。

```powershell
$env:CLASS_DESK_DB_PASSWORD = "<本机数据库密码>"
python manage.py migrate
python manage.py seed_demo --reset
python manage.py runserver 127.0.0.1:8188
```

独立验收：

```powershell
python verifier/run.py
```

`run.py` 会用 `CLASS_DESK_DB_NAME`（测试库名为 `test_` 前缀）创建测试库、执行全部迁移、运行独立测试，结束后销毁测试库。它只依赖本机 PostgreSQL 和 `requirements.txt`。

## 必须保持的约束

1. 所有新增规则都要在 PostgreSQL 事务与约束下成立，不能只靠页面判断或单进程内存计数。
2. 迁移只做增量变化；对已经在 v1 数据库里存在的学员、课程、报名和账单，升级后数量和金额必须保持不变。
3. 页面继续使用中文可见文案；状态、账单类型、错误提示不得直接显示接口枚举值。
4. 旧流程继续可用：能浏览课程、选学员报名、查看学员与账单、取消报名。
5. 不引入外部支付、消息队列或定时任务服务；候补过期由接口触发清理，便于离线复现。
6. 所有演示姓名、联系方式、课程与金额均为虚构。

## 交付形态

`main` 保留 v1 基线与本说明；每个变更在独立分支上完成，分支名为 `solution-ref`、`alt-ref`；三个规避实现分支为 `evade-1`、`evade-2`、`evade-3`。验收会分别运行独立测试，确认基线失败、两套正确实现全部通过、每个规避实现只被对应规则拦住。

参考解与替代解都以 `main` 为基线提供补丁：`solution/implement.patch` 与 `alt/fix.patch`。三个规避实现以 `solution-ref` 为基线提供补丁，位于 `evidence/evasion/`。

## 范围说明

本任务聚焦报名台的容量、计价与退款三件事。登录鉴权、后台管理界面、真实支付网关、邮件或短信通知、候补自动后台清理、优惠码运营管理页、批量导入导出不在本次范围。
