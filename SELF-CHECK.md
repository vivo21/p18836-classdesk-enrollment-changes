# 仓库内自查摘要

> 完整八道闸门、发布动作、最终 commit 与匿名可访问结果由工作台交接的 `selfcheck.md` 记录。本文件是仓库内的技术证据摘要，状态为冻结待独立审查，未向平台提交 solution。

## 1. 任务与环境

- 原始任务：#18836 `[客户代发] B5 需求变更·Django + Postgres·中等·#09823（平台托管 $83）`。
- 实际环境：Python 3.10.11、Django 5.1.15、psycopg 3.3.11、PostgreSQL 17.6 @ 127.0.0.1:5433。
- 实测版本原始输出：`evidence/versions.txt`。
- 合成种子摘要：`evidence/seed.json`（8 学员、6 课程、18 报名、18 账单、2 优惠码，全部为虚构数据）。

## 2. §4.1 内容与规格

- 三份变更单、API 契约、页面契约均先于 verifier 与参考解写入：`changes/CR-01-seats-and-waitlist.md`、`changes/CR-02-pricing-and-coupons.md`、`changes/CR-03-refunds.md`、`docs/API.md`、`docs/UI.md`。
- AC 与平台五条验收标准逐条对应：任务说明/初始 workspace/参考解/verifier 见 `TASK.md`、`main` 分支、`solution/implement.patch`、`alt/fix.patch`、`verifier/`；稳定复现见 `EVIDENCE.md` 与克隆日志；功能、回归、性能、交互覆盖见 45 个 verifier 用例；规避与多正确实现见三分支矩阵；来源授权见 `SOURCES.md` 与 `LICENSE`。
- 边界覆盖：空/非法 JSON、缺失实体、满员候补、24 小时临界、优惠码停用/未生效/已失效/未知、封顶、半分进位、48 小时与 7 天边界、并发抢位、同人重复、跨课程同码、并发取消。
- 所有演示姓名、邮箱域、课程与金额均为合成数据，无真实个人隐私或生产数据。
- 页面契约要求在实现中逐条落地；verifier 解析渲染后的 body 文本，确认「已确认」「候补中」「待确认」「退款」「优惠码」等标签存在，且可见文本无拉丁字母。

## 3. §4.2 交付物逐项对照

| 工单原文要求 | 实际交付与证据 | 状态 |
|---|---|---|
| 一道完整的「Django + Postgres·需求变更」题 | `TASK.md`、三份 `changes/`、`main` 初始 workspace、`solution-ref` 与 `alt-ref` 两套参考解、`verifier/` | 有 |
| 任务说明 | `TASK.md`、`docs/API.md`、`docs/UI.md` | 有 |
| 初始 workspace（保留模块关系/依赖/业务数据/服务） | `main`：`config/`、`enrollments/`、`templates/`、迁移、`seed_demo`；8/6/18/18 合成记录；`git clone` 即用 | 有 |
| 参考解 | `solution/implement.patch`、`alt/fix.patch`；两套机制不同的正确实现均 45/45 | 有 |
| verifier | `verifier/run.py`、`run.ps1`、`run.sh`、45 个独立断言，六分支逐字节同一 | 有 |
| 复现证据 | `evidence/runs/`、`evidence/clone/`、`evidence/migration/`、`evidence/screenshots/` | 有 |
| 来源与授权说明 | `SOURCES.md`、`LICENSE`，逐项列出依赖版本与许可证 | 有 |

## 4. §4.3 证据覆盖

- 参考解四张真实截图：`evidence/screenshots/01-home.png`、`02-early-bird-coupon-course.png`、`03-waitlist-offer-course.png`、`04-member-refund-ledger.png`。
- 主题覆盖：课程总览（主视图）、优惠课程报名（早鸟价/优惠码）、候补与待确认邀约（确认/放弃/取消按钮）、学员退款账单（已取消/退款）。
- `manifest.json` 记录 1440 宽视口尺寸、角色、caption、场景与互不相同的 SHA-256；`assertions.json` 为实时 HTTP 标签断言，四页 `ok: true`。
- HTML 契约另由 verifier 的页面用例覆盖；重定向、表单报名/取消、中文状态和账单类型均实际运行。

## 5. §4.4 测试有效性

- `main` 在 45 个测试中 38 个未通过（17 failed、21 errors），仅 7 条保持 v1 行为的路径通过；原始日志 `evidence/runs/1_baseline_main.txt`。
- 三个规避实现各只有 1 个失败，且分别是目标规则：
  - `evade-1`：待确认邀约占位失效，失败 `test_cr1_offered_seat_blocks_new_enrollment_after_queue_empties`。
  - `evade-2`：银行家舍入，失败 `test_cr2_coupon_discount_rounds_half_up_exactly`（5150 != 5151）。
  - `evade-3`：退款按现价，失败 `test_cr3_refund_uses_locked_price_not_current_course_price`（30000 != 10000）。
- 期望值独立计算：退款金额、优惠折扣、候补名次、容量与收费在测试内按规格重新计算，不读取实现快照。
- 实际测试数 45，与 README、交付正文、`evidence/runs/` 一致。

## 6. §4.5 真实输入与独立 oracle

- 迁移升级：在空库按 `main` 迁移并写入 18 条数据，应用参考补丁后原始四张业务表行数与 SHA-256 完全一致；`subtotal_cents` 18 行回填 0 差异（solution），`quote_subtotal` 18 行回填 0 差异（alt）。证据：`evidence/migration/*.json`。
- 并发：10 线程抢 3 个名额、8 线程重复报名、2 线程跨课程抢同一优惠码、8 线程重复取消，在 PostgreSQL 触发器放大竞争窗口下均只留下允许结果。
- 性能：26 门课程下基线总览 23 条 SQL，参考解与替代解总览 2 条、课程接口 1 条，满足 6/3 条预算；`evidence/queries.txt`。
- 空目录克隆：六个分支及两份补丁应用的克隆结果在 `evidence/clone/`；补丁应用后的暂存树与对应参考分支树 SHA 完全一致，见 `patch_tree_diff.txt`。

## 7. §4.7 自述一致性

- README 声明 45 个测试，三个正确/混合结果与原始日志一致；基线为 7 通过、38 未通过。
- 版本号来自实测 `evidence/versions.txt`；依赖版本与 `requirements.txt` 一致。
- 仓库内不写死会漂移的分支 HEAD；最终交付 SHA 由工作台 `delivery.json` 与 `selfcheck.md` 记录并回读。
- 所有补丁已在 `main` 干净克隆上 `git apply --check` 通过；LF 统一后重新生成并复验。

## 8. §4.6 与 §4.8

公开分支推送、匿名 `git ls-remote`/链接门禁、主分支冻结合规、交付金额与 96 小时分享提醒由工作台交接 `selfcheck.md` 记录；当前仓库状态为冻结待独立审查，不包含向平台提交的 solution。
