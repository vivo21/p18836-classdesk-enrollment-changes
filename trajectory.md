# 构造与复核轨迹
## 1. 任务与选题
#09823 要求交付一件完整的 Django + PostgreSQL「需求变更」全栈题：包含任务说明、初始 workspace、参考解、verifier 与来源授权。选择虚构的课程报名台作为中等难度场景，因为报名、候补、计价和退款能在同一小组业务数据上形成连续变更，且能真实覆盖并发、数据库约束、金额舍入和页面状态。

## 2. 第 1 轮：先规格、后实现
2026-12-28 先写 `TASK.md`、三份变更单、`docs/API.md`、`docs/UI.md`，再写基线、verifier 与参考解。基线保留 v1 课程列表、报名、取消、收费和会员账单，以及 18 条合成报名记录。初版按 `solution-ref`、`alt-ref`、`evade-1`、`evade-2`、`evade-3` 展开六分支，45 例 verifier。

## 3. 第 1 轮独立审查与第 2 轮修复

独立审查第 1 轮判 FAIL，指出 7 项缺陷：verifier 漏测 `offer_expired`、`not_cancellable`、`enrollment_not_found`、`is_published` 与精确边界；初始 workspace 与参考解同库泄漏；早鸟价合法性未实现/未测；种子非确定性；补丁树/MANIFEST 自述不实；交付正文误称初始 workspace 含优惠码；截图为 HTTP 标签检查且缺操作反馈态。

第 2 轮逐项处理：

- **verifier 覆盖**：扩充到 64 例。新增邀约恰好到期、到期前 1 秒、sweep 恰好到期/空 body/非法 as_of、declined/expired 取消、缺失报名 404、已开课 accept、未发布课程过滤、页面 accept/decline 表单；早鸟截止相等、优惠生效/失效端点、空/缺失/空白/错误类型优惠码、课程表单带券；退款 7 天/48 小时精确边界与少 1 秒；连续两次确定性种子；早鸟价数据库约束。重建的 mutant A/B 均被拦住。
- **初始 workspace 隔离**：改写 `TASK.md` 为纯解题者视角，出题/分支/补丁说明移入 `PACKAGING.md`；新建独立公开仓库 `vivo21/p18836-classdesk-workspace`，只含 `workspace` orphan 单提交，无答案分支、无父历史；交付包仓库不再承载 workspace 分支。
- **早鸟价合法性**：两套参考解在 `Course` 增加数据库 CheckConstraint：早鸟价为空且截止为空，或 0 < 早鸟价 < 正价且截止非空；生成 0003 迁移；verifier 用 0/等于/高于正价/缺截止时间验证拒绝。
- **确定性种子**：`seed_demo --reset` 重置序列，Member/Course/Coupon/Enrollment/Ledger 的 `created_at` 显式取 `--anchor` 推导值；连续两次执行在不同运行时钟下得到相同 ID、创建时间与金额；新增回归测试。
- **补丁与 MANIFEST 边界**：改为如实声明补丁只覆盖 `config/`、`enrollments/`、`templates/`；MANIFEST 为分支专属清单并在应用后重算；`evidence/clone/patch_tree_diff.txt` 在最终基线重新记录实际树差异，不再声称全树逐字节一致。
- **种子数据归属**：`evidence/seed.json` 改为来自 main 的初始数据（0 优惠码）；`evidence/seed-solution.json` 记录参考解另有 2 个优惠码与早鸟字段；交付正文同步。
- **真实浏览器证据**：Playwright + Edge 抓取七张截图，包含报名成功、无效优惠码失败、取消成功三条操作反馈；`assertions.json` 改为真实页面标签、几何、滚动位置和数据库检查；四个旧状态图的场景时间固定，操作反馈图的时间明确为真实运行时刻。

## 4. 两套正确实现
- **solution-ref**：课程行用 `SELECT FOR UPDATE` 串行化；报名表的两个部分唯一约束守住「同人同课开放报名」与「同人同优惠码开放占用」；报名表内保存小计、折扣与优惠码快照；账单表的条件唯一约束守住一条报名至多一条退款；`Course` 有早鸟价合法性约束。
- **alt-ref**：用 PostgreSQL 两参数事务级 advisory lock 串行化课程操作；优惠码占用独立存入 `CouponUse`（唯一约束）；报价快照字段与邀约到期字段使用不同命名；课程计数用相关子查询聚合；退款金额保存在报名记录并依赖锁与幂等返回；金额舍入使用 `Decimal` 的 `ROUND_HALF_UP`；`Course` 有独立命名的早鸟价合法性约束。

两套实现都通过全部 64 个 verifier 用例。

## 5. 规避与变体判分
- `evade-1`：容量判断只数 `confirmed`，漏算 `offered`。仅 1 个断言失败。
- `evade-2`：用 Python `round` 做浮点舍入，`51505` 分打 10% 得 5150 而非 5151。仅 1 个断言失败。
- `evade-3`：取消退款取课程当前价格，而非报名锁定价格。仅 1 个断言失败。
- `mutant-a`：删除 `offer_expired` 检查。新增精确到期用例失败。
- `mutant-b`：早鸟截止、优惠截止、7 天、48 小时四处 off-by-one。3 个测试、4 个精确边界子例失败。

## 6. 交付前复核
- 六个代码分支与独立 workspace 仓库均已推送；匿名链接门禁、64 例六分支矩阵、两变体、迁移升级、空目录克隆与补丁边界证据在 `evidence/`。
- 交付包 `candidate` 包含答案；独立 workspace 仓库只有干净 v1。审查方可通过 verifier 独立重跑；执行会话不推 main、不向平台提交 solution。
