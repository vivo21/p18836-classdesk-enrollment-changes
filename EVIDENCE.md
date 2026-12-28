# 复现证据索引

本文件记录第 2 轮修复后的实际命令、环境与结果。完整原始日志在 `evidence/runs/`、`evidence/mutants/`、`evidence/clone/`、`evidence/migration/`、`evidence/screenshots/`；版本与种子摘要在 `evidence/` 根目录。

## 1. 环境

```text
Python 3.10.11
Django 5.1.15
psycopg 3.3.11 / psycopg-binary 3.3.11
PostgreSQL 17.6 @ 127.0.0.1:5433
Microsoft Edge 159.0.4402.78；Playwright 1.66.1（仅证据脚本使用，不是运行依赖）
```

`evidence/versions.txt` 是实测版本输出。数据库口令只从 `CLASS_DESK_DB_PASSWORD` 读取，未写入日志或仓库。

## 2. 初始 workspace 与交付包的隔离

- 交付包仓库：`vivo21/p18836-classdesk-enrollment-changes`，包含答案、verifier、参考/替代/规避分支与全部证据。
- 干净初始 workspace：**独立公开仓库** `vivo21/p18836-classdesk-workspace`，只有 `workspace` 分支，分支只有一个无父提交的 orphan 提交，内容仅 v1 代码、确定性种子、解题者 TASK/README、三份变更单、API/UI 契约。
- 独立 workspace 仓库没有 `solution/`、`alt/`、`verifier/`、`evidence/`、`PACKAGING.md`、`EVIDENCE.md`、`SELF-CHECK.md`、`trajectory.md`、`MANIFEST.sha256`、答案分支或父历史。
- 提取方式见 `PACKAGING.md`；不要把 `p18836-classdesk-enrollment-changes` 仓库交给解题模型。

## 3. 独立 verifier 矩阵（64 例）

运行方式：在对应分支根目录执行 `.venv/Scripts/python.exe verifier/run.py --verbosity 1`。测试库由 Django 测试运行器创建并在结束时销毁。

| 分支 | 测试数 | 结果 | 原始日志 |
|---|---|---|---|
| `main` / `candidate` | 64 | `FAILED (failures=23, errors=38)`，9 个顶层测试方法通过，退出码 1 | `evidence/runs/1_baseline_main.txt` |
| `solution-ref` | 64 | 全部通过，退出码 0 | `evidence/runs/2_solution_ref.txt` |
| `alt-ref` | 64 | 全部通过，退出码 0 | `evidence/runs/3_alt_ref.txt` |
| `evade-1` | 64 | 1 failed；`test_cr1_offered_seat_blocks_new_enrollment_after_queue_empties` | `evidence/runs/4_evade_1.txt` |
| `evade-2` | 64 | 1 failed；`test_cr2_coupon_discount_rounds_half_up_exactly` | `evidence/runs/5_evade_2.txt` |
| `evade-3` | 64 | 1 failed；`test_cr3_refund_uses_locked_price_not_current_course_price` | `evidence/runs/6_evade_3.txt` |
| `mutant-a` | 64 | 1 failed；`test_cr1_offer_accept_exactly_at_expiry_is_offer_expired` | `evidence/mutants/mutant-a.txt` |
| `mutant-b` | 64 | 3 个测试、4 个精确边界子例失败；`early_bird_cutoff_exact`、`coupon_valid_window_exact`、`exact_refund_boundaries` | `evidence/mutants/mutant-b.txt` |

基线通过项是 v1 旧行为与安全过滤：取消后重新报名、未发布课程过滤、首页/详情渲染、可用名额的表单报名、未知实体错误、已开课拒绝、学员账单、种子计数、确定性种子。其它新规则按变更单失败。

## 4. verifier 覆盖

### CR-01：名额、候补、错误码与并发（26）

- 满员创建候补且不收费；重复开放报名返回 409；候补清空后待确认邀约仍占名额。
- 取消确认报名后按 FIFO 发出 24 小时邀约；接受、放弃、过期、取消邀约、取消候补分别验证；候补名次在中间取消和转正后重算。
- **未 sweep 的邀约**：固定时钟到 `offer_expires_at` 时 accept 返回 409 `offer_expired` 且不收费；到期前 1 秒可成功。
- sweep 恰好到期、空 JSON body、非法字符串/数字/数组/对象 `as_of`；`declined` 与 `expired` 后 cancel 返回 `not_cancellable`；缺失报名三个动作返回 404 `enrollment_not_found`；已开课后的 accept 返回 `course_started`。
- 未发布课程不出现在总览与课程列表；页面 accept/decline 表单重定向与状态落地。
- 页面候补队列、中文状态与操作按钮；总览/课程接口查询预算。
- 10 线程抢 3 个名额；8 线程同人重复报名；均用 80 毫秒触发器放大竞争窗口。

### CR-02：计价、优惠、合法性约束与并发（16）

- 早鸟截止前、恰好截止、截止后取价；早鸟与百分比优惠叠加；封顶；`51505 × 10% = 5151` 分折扣。
- 早鸟价必须为正且低于正价、必须同时提供截止时间：`0`、等于正价、高于正价、缺截止时间均被数据库约束拒绝（`test_cr2_early_bird_configuration_must_be_valid`）。
- 优惠时间窗精确边界：`valid_from`（含）生效、`valid_until`（恰好相等）失效；停用/未知/远未来/远过去均拒绝且不落报名/账单；空、缺失、纯空白优惠码视为无优惠，数字/数组/对象类型返回 `invalid_request`。
- 同人同券跨课程占用；候补期间占用、取消后释放；候补转正沿用锁定报价；跨课程并发只成功一条。
- 课程页显示早鸟价和优惠码输入；带优惠码的表单报名实际落库并按折后价收费。

### CR-03：退款、边界与并发（14）

- 8 天 100%、6 天 80%、47 小时 50%；恰好 7 天 100%、恰好 48 小时 80%、7 天少 1 秒 80%、48 小时少 1 秒 50%。
- 开课后拒绝取消；候补/待确认取消退款为 0；待确认取消邀请下一位。
- 重复取消/并发取消只有一条退款；按报名锁定价格退款；取消后重新报名按新价收费且历史退款保留；学员页中文退款账单。
- 8 线程并发取消只写一条退款。

### 回归（8）

- 页面渲染与中文文案、表单报名与取消重定向、JSON 错误码、已开课拒绝、旧接口学员账单、种子计数、**连续两次 seed 的确定性与序列重置**。

## 5. 空目录克隆与补丁复验

- 六个分支分别从本地仓库克隆到新的空目录，使用同一任务虚拟环境解释器运行 64 例；结果见 `evidence/clone/`。
- 在只含 `main` 的空目录克隆上应用 `solution/implement.patch` 和 `alt/fix.patch`，再运行 64 例；结果均为 64/64，见 `evidence/clone/apply_solution_patch.txt`、`apply_alt_patch.txt`。
- 每个补丁在应用前都执行 `git apply --check`；补丁只覆盖 `config/`、`enrollments/`、`templates/`。应用后这三个应用目录与对应参考分支一致；`MANIFEST.sha256` 是分支专属清单，因受控文件集合不同而不同，需在应用后的工作树用 `python scripts/update_manifest.py` 重算。`evidence/clone/patch_tree_diff.txt` 记录实际 `git apply` 退出码、staged tree 与目标树 SHA，以及仅在 `MANIFEST.sha256` 上的差异；不声称全树逐字节一致。

## 6. 迁移升级与确定性种子

`evidence/migration/solution_before.json`、`solution_after.json` 与 `alt_before.json`、`alt_after.json` 记录：

1. 在空数据库上按 `main` 迁移并执行 `seed_demo --reset --anchor 2026-12-28T22:00:00+08:00`。
2. 计算原有四张业务表在 v1 列上的行数与 SHA-256。
3. 在同一数据库应用对应参考补丁与 0002/0003 迁移。
4. 原始列哈希逐项相同：member `25dcfe76…`、course `5099f824…`、enrollment `e6316344…`、ledger `7fa9dc9d…`；行数均为 8/6/18/18。`subtotal_cents`（solution）与 `quote_subtotal`（alt）各 18 行、mismatch 0。

确定性种子：

- `seed_demo --reset --anchor ...` 会重置序列并用锚点显式写入 Member/Course/Coupon/Enrollment/Ledger 的 `created_at`；`verifier/test_regression.py::test_regression_seed_demo_is_deterministic` 在不同运行时钟下连续执行两次并比较完整快照与 ID。
- `evidence/seed.json` 来自 `main` 初始 workspace：8 学员、6 课程、18 报名、18 账单、**0 个优惠码**。
- `evidence/seed-solution.json` 来自 `solution-ref`：8 学员、6 课程、18 报名、18 账单、**2 个优惠码**与早鸟字段。
- 初次种子哈希与旧版相比变化，是因为旧版 `created_at` 使用真实时钟；现在的值由固定锚点唯一决定，可重复。

## 7. 性能与并发观测

- 在 verifier 的 21 门课程夹具下：基线总览 23 条 SQL 超过 6 条预算；参考解与替代解均满足预算。
- 在 26 门课程的 query probe 下：基线首页 28 条、课程接口 27 条；reference 与 alt 均为首页 2 条、课程接口 1 条（`evidence/queries.txt`）。
- 并发测试的触发器定义与断言在 `verifier/test_cr1_waitlist.py`、`test_cr2_pricing.py`、`test_cr3_refunds.py`；原始日志显示通过。

## 8. 页面截图与真实浏览器 DOM 断言

`evidence/screenshots/` 含七张由 Playwright + Microsoft Edge 无头模式抓取的真实页面：

- `01-home.png`：课程总览，显示已确认/候补/待确认/剩余与课程已满。
- `02-early-bird-coupon-course.png`：早鸟价、早鸟截止、优惠码输入与立即报名。
- `03-waitlist-offer-course.png`：容量已满课程；沈予安待确认（确认名额/放弃名额）、周知夏候补中（取消候补）、加入候补。
- `04-member-refund-ledger.png`：林澈的已取消报名与 158.40 元退款账单；候补/取消时间固定为 2026-12-31 06:00/06:01/07:00。
- `05-enroll-success.png`：浏览器真实填写 WELCOME15 并提交后，页面显示「报名成功，已收取 ¥208.00」，新增林澈的已确认记录。
- `06-enroll-error-invalid-coupon.png`：浏览器真实填写 NOT-A-CODE 后，页面显示「报名未完成：优惠码不可用」，数据库未新增报名。
- `07-cancel-success-refund.png`：在学员详情页真实点击取消后，页面显示「报名已取消，账单已同步」，记录已取消并新增退款账单。

`manifest.json` 记录每张图的尺寸、角色、caption、场景、URL、viewport、scrollY、SHA-256 与 DOM 断言结果；`assertions.json` 是 Playwright 从真实页面读取的标签、元素几何、滚动位置与数据库检查结果，七张全部 `dom_assertions_ok=true` 且可见文本无拉丁字母。四个旧状态图的创建/取消时间由确定性种子与固定场景时间决定；操作反馈图展示浏览器动作当次的真实运行时间，manifest 明确记录了这一点。

一条命令重出全套截图与断言（在 `solution-ref` 工作树运行，需要本机 Edge；脚本会重置默认独立演示库 `classdesk_evidence`，可用 `CLASS_DESK_DB_NAME` 指定其它库）：

```powershell
$env:CLASS_DESK_DB_PASSWORD = "<本机 PostgreSQL 密码>"
.\.venv\Scripts\python.exe -m pip install -r requirements-evidence.txt
.\.venv\Scripts\python.exe scripts\capture_evidence.py
```

脚本 `scripts/capture_evidence.py` 会自动创建/迁移演示库、运行确定性 seed、建立 QM-103 候补与取消场景、启动本地 Django、使用 Playwright + Edge 抓图并写入上述三份证据文件；DOM/数据库任一断言失败即非零退出。Playwright 版本 1.66.1（`requirements-evidence.txt`，Apache-2.0），仅证据工具，不属于运行依赖。

## 9. 已知取舍

- 页面没有引入 JavaScript 框架，交互通过服务端表单完成；契约要求的展开、确认、取消与账单路径由渲染文本、重定向测试和真实浏览器截图共同覆盖。
- 外部支付、身份认证、后台管理、邮件通知与自动定时清理不在范围；过期由 `/api/ops/sweep/` 的 `as_of` 显式推进，便于确定性复现。
- 两套参考实现保留 `Enrollment`、`Course`、`Coupon` 的基础字段名以供验收夹具创建数据；新增报价、邀约、优惠占用与退款记账的内部机制故意不同，证明 verifier 不绑定参考解实现。
- 审查报告中的两个变体仅作为本地 `mutant-a/mutant-b` 证据分支与补丁保留；执行会话不推 `main`，不调用平台 solution 或知识包接口。
