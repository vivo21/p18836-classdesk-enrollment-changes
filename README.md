【#09823 B5 需求变更·Django + Postgres·中等】栖木工坊课程报名台 / delivering（冻结待独立审查） / 2026-12-28

# 栖木工坊课程报名台

一个面向数据采集与评测的 Django + PostgreSQL 中等难度「需求变更」全栈题包。学员拿到已经上线的 v1 报名台，按三份连续变更单完成名额与候补、计价与优惠、取消退款，并保持旧数据与旧流程可用。

本仓库同时包含任务说明、可运行初始 workspace、独立 verifier、两套机制不同的正确参考实现、三个只违反单条规则的规避实现，以及可复核的原始运行证据。

## 快速开始

环境要求：Python 3.10+、PostgreSQL 17.6（本机端口 5433）、requirements.txt 中的两个直接依赖。

```powershell
$env:CLASS_DESK_DB_PASSWORD = "<本机数据库密码>"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo --reset
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8188
```

独立验收（创建测试库、执行迁移、运行全部隐藏式断言、销毁测试库）：

```powershell
.\.venv\Scripts\python.exe verifier\run.py
```

数据库连接只从环境变量读取，仓库不保存真实密码。`.env.example` 给出全部变量名。

## 题目内容

- [任务原文](TASK.md)：背景、范围、运行方式、交付形态。
- [CR-01 名额与候补](changes/CR-01-seats-and-waitlist.md)：事务内计数、先进先出候补、24 小时邀约、接受/放弃/过期、防重复、课程列表查询预算。
- [CR-02 计价与优惠](changes/CR-02-pricing-and-coupons.md)：早鸟价、优惠码、精确到分的四舍五入、优惠码唯一占用、报价锁定。
- [CR-03 退款](changes/CR-03-refunds.md)：7 天/48 小时分档、报名价快照、账单幂等、名额联动。
- [API 契约](docs/API.md) 与 [页面契约](docs/UI.md)：公开字段、错误码、中文标签与操作。

## 分支与判分矩阵

verifier 共 45 个测试，分为候补与并发 15、计价与优惠 11、退款 12、回归 7。测试只通过公开页面、JSON 接口和现有基础模型字段观察行为；不引用参考解的内部函数名，也不读取新增的快照字段。

| 分支 | 作用 | 结果 |
|---|---|---|
| `main` | v1 初始 workspace，保留旧流程和合成业务数据 | 7 通过，38 未通过（17 failed + 21 errors），退出码 1 |
| `solution-ref` | 第一套正确实现：课程行锁、部分唯一约束、报名内快照、账单唯一退款约束 | 45/45 通过，退出码 0 |
| `alt-ref` | 第二套正确实现：事务级 advisory lock、独立优惠占用表、独立邀约到期字段、聚合子查询、账单不依赖唯一约束 | 45/45 通过，退出码 0 |
| `evade-1` | 只在容量判断中数已确认，漏掉待确认邀约占位 | 44/45；仅 `test_cr1_offered_seat_blocks_new_enrollment_after_queue_empties` 失败 |
| `evade-2` | 优惠折扣使用银行家舍入，而不是规格要求的四舍五入 | 44/45；仅 `test_cr2_coupon_discount_rounds_half_up_exactly` 失败 |
| `evade-3` | 退款按课程当前价格，而不是报名时锁定的价格 | 44/45；仅 `test_cr3_refund_uses_locked_price_not_current_course_price` 失败 |

补丁位置：

- `solution/implement.patch`：从 `main` 应用得到 `solution-ref`。
- `alt/fix.patch`：从 `main` 应用得到 `alt-ref`。
- `evidence/evasion/evade-1.patch`、`evade-2.patch`、`evade-3.patch`：从 `solution-ref` 应用得到对应规避分支。

运行细节、原始输出、迁移升级、空目录克隆和并发证据见 [EVIDENCE.md](EVIDENCE.md) 与 [SELF-CHECK.md](SELF-CHECK.md)。

## 仓库结构

```text
config/                     Django 项目配置
enrollments/
  models.py                 会员、课程、报名、账单；各分支按变更单扩展
  views.py                  页面与 JSON 接口
  services.py               solution-ref 的容量、计价、退款服务
  flow.py                   alt-ref 的独立流程实现
  management/commands/      seed_demo 合成数据
  migrations/               增量迁移，保留 v1 数据
  tests.py                  4 个旧流程冒烟测试
templates/                  中文服务端页面
changes/                    三份需求变更单
docs/                       API 与页面契约
verifier/                   独立验收测试与启动脚本（六分支一致）
solution/                   第一套参考解补丁
alt/                        替代解补丁
evidence/                   原始运行、迁移、克隆、版本、种子、截图及规避补丁
TASK.md                     任务全文
SOURCES.md                  来源、授权与依赖许可
EVIDENCE.md                 复现证据索引
SELF-CHECK.md               公开自查摘要
trajectory.md               构造与修复轨迹
MANIFEST.sha256             本分支跟踪文件的 SHA-256 清单（不包含清单自身）
```

## verifier 设计

- **并发有真实重叠**：PostgreSQL `BEFORE INSERT` 触发器把插入延迟 80 毫秒，线程用屏障同时发起请求。10 个学员抢 3 个名额、8 个同人重复报名、2 门课抢同一优惠码、8 个同报名并发取消分别验证只保留允许的结果。
- **期望独立计算**：退款比例、四舍五入、优惠封顶金额都由测试代码按规格重新计算，不读取被测实现生成的快照或缓存。
- **页面中文与操作**：解析渲染后的 body 文本，检查中文标签存在、没有直接暴露英文枚举；并验证课程页、学员页、表单重定向与账单类型。
- **真实浏览器截图**：参考解在演示库上制造候补、待确认与退款状态，Edge 无头模式抓取四张 1440 宽截图；截图 `manifest.json` 记录尺寸、角色、caption、SHA-256，`assertions.json` 记录实时页面标签断言。
- **查询预算**：20 门额外课程下用 `CaptureQueriesContext` 限制总览不超过 6 条 SQL、课程接口不超过 3 条。
- **反自证**：基线在 45 个测试中明确失败 38 个；三个规避实现各只失败一条对应规则，参考解与替代解全过。

## 已知范围

这是离线评测题包，不接入真实支付、登录鉴权、后台管理或后台定时任务。候补过期通过接口显式传入 `as_of` 推进，便于确定性复现。所有姓名、邮箱域、课程、金额与账单均为虚构合成数据。

## 授权

项目代码与文档为本次交付原创，使用 MIT 许可；依赖版本与许可见 [SOURCES.md](SOURCES.md)。素材允许用于 AI 模型训练、评测、改写加工，不含真实生产数据、有效凭证或个人隐私。
