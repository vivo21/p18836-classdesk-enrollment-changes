# 复现证据索引

本文件记录实现后的实际命令、环境与结果。完整原始日志在 `evidence/runs/`、`evidence/clone/`、`evidence/migration/`；版本与种子摘要在 `evidence/` 根目录。

## 1. 环境

```text
Python 3.10.11
Django 5.1.15
psycopg 3.3.11 / psycopg-binary 3.3.11
PostgreSQL 17.6 @ 127.0.0.1:5433
```

`evidence/versions.txt` 是实测版本输出。数据库口令只从 `CLASS_DESK_DB_PASSWORD` 读取，未写入日志或仓库。

## 2. 独立 verifier 矩阵

运行方式：在对应分支根目录执行 `.venv/Scripts/python.exe verifier/run.py --verbosity 1`。测试库由 Django 测试运行器创建并在结束时销毁。

| 分支 | 测试数 | 结果 | 原始日志 |
|---|---|---|---|
| `main` | 45 | 38 未通过（17 failed、21 errors），7 通过，退出码 1 | `evidence/runs/1_baseline_main.txt` |
| `solution-ref` | 45 | 全部通过，退出码 0 | `evidence/runs/2_solution_ref.txt` |
| `alt-ref` | 45 | 全部通过，退出码 0 | `evidence/runs/3_alt_ref.txt` |
| `evade-1` | 45 | 1 failed；`test_cr1_offered_seat_blocks_new_enrollment_after_queue_empties` | `evidence/runs/4_evade_1.txt` |
| `evade-2` | 45 | 1 failed；`test_cr2_coupon_discount_rounds_half_up_exactly` | `evidence/runs/5_evade_2.txt` |
| `evade-3` | 45 | 1 failed；`test_cr3_refund_uses_locked_price_not_current_course_price` | `evidence/runs/6_evade_3.txt` |

基线仍有 7 个用例通过：取消后重新报名、基础页面渲染、可用名额的表单报名与收费、未知实体错误、已开课拒绝、学员账单与种子数据计数；其余新规则按变更单失败。

## 3. verifier 覆盖

### CR-01：名额、候补与并发（15）

- 满员创建候补且不收费；重复开放报名返回 409。
- 取消确认报名后按 FIFO 发出 24 小时邀约并继续占位；接受、放弃、过期、取消邀约、取消候补分别验证。
- 候补名次重算；候补清空后待确认邀约仍阻止新报名占位。
- 页面候补队列、中文状态与操作按钮；总览和课程接口查询预算。
- 10 线程抢 3 个名额；8 线程同人重复报名；均用 80 毫秒触发器放大竞争窗口。

### CR-02：计价与优惠（11）

- 早鸟截止前后取价；早鸟与百分比优惠叠加；封顶；`51505 × 10% = 5151` 分折扣。
- 停用、未生效、已失效、未知优惠码均拒绝且不落报名/账单。
- 同人同券跨课程占用；候补期间占用、取消后释放；候补转正沿用锁定报价；跨课程并发只成功一条。
- 课程页显示早鸟价和优惠码输入。

### CR-03：退款（12）

- 8 天 100%、6 天 80%、47 小时 50%；48 小时整与 7 天整边界。
- 开课后拒绝取消；候补/待确认取消退款为 0；待确认取消邀请下一位。
- 重复取消只有一条退款；按报名锁定价格退款；学员页中文退款账单。
- 8 线程并发取消只写一条退款。

### 回归（7）

- 页面渲染与中文文案、表单报名与取消重定向、JSON 错误码、已开课拒绝、旧接口学员账单与种子数据计数。

## 4. 空目录克隆与补丁复验

- 六个分支分别从本地仓库克隆到新的空目录，使用同一任务虚拟环境解释器运行 verifier；结果见 `evidence/clone/`。
- 在只含 `main` 的空目录克隆上应用 `solution/implement.patch` 和 `alt/fix.patch`，再运行 verifier；结果均为 45/45，见 `evidence/clone/apply_solution_patch.txt`、`apply_alt_patch.txt`。
- 每个补丁在应用前都执行 `git apply --check`；应用后与对应分支的代码目录逐文件比对，差异见 `evidence/clone/patch_tree_diff.txt`。

## 5. 迁移升级

`evidence/migration/solution_before.json`、`solution_after.json` 与 `alt_before.json`、`alt_after.json` 记录：

1. 在空数据库上按 `main` 迁移并执行 `seed_demo --reset --anchor 2026-12-28T22:00:00+08:00`。
2. 计算原有四张业务表在 v1 列上的行数、金额与内容哈希。
3. 在同一数据库应用对应参考补丁与新增迁移。
4. 重新计算原始列哈希，行数与内容一致；新小计字段回填为报名价格，优惠与退款附加字段为默认空值或零。

## 6. 性能与并发观测

- 课程总览在 20 门额外课程下：基线 23 条 SQL，超过 6 条预算；参考解与替代解使用聚合/子查询，均满足预算（实测见 `evidence/queries.txt`）。
- 并发测试的触发器定义与断言在 `verifier/test_cr1_waitlist.py`、`test_cr2_pricing.py`、`test_cr3_refunds.py`；原始日志显示通过。

## 7. 页面截图证据

`evidence/screenshots/` 含四张由 Microsoft Edge 159.0.4402.78 无头模式抓取的真实页面：

- `01-home.png`：课程总览，显示已确认、候补、待确认与课程已满状态。
- `02-early-bird-coupon-course.png`：早鸟价、早鸟截止、优惠码输入与立即报名。
- `03-waitlist-offer-course.png`：容量已满的课程，候补队列中同时存在待确认邀约与候补中记录，按钮为确认名额、放弃名额、取消候补、加入候补。
- `04-member-refund-ledger.png`：已取消报名及 158.40 元退款账单。

`manifest.json` 记录每张图的尺寸、角色、caption、数据场景与 SHA-256，四个哈希互不相同。`assertions.json` 是服务器实时响应的标签断言，四页全部为 `ok: true`；`verifier/` 的页面用例同时检查可见文本无拉丁字母。截图在 `solution-ref` 上生成，演示库为 `classdesk_demo_final`，场景由 `prepare_screenshot_data.py` 对应的两次候补报名与一次取消产生。

## 8. 已知取舍

- 页面没有引入 JavaScript 框架，交互通过服务端表单完成；契约要求的展开、确认、取消与账单路径由渲染文本、重定向测试和真实浏览器截图共同覆盖。
- 外部支付、身份认证、后台管理、邮件通知与自动定时清理不在范围；过期由 `/api/ops/sweep/` 的 `as_of` 显式推进，便于确定性复现。
- 两套参考实现保留 `Enrollment`、`Course`、`Coupon` 的基础字段名以供验收夹具创建数据；新增报价、邀约、优惠占用与退款记账的内部机制故意不同，证明 verifier 不绑定参考解实现。
