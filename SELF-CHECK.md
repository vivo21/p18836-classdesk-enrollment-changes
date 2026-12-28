# 仓库内自查摘要（第 3 轮修复）

> 完整八道闸门、最终 commit、匿名可访问与冻结状态由工作台交接的 `selfcheck.md` 记录。本文件是仓库内的技术证据摘要，状态为冻结待第 3 轮独立审查，未向平台提交 solution。

## 1. 任务与环境

- 原始任务：#18836 `[客户代发] B5 需求变更·Django + Postgres·中等·#09823（平台托管 $83）`。
- 实际环境：Python 3.10.11、Django 5.1.15、psycopg 3.3.11、PostgreSQL 17.6 @ 127.0.0.1:5433。
- 实测版本原始输出：`evidence/versions.txt`。
- 初始 workspace 种子摘要：`evidence/seed.json`（8 学员、6 课程、18 报名、18 账单、0 优惠码，全部为虚构数据）。
- 参考解种子摘要：`evidence/seed-solution.json`（另含 2 个优惠码与早鸟字段）。

## 2. §4.1 内容与规格

- 三份变更单、API 契约、页面契约与 verifier 一致；`TASK.md` 是纯解题者视角，不含分支、补丁、规避样本或出题交付指令；出题与提取说明在 `PACKAGING.md`。
- 干净初始 workspace 在**独立仓库** `vivo21/p18836-classdesk-workspace` 的 `workspace` orphan 单提交，仅含 v1 代码、确定性种子、解题者 TASK/README、changes 与 API/UI 契约；不含答案、verifier、证据、清单或任何父提交。
- AC 与平台五条验收标准逐条对应：任务说明/初始 workspace/参考解/verifier 见 `TASK.md`、独立 workspace 仓库、`solution/implement.patch`、`alt/fix.patch`、`verifier/`；稳定复现见 `EVIDENCE.md` 与克隆日志；功能、回归、性能、交互覆盖见 64 个 verifier 用例；规避/变体与多正确实现见矩阵；来源授权见 `SOURCES.md` 与 `LICENSE`。
- 边界覆盖：空/非法 JSON、缺失实体、满员候补、邀约恰好到期与到期前 1 秒、优惠码时间窗含端点、早鸟截止恰好相等、早鸟价合法性（0/等于/高于正价/缺截止时间）、48 小时/7 天精确边界与少 1 秒、并发抢位、同人重复、跨课程同码、并发取消、未发布过滤、表单 accept/decline。
- 所有演示姓名、邮箱域、课程与金额均为合成数据，无真实个人隐私或生产数据。
- 页面契约要求在实现中逐条落地；verifier 解析渲染后的 body 文本，确认中文标签存在且可见文本无拉丁字母。

## 3. §4.2 交付物逐项对照

| 工单原文要求 | 实际交付与证据 | 状态 |
|---|---|---|
| 一道完整的「Django + Postgres·需求变更」题 | `TASK.md`、三份 `changes/`、独立 workspace 仓库的 v1 工程、`solution-ref` 与 `alt-ref` 两套参考解、`verifier/` | 有 |
| 任务说明 | `TASK.md`（解题者视角）、`docs/API.md`、`docs/UI.md` | 有 |
| 初始 workspace（保留模块关系/依赖/业务数据/服务） | 独立仓库 `vivo21/p18836-classdesk-workspace`：`config/`、`enrollments/` v1、`templates/`、`0001_initial.py`、确定性 `seed_demo`；8/6/18/18 合成记录；单 orphan 提交 | 有 |
| 参考解 | `solution/implement.patch`、`alt/fix.patch`；两套机制不同的正确实现均 64/64 | 有 |
| verifier | `verifier/run.py`、`run.ps1`、`run.sh`、64 个独立断言，六分支逐字节同一 | 有 |
| 复现证据 | `evidence/runs/`、`evidence/mutants/`、`evidence/clone/`、`evidence/migration/`、`evidence/screenshots/` | 有 |
| 来源与授权说明 | `SOURCES.md`、`LICENSE`，逐项列出依赖版本与许可证 | 有 |

## 4. §4.3 证据覆盖

- 七张真实截图：`evidence/screenshots/01-home.png`、`02-early-bird-coupon-course.png`、`03-waitlist-offer-course.png`、`04-member-refund-ledger.png`、`05-enroll-success.png`、`06-enroll-error-invalid-coupon.png`、`07-cancel-success-refund.png`。
- 覆盖主视图、早鸟/优惠页、候补与待确认操作、退款账单、报名成功反馈、无效优惠码失败反馈、取消成功反馈。
- `manifest.json` 记录 1440 宽视口尺寸、角色、caption、场景、URL、scrollY、SHA-256；七个哈希互不相同。
- `assertions.json` 是 Playwright 真实浏览器读取的标签、几何、滚动位置与数据库检查，七张全部 `dom_assertions_ok=true`，可见文本无拉丁字母；不再把 HTTP 字符串检查称作 DOM 断言。
- 旧四张状态图的种子/场景时间由 `--anchor` 与固定场景时间决定；操作反馈图的时间是动作当次的真实运行时间，manifest 明确记录。

## 5. §4.4 测试有效性

- `main` 在 64 个测试中为 `FAILED (failures=23, errors=38)`（9 个顶层测试方法通过；子测试失败会额外计入 failures/errors）；原始日志 `evidence/runs/1_baseline_main.txt`。
- 三个规避实现各只有 1 个失败，且分别是目标规则：
  - `evade-1`：待确认邀约占用名额失效，失败 `test_cr1_offered_seat_blocks_new_enrollment_after_queue_empties`。
  - `evade-2`：银行家舍入，失败 `test_cr2_coupon_discount_rounds_half_up_exactly`（5150 != 5151）。
  - `evade-3`：退款按现价，失败 `test_cr3_refund_uses_locked_price_not_current_course_price`（30000 != 10000）。
- 审查变体复跑：`mutant-a`（删除邀约到期检查）失败 `test_cr1_offer_accept_exactly_at_expiry_is_offer_expired`；`mutant-b`（四处 off-by-one）失败 3 个测试、4 个精确子例。日志在 `evidence/mutants/`。
- 期望值独立计算：退款金额、优惠折扣、候补名次、容量与收费在测试内按规格重新计算，不读取实现快照。
- 实际测试数 64，与 README、交付正文、`evidence/runs/` 一致。

## 6. §4.5 真实输入与独立 oracle

- 迁移升级：在空库按 `main` 迁移并写入 18 条数据，应用参考补丁后原始四张业务表行数与 SHA-256 完全一致（member `25dcfe76…`、course `5099f824…`、enrollment `e6316344…`、ledger `7fa9dc9d…`）；`subtotal_cents` 18 行回填 0 差异（solution），`quote_subtotal` 18 行回填 0 差异（alt）。证据：`evidence/migration/*.json`。
- 确定性种子：连续两次 `seed_demo --reset --anchor` 在不同运行时钟下比较快照与 ID，作为 verifier 回归用例通过；`evidence/seed.json` 与 `evidence/seed-solution.json` 分别记录初始与参考数据的确定性摘要。
- 并发：10 线程抢 3 个名额、8 线程重复报名、2 线程跨课程抢同一优惠码、8 线程重复取消，在 PostgreSQL 触发器放大竞争窗口下均只留下允许结果。
- 性能：verifier 夹具下基线总览 23 条 SQL 超过 6 条上限；26 门课程的 probe 下基线首页/接口为 28/27 条，参考解与替代解均为 2/1 条。证据 `evidence/queries.txt`。
- 空目录克隆：六个分支与两份补丁应用的克隆结果在 `evidence/clone/`；补丁只覆盖应用代码与迁移，应用后应用目录一致，`MANIFEST.sha256` 是分支专属清单并需重算，见 `patch_tree_diff.txt`。

## 7. §4.7 自述一致性

- README 声明 64 个测试；`solution-ref`、`alt-ref` 各 64/64，`evade-1/2/3` 各 63/64，`main` `FAILED (failures=23, errors=38)`；与原始日志一致。
- `evidence/seed.json` 明确为初始 workspace（0 优惠码）；参考解优惠码与早鸟字段只在 `evidence/seed-solution.json`。
- 版本号来自实测 `evidence/versions.txt`；`requirements.txt` 为 Django 5.1.15、psycopg[binary] 3.3.11。Playwright 1.66.1 仅证据工具，未写入运行依赖。
- 仓库内不写死会漂移的分支 HEAD；最终交付 SHA 由工作台 `delivery.json` 与 `selfcheck.md` 记录并回读。
- 补丁只覆盖应用代码与迁移；不再声称应用后全树逐字节一致，`patch_tree_diff.txt` 记录最终基线与实际差异。

## 8. §4.6 与 §4.8

公开分支/独立 workspace 仓库推送、匿名 `git ls-remote`、链接门禁、主分支冻结合规、交付金额与 96 小时分享提醒由工作台交接 `selfcheck.md` 记录；当前仓库状态为冻结待第 3 轮独立审查，不包含向平台提交的 solution。

## 9. 第 3 轮契约与证据修复

- 第 2 轮审查指出 3 项：CR-02 未写明早鸟价/截止时间配对规则而 verifier 强制配对；非字符串 `coupon_code` 的 `invalid_request` 错误码未在 API 文档定义；截图抓取脚本未入交付仓库、无一键复跑命令。
- CR-02（交付包与独立 workspace 仓库同步）明文补充「早鸟价与早鸟截止时间必须同时设置；只设置其一为非法配置，写入必须被拒绝；都为空表示无早鸟活动」；verifier 与两套参考解未改。
- `docs/API.md`（两仓库同步）补充非字符串 `coupon_code` 返回 400 `invalid_request`，错误表同步更新；verifier 未改。
- 新增 `scripts/capture_evidence.py` 与 `requirements-evidence.txt`（`playwright==1.66.1`），自动创建/迁移独立演示库、确定性 seed、启动 Django、用 Playwright + Edge 抓 7 张图并执行 DOM/几何/数据库断言；README 与 EVIDENCE 写明一条命令复跑方式；断言失败非零退出，不读写平台凭证。
- 已在 `solution-ref` 实际执行脚本成功，重出 7 张截图并更新 `manifest.json`/`assertions.json`；05、07 因动作当次真实运行时间不同而哈希更新，其余不变。
- 64 例 verifier、应用代码与迁移未变；最终 HEAD 重跑结果与上一轮一致：`solution-ref`/`alt-ref` 各 64/64，`main` `FAILED (failures=23, errors=38)`，`evade-1/2/3` 各 1 失败。
