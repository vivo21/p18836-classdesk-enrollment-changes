【#09823 B5 需求变更·Django + Postgres·中等】栖木工坊课程报名台 / delivering（第 3 轮修复，冻结待第 3 轮独立审查） / 2026-12-28

# 栖木工坊课程报名台 · 出题交付包

> **这是含答案的出题/验证交付包，不是交给解题模型的初始 workspace。**
> 干净的初始 workspace 在**独立公开仓库** `https://github.com/vivo21/p18836-classdesk-workspace` 的 `workspace` 分支（orphan 单提交），只含 v1 应用、确定性合成种子、解题者 TASK/README、三份变更单和 API/UI 契约，不含参考补丁、答案说明、verifier、证据、答案分支或任何父提交历史。给解题模型前只提供该独立仓库。

一个面向数据采集与评测的 Django + PostgreSQL 中等难度「需求变更」全栈题包。学员拿到已经上线的 v1 报名台，按三份连续变更单完成名额与候补、计价与优惠、取消退款，并保持旧数据与旧流程可用。

本交付包分支同时包含任务说明、可运行初始工程来源、独立 verifier、两套机制不同的正确参考实现、三个只违反单条规则的规避实现、两个按审查意见重建的边界变体，以及可复核的原始运行证据。

## 初始 workspace 提取
```powershell
git clone --branch workspace --single-branch https://github.com/vivo21/p18836-classdesk-workspace classdesk-workspace
git -C classdesk-workspace log --oneline --all
```

`workspace` 是独立仓库中的 orphan 单提交，不含父提交和其他分支；只包含 `TASK.md`（解题者视角）、`README`、`changes/`、`docs/API.md`、`docs/UI.md`、`config/`、`enrollments/` v1、`templates/`、`manage.py`、`requirements.txt`、`.env.example`、`.gitignore`、`.gitattributes`。详见 [PACKAGING.md](PACKAGING.md)。

## 快速开始（在本交付包分支验证）
环境要求：Python 3.10+、PostgreSQL 17.6（本机端口 5433）、requirements.txt 中的两个直接依赖。

```powershell
$env:CLASS_DESK_DB_PASSWORD = "<本机数据库密码>"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo --reset --anchor 2026-12-28T22:00:00+08:00
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8188
```

独立验收（创建测试库、执行迁移、运行全部断言、销毁测试库）：

```powershell
.\.venv\Scripts\python.exe verifier\run.py --verbosity 1
```

数据库连接只从环境变量读取，仓库不保存真实密码。`.env.example` 给出全部变量名。

## 题目内容
- [任务原文（解题者视角）](TASK.md)：v1 背景、三轮变更、环境、约束与范围。
- [CR-01 名额与候补](changes/CR-01-seats-and-waitlist.md)：事务内计数、先进先出候补、24 小时邀约、接受/放弃/过期、防重复、课程列表查询预算。
- [CR-02 计价与优惠](changes/CR-02-pricing-and-coupons.md)：早鸟价（正且低于正价）、优惠码、精确到分的四舍五入、优惠码唯一占用、报价锁定。
- [CR-03 退款](changes/CR-03-refunds.md)：7 天/48 小时分档、报名价快照、账单幂等、名额联动。
- [API 契约](docs/API.md) 与 [页面契约](docs/UI.md)：公开字段、错误码、中文标签与操作。

## 参考解、替代解与规避样本
`candidate`（以及最终发布后的 `main`）是本交付包仓库；它含全部答案材料。干净初始 workspace 位于独立仓库 `vivo21/p18836-classdesk-workspace`，与本仓库的答案分支完全分离。

| 分支 | 作用 | 64 例结果 |
|---|---|---|
| 独立仓库 `p18836-classdesk-workspace` 的 `workspace` | 解题者初始 workspace（orphan，单提交） | 仅 v1，自带 4 个 v1 冒烟测试；不含 verifier、答案或父历史 |
| `candidate` / 本地 `main` | 出题交付包、共享文档、verifier 与证据 | 见下方 `main` 基线结果 |
| `solution-ref` | 第一套正确实现：课程行锁、部分唯一约束、报名内报价快照、账单条件唯一退款 | 64/64 通过 |
| `alt-ref` | 第二套正确实现：事务级 advisory lock、独立优惠占用表、不同快照字段、RawSQL 聚合、Decimal ROUND_HALF_UP | 64/64 通过 |
| `evade-1` | 只在容量判断中数已确认，漏掉待确认邀约占用 | 63/64；仅 `test_cr1_offered_seat_blocks_new_enrollment_after_queue_empties` 失败 |
| `evade-2` | 优惠折扣使用银行家舍入，而不是规格要求的四舍五入 | 63/64；仅 `test_cr2_coupon_discount_rounds_half_up_exactly` 失败 |
| `evade-3` | 退款按课程当前价格，而不是报名时锁定的价格 | 63/64；仅 `test_cr3_refund_uses_locked_price_not_current_course_price` 失败 |
| `mutant-a`（本地证据变体） | 删除邀约到期 accept 检查 | 仅 `test_cr1_offer_accept_exactly_at_expiry_is_offer_expired` 失败 |
| `mutant-b`（本地证据变体） | 早鸟截止、优惠截止、7 天、48 小时四处 off-by-one | 3 个测试（含 4 个精确边界子例）失败 |

`main` 基线在 64 例中的原始输出为 `FAILED (failures=23, errors=38)`（9 个顶层测试方法通过；子测试失败会重复计入 failures/errors）。完整原始输出见 `evidence/runs/1_baseline_main.txt`。

补丁位置：
- `solution/implement.patch`：从 `main` 应用参考解的应用代码（`config/`、`enrollments/`、`templates/`）。
- `alt/fix.patch`：从 `main` 应用替代解的应用代码。
- `evidence/evasion/evade-1.patch`、`evade-2.patch`、`evade-3.patch`：从 `solution-ref` 应用对应规避单点差异。
- `evidence/mutants/mutant-a.patch`、`mutant-b.patch`：从 `solution-ref` 应用审查变体差异。

**补丁边界**：补丁只覆盖应用代码与迁移；`MANIFEST.sha256` 是分支专属清单。应用补丁后应用目录与对应分支一致，但清单文件不会自动变成目标分支的清单；需要时在目标树运行 `python scripts/update_manifest.py` 重算，不能把应用后的全树当作与参考分支逐字节相同。详见 [PACKAGING.md](PACKAGING.md) 与 `evidence/clone/patch_tree_diff.txt`。

## 仓库结构
```text
config/                     Django 项目配置（保留 v1 来源）
enrollments/
  models.py                 会员、课程、报名、账单；各分支按变更单扩展
  views.py                  页面与 JSON 接口
  services.py               solution-ref 的容量、计价、退款服务
  flow.py                   alt-ref 的独立流程实现
  management/commands/      seed_demo 合成数据（--reset + --anchor 确定性）
  migrations/               增量迁移，保留 v1 数据
  tests.py                  4 个旧流程冒烟测试
templates/                  中文服务端页面
changes/                    三份需求变更单
docs/                       API 与页面契约
verifier/                   独立验收测试与启动脚本（六分支一致）
solution/                   第一套参考解补丁
alt/                        替代解补丁
evidence/                   原始运行、迁移、克隆、版本、种子、截图、变体及规避补丁
TASK.md                     解题者视角任务全文
README.md                   本交付包说明（含答案导航）
PACKAGING.md                出题/提取/验证/答案边界说明
SOURCES.md                  来源、授权与依赖许可
EVIDENCE.md                 复现证据索引
SELF-CHECK.md               公开自查摘要
trajectory.md               构造与修复轨迹
scripts/update_manifest.py  按当前分支重算 MANIFEST
scripts/capture_evidence.py 重出 7 张截图、DOM 断言与 manifest
requirements-evidence.txt   截图证据工具（playwright==1.66.1）
MANIFEST.sha256             本分支跟踪文件的 SHA-256 清单（不包含清单自身）
```

## 截图证据复跑

在 `solution-ref` 分支的工作树中执行（需要本机已安装 Microsoft Edge；默认按 Windows Edge 路径，可用 `CLASS_DESK_EDGE_PATH` 覆盖）：

```powershell
$env:CLASS_DESK_DB_PASSWORD = "<本机 PostgreSQL 密码>"
.\.venv\Scripts\python.exe -m pip install -r requirements-evidence.txt
.\.venv\Scripts\python.exe scripts\capture_evidence.py
```

脚本默认使用并重置独立合成演示库 `classdesk_evidence`，可通过 `CLASS_DESK_DB_NAME` 指定；其它 `CLASS_DESK_DB_*` 变量沿用 `.env.example`。它自动迁移、执行确定性 `seed_demo --reset --anchor 2026-12-28T22:00:00+08:00`、启动本地 Django 服务、用 Playwright + Edge 抓取 7 张图、运行标签/几何/数据库断言并覆盖 `evidence/screenshots/` 下的 PNG、`manifest.json` 与 `assertions.json`。任一断言失败会以非零退出码结束；脚本不读取或写入任何平台凭证。

## verifier 设计
verifier 共 64 个测试：CR-01 候补/容量/错误码/并发 26、CR-02 计价/优惠/边界/并发 16、CR-03 分档退款/边界/并发 14、回归 8。测试只通过公开页面、JSON 接口和 v1 基础模型字段观察行为；新增快照字段由公开 API 读取。

- **并发有真实重叠**：PostgreSQL `BEFORE INSERT` 触发器把插入延迟 80 毫秒，线程用屏障同时发起请求。10 个学员抢 3 个名额、8 个同人重复报名、2 门课抢同一优惠码、8 个同报名并发取消分别验证只保留允许的结果。
- **精确时间边界**：用固定时钟验证早鸟截止等于、优惠码生效含/失效不含、邀约恰好到期与到期前 1 秒、退款恰好 7 天/48 小时与少 1 秒、sweep 恰好到期。
- **错误码与状态**：覆盖 `offer_expired`、`not_cancellable`、`enrollment_not_found`、`course_started`、`course_full`、`already_enrolled`、`coupon_already_used`、`invalid_coupon`、`invalid_request`。
- **期望独立计算**：退款比例、四舍五入、优惠封顶金额都由测试代码按规格重新计算，不读取被测实现生成的快照或缓存。
- **页面中文与操作**：解析渲染后的 body 文本，检查中文标签存在、没有直接暴露英文枚举；并验证课程页、学员页、表单报名/取消、接受/放弃重定向与账单类型。
- **查询预算**：20 门额外课程下用 `CaptureQueriesContext` 限制总览不超过 6 条 SQL、课程接口不超过 3 条。
- **真实浏览器截图与 DOM 断言**：Edge + Playwright 抓取静态状态与操作后成功/失败反馈，逐张保存 DOM 文本、滚动位置、元素几何和断言结果。
- **反自证**：基线明确失败；三个规避各只失败一条对应规则；两个审查变体分别失败；参考解与替代解全过。

## 证据与范围
- 验证记录、迁移哈希、克隆、补丁树边界、查询预算、种子确定性与截图见 [EVIDENCE.md](EVIDENCE.md)。
- 所有姓名、邮箱域、课程、金额与账单均为虚构合成数据；不含真实生产数据、有效凭证或个人隐私。
- 这是离线评测题包，不接入真实支付、登录鉴权、后台管理或后台定时任务。候补过期通过接口显式传入 `as_of` 推进，便于确定性复现。

## 授权
项目代码与文档为本次交付原创，使用 MIT 许可；依赖版本与许可见 [SOURCES.md](SOURCES.md)。素材允许用于 AI 模型训练、评测、改写加工，不含真实生产数据、有效凭证或个人隐私。
