# 出题、提取与验证说明

## 1. 两个完全不同的使用面

本任务用**两个公开仓库**隔离两个使用面，答案仓库不再承载初始 workspace 分支：

| 面 | 所在位置 | 内容 | 给谁 |
|---|---|---|---|
| 干净初始 workspace | 独立仓库 `vivo21/p18836-classdesk-workspace`，`workspace` 分支（单提交、无父提交、无其他分支） | 仅 v1 应用与解题者视角的任务/契约 | 解题模型、做题人 |
| 出题交付包 | `candidate` 分支（最终发布后为 `main`） | 初始工程来源、verifier、两套参考解、规避样本、审查变体、证据与授权 | 出题方、独立审查、最终验收 |
| 参考实现 | `solution-ref`、`alt-ref` | 两套机制不同的正确实现 | 审核与判分 |
| 规避样本 | `evade-1`、`evade-2`、`evade-3` | 每个只在参考解上注入一条规则缺陷 | 验证 verifier 的区分度 |

**不要把 `p18836-classdesk-enrollment-changes` 仓库交给解题模型。**
该仓库的 `candidate` / `main` 及参考分支包含 `solution/implement.patch`、`alt/fix.patch`、`evidence/evasion/`、`evidence/mutants/`、本文件、`EVIDENCE.md`、`SELF-CHECK.md`、`trajectory.md` 与带答案导航的 `README.md`。初始 workspace 只存在于独立仓库 `p18836-classdesk-workspace`，该仓库只有 `workspace` 单提交；两个仓库没有共享 ref 或父提交。

## 2. 干净初始 workspace

独立仓库 `vivo21/p18836-classdesk-workspace` 的 `workspace` 分支只包含：

- `TASK.md`：解题者视角的三轮变更说明，不含分支、补丁、规避样本或出题交付指令。
- `README.md`：只说明 v1 工程、运行方式与变更单入口。
- `changes/CR-01-seats-and-waitlist.md`、`CR-02-pricing-and-coupons.md`、`CR-03-refunds.md`。
- `docs/API.md`、`docs/UI.md`。
- `config/`、`enrollments/` v1（含 `0001_initial.py`、`seed_demo.py`、4 个冒烟测试、无 `services.py`、无 `0002`/`0003`）、`templates/`、`manage.py`、`requirements.txt`、`.env.example`、`.gitignore`、`.gitattributes`。

它**不含**：`solution/`、`alt/`、`verifier/`、`evidence/`、`scripts/update_manifest.py`、`PACKAGING.md`、`SOURCES.md`、`EVIDENCE.md`、`SELF-CHECK.md`、`trajectory.md`、`MANIFEST.sha256`、任何参考分支的父提交。

提取方式二选一：

```powershell
git clone --branch workspace --single-branch https://github.com/vivo21/p18836-classdesk-workspace classdesk-workspace
git -C classdesk-workspace log --oneline --all
```

克隆后 `git log --oneline --all` 只有一条 workspace 提交，`git branch -a` 只有 `workspace`，且该提交没有 parent；无法通过父提交、其他 refs、该仓库远程或打包文档找到答案。交付给解题模型的应是这个独立仓库，而不是 `p18836-classdesk-enrollment-changes` 的任何分支或归档。

## 3. 应用代码补丁与清单边界

`solution/implement.patch` 与 `alt/fix.patch` 只覆盖应用代码与迁移：

```text
config/
enrollments/
templates/
```

它们不包含答案说明、证据、verifier、`MANIFEST.sha256` 或清单自身。`MANIFEST.sha256` 是**分支专属清单**：main/candidate、solution-ref、alt-ref、evade-* 的受控文件集合不同（参考/替代/规避分支多出 `services.py` 或 `flow.py` 与新增迁移）。因此：

- 在 main 上应用补丁后，`config/`、`enrollments/`、`templates/` 与目标分支一致；
- 全树不会因此等于目标分支，差异只在 `MANIFEST.sha256`（且补丁树上的清单仍记录 main 文件集合，不能拿来校验参考分支）；
- 需要目标分支清单时，在应用后的工作树运行 `python scripts/update_manifest.py` 重新计算，或直接使用对应分支自己的 `MANIFEST.sha256`。

`evidence/clone/patch_tree_diff.txt` 记录最终基线上的实际 `git apply --check`、树 SHA 和逐文件差异；不要把它读成“全树逐字节相同”。

## 4. 验证入口与基线/参考/规避结果

```powershell
$env:CLASS_DESK_DB_PASSWORD = "<本机 PostgreSQL 密码>"
.\.venv\Scripts\python.exe verifier\run.py --verbosity 1
```

verifier 共 64 例，使用本机 PostgreSQL 17.6 的临时测试库，测试结束后销毁。最终结果：

- `main` / `candidate`：64 例，`FAILED (failures=23, errors=38)`；9 个顶层测试方法通过，子测试失败会额外计入 failures/errors。
- `solution-ref`：64/64 通过。
- `alt-ref`：64/64 通过。
- `evade-1`、`evade-2`、`evade-3`：各 63/64，只失败各自对应的单条规则。
- `mutant-a`：删除邀约到期 accept 检查，仅 `test_cr1_offer_accept_exactly_at_expiry_is_offer_expired` 失败。
- `mutant-b`：四处边界 off-by-one，3 个测试（4 个精确子例）失败。

完整原始输出在 `evidence/runs/`、`evidence/mutants/`、`evidence/clone/`。

## 5. 构造分支

- `main`：本地初始打包分支；最终发布前不推送，最终发布 Agent 会把受审 commit 推到 `main`。执行会话只推送 `candidate`、`solution-ref`、`alt-ref`、`evade-*`、`workspace`。
- `candidate`：与最终本地 `main` 同 commit 的公开交付分支，供独立审查访问。
- `solution-ref`：从 `main` 复制参考代码并叠加早鸟价数据库约束、确定性种子与 0002/0003 迁移。
- `alt-ref`：从 `main` 复制替代代码并叠加同样的规则与独立命名的约束/迁移。
- `evade-1/2/3`：从 `solution-ref` 单点注入原有三类规避。
- `mutant-a/b`：本地审查变体，不要求发布为公开分支；其补丁与运行日志进入证据。

## 6. 出题交付指令

1. 保持独立仓库 `p18836-classdesk-workspace` 只有一个 orphan `workspace` 分支；任何答案、证据、verifier、打包说明都只进入 `p18836-classdesk-enrollment-changes` 的 `candidate` / `main` 及其答案分支。
2. 修改 `config/`、`enrollments/`、`templates/` 后重跑 64 例；修改 verifier 也必须六分支共用同一份。
3. `solution-ref`、`alt-ref`、`evade-*` 各自的 `MANIFEST.sha256` 用 `python scripts/update_manifest.py` 在该分支工作树生成；不要在 main 上复制参考分支清单。
4. 保持冻结：执行会话不推 `main`、不调用 `POST /solution`、不提交知识包；最终发布与知识包由用户/工作台放行。
5. 修改任何公共证据后重新跑匿名链接门禁和空目录克隆，不沿用旧结果。

## 7. 授权

见 `SOURCES.md` 与根目录 `LICENSE`。初始 workspace 的解题说明随 `workspace` 分支提供；授权与依赖清单属于交付包层面的说明。
