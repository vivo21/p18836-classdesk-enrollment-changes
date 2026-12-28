# 接口契约

本契约描述完成三轮变更后的最终行为。v1 的接口已经有课程查询、报名创建、取消和学员详情；新增字段与错误码在对应变更单中逐步出现。独立验收只通过这些公开接口和页面观察结果，不依赖内部函数名、表结构或新增字段命名。

## 通用约定

- 所有接口返回 UTF-8 JSON 对象；成功不使用外层包装。
- 失败返回 4xx，正文为 `{"error": "<错误码>", "message": "<中文说明>"}`。
- 时间使用 ISO 8601；带时区偏移。服务端业务时区为 `Asia/Shanghai`。
- 金额单位一律是整数分，不使用浮点金额。
- 接口不要求登录；HTML 表单保留 Django CSRF 保护，JSON 接口按本地演示约定免除 CSRF。
- 未知路径返回 404；方法不匹配返回 405。

## 数据形状

### 课程对象

完成全部变更后，课程对象固定包含：

```json
{
  "id": 1,
  "code": "QM-101",
  "title": "手冲咖啡入门",
  "start_at": "2027-01-08T10:00:00+08:00",
  "capacity": 6,
  "price_cents": 16800,
  "early_bird_price_cents": null,
  "early_bird_until": null,
  "confirmed_count": 3,
  "offered_count": 0,
  "waitlist_count": 0,
  "remaining": 3,
  "is_full": false
}
```

`confirmed_count` 只数 `confirmed`；`offered_count` 只数 `offered`；`waitlist_count` 只数 `waitlisted`；`remaining = max(capacity - confirmed_count - offered_count, 0)`；`remaining == 0` 时 `is_full` 为真。

### 报名对象

完成全部变更后，报名对象固定包含：

```json
{
  "id": 11,
  "member_id": 2,
  "course_id": 1,
  "status": "waitlisted",
  "price_cents": 14280,
  "subtotal_cents": 16800,
  "discount_cents": 2520,
  "coupon_code": "WELCOME15",
  "created_at": "2026-12-28T22:00:00+08:00",
  "cancelled_at": null,
  "offer_expires_at": null,
  "waitlist_position": 1,
  "refund_cents": 0
}
```

- `status` 取值：`confirmed`、`waitlisted`、`offered`、`cancelled`、`declined`、`expired`。
- `subtotal_cents` 是早鸟价或正价的小计；`discount_cents` 是优惠折扣；`price_cents = subtotal_cents - discount_cents`。
- `coupon_code` 是大写快照；没有使用优惠码时为 `null`。
- `offer_expires_at` 只在 `offered` 时非空，其余状态为 `null`。
- `waitlist_position` 只在 `waitlisted` 时为正整数，从 1 开始；其他状态为 `null`。
- `refund_cents` 是该报名所有 `refund` 账单金额之和；没有退款时为 0。

## 课程查询

### `GET /api/courses/`

返回 `{"courses": [课程对象, ...]}`，按 `start_at`、`id` 升序，只包含已发布课程。SQL 条数不随课程数增长。

### `GET /api/courses/<id>/`

返回课程对象。不存在时 404，`error` 为 `course_not_found`。

## 学员查询

### `GET /api/members/<id>/`

返回：

```json
{
  "id": 1,
  "name": "林澈",
  "enrollments": [报名对象, ...],
  "ledger": [
    {
      "id": 1,
      "enrollment_id": 1,
      "kind": "charge",
      "amount_cents": 16800,
      "memo": "课程报名收费",
      "created_at": "2026-12-28T22:00:00+08:00"
    }
  ]
}
```

报名按 `created_at`、`id` 升序；账单按 `created_at`、`id` 升序。学员不存在时 404，`error` 为 `member_not_found`。`ledger[].kind` 为 `charge` 或 `refund`，金额均为正整数。

## 报名

### `POST /api/enrollments/`

请求体：

```json
{"member_id": 1, "course_id": 2, "coupon_code": "welcome15"}
```

`coupon_code` 可省略、为 `null` 或空字符串，均表示不使用优惠码；不是字符串（数字、数组、对象等）时返回 400 `invalid_request`。`member_id`、`course_id` 必须是 JSON 整数，布尔值不视为整数。

成功返回 201：

```json
{"enrollment": 报名对象, "charged_cents": 0}
```

`charged_cents` 只表示本次请求立即写入的收费金额：直接确认时等于 `price_cents`；进入候补时恒为 0。

状态与错误：

| 情形 | HTTP | `error` |
|---|---|---|
| 请求不是 JSON 对象、缺少或类型不对的学员/课程编号、`coupon_code` 不是字符串 | 400 | `invalid_request` |
| 学员不存在 | 404 | `member_not_found` |
| 课程不存在 | 404 | `course_not_found` |
| 课程已开始 | 409 | `course_started` |
| 同一学员在该课程已有开放报名 | 409 | `already_enrolled` |
| 优惠码未知、停用、未到生效时间或已失效 | 400 | `invalid_coupon` |
| 同一学员同一优惠码已有另一条开放报名 | 409 | `coupon_already_used` |

“开放报名”指 `confirmed`、`waitlisted`、`offered`。

名额与候补规则：

1. 课程尚无待确认邀约、没有候补、且 `confirmed + offered < capacity` 时，新报名直接 `confirmed` 并写一条 `charge`。
2. 其他情况（占用已满，或课程已有候补）新报名为 `waitlisted`，不写 `charge`。
3. 候补顺序按 `created_at`、`id` 升序。
4. 报名提交时锁定 `subtotal_cents`、`discount_cents`、`price_cents`、`coupon_code`；后续价格或优惠码状态变化不影响该记录。

### `POST /api/enrollments/<id>/cancel/`

请求体可为空。成功返回 200：

```json
{
  "enrollment": 报名对象,
  "refund_cents": 0,
  "promoted_enrollment_id": null
}
```

- `confirmed` 且课程未开始：按 CR-03 分档写一条退款账单，状态变 `cancelled`；若该课程没有其他待确认邀约且有候补，队首变 `offered`，`promoted_enrollment_id` 为该报名编号。
- `waitlisted`：状态变 `cancelled`，退款 0，不改变名额，不邀请下一位。
- `offered`：状态变 `cancelled`，退款 0，释放名额并邀请下一位候补，`promoted_enrollment_id` 为下一位编号。
- 已 `cancelled`：返回 200，`refund_cents` 等于已有退款账单之和，不写新账单，`promoted_enrollment_id` 为 `null`。
- `declined`、`expired`：409 `not_cancellable`。
- `confirmed` 且课程已开始：409 `course_started`，报名与账单不变。
- 报名不存在：404 `enrollment_not_found`。

同一报名的重复或并发取消只能产生一条退款账单。

### `POST /api/enrollments/<id>/offer/accept/`

请求体可为空。只有 `offered` 且未超过 `offer_expires_at`、课程未开始时可接受。成功返回 200：

```json
{"enrollment": 报名对象, "charged_cents": 16800}
```

状态变 `confirmed`，`offer_expires_at` 清空，按快照 `price_cents` 写一条 `charge`，`charged_cents` 等于该金额。已不是 `offered` 时 409 `not_offered`；当前时间达到或超过 `offer_expires_at`（含恰好到期）时 409 `offer_expired` 且不得收费；课程已开始 409 `course_started`；报名不存在 404 `enrollment_not_found`。

### `POST /api/enrollments/<id>/offer/decline/`

请求体可为空。只有 `offered` 时成功，返回 200：

```json
{"enrollment": 报名对象, "promoted_enrollment_id": null}
```

状态变 `declined`，`offer_expires_at` 清空，不写账单，释放名额并邀请下一位候补（若存在）。其他状态 409 `not_offered`；不存在 404 `enrollment_not_found`。

### `POST /api/ops/sweep/`

请求体可选：

```json
{"as_of": "2027-01-02T10:00:00+08:00"}
```

`as_of` 省略时使用当前时间。处理所有 `offer_expires_at <= as_of` 的 `offered`：状态变 `expired`，`cancelled_at` 记为 `as_of`，`offer_expires_at` 清空，释放名额并用 `as_of + 24 小时` 作为下一条邀约的到期时间。返回 200：

```json
{"expired_count": 1, "promoted_ids": [14]}
```

`promoted_ids` 按课程编号升序。`as_of` 格式错误时 400 `invalid_request`。重复调用幂等，没有过期邀约时返回 0 和空数组。

## 页面入口

- `GET /`：课程总览。
- `GET /courses/<id>/`：课程详情与报名表单。
- `POST /courses/<id>/enroll/`：表单字段 `member_id`、可选 `coupon_code`；成功后重定向到课程详情。
- `GET /members/<id>/`：学员详情与账单。
- `POST /enrollments/<id>/cancel/`：取消报名；成功后重定向到学员详情。
- `POST /enrollments/<id>/offer/accept/`、`POST /enrollments/<id>/offer/decline/`：处理待确认邀约；成功后重定向到课程详情。

表单错误通过中文消息显示在页面上，不改变既有业务数据。
