# 数据模型与模块边界

## 表结构

```mermaid
erDiagram
    patients ||--o{ encounters : "1:N"
    encounters ||--o{ prescriptions : "1:N"
    encounters ||--o{ tongue_images : "1:N"

    patients {
        int id PK
        text name
        text gender
        text birth_date
        text phone
        text note
        text created_at
    }
    encounters {
        int id PK
        int patient_id FK
        text visit_at
        text chief "主诉"
        text four_dx "JSON: 望闻问切"
        text syndrome "证型"
        text principle "治法"
        text note
        text created_at
    }
    prescriptions {
        int id PK
        int encounter_id FK
        text formula_name
        text herbs "JSON: [{name,grams}]"
        text dose_note
        text warnings "JSON: 告警快照"
        int acknowledged "0/1 留痕放行"
        text created_at
    }
    tongue_images {
        int id PK
        int encounter_id FK
        text filename
        text features "JSON: 判读结果"
        text created_at
    }
```

另有三个只读参考表：`herbs`（中药）、`formulas`（方剂）、`knowledge`（古籍条文），
由 `app/domain/seed.py` 在首次启动时导入。

## 为什么四诊用 JSON 列而不是四个文本列

四诊内容未来会扩展（例如望诊要拆出「舌象」「面色」「形态」），
用 JSON 可以让结构演进不影响表结构迁移；同时 SQLite 的 `json_extract`
足以支撑统计查询。若将来需要按四诊子字段做重查询，再拆成独立表。

## 模块边界

```
web/          纯静态，只通过 /api 与后端通信，不信任任何前端校验
   ↓ HTTP
app/api.py    参数校验（Pydantic）+ 事务边界 + 错误码
   ↓ 纯函数调用
app/domain/   业务规则，无框架依赖，可单测、可移植
   ↓
app/db.py     SQL 与连接管理
```

**关键约束：`app/domain/` 不 import FastAPI。**
这样配伍禁忌引擎可以被 CLI、批处理、其他服务直接复用，
也让单元测试不需要起 HTTP 服务。

## 配伍校验的调用时机

两处，语义不同：

1. `POST /api/prescriptions/check`：**不落库**，前端边加药边调，做实时提示。
   允许"存在告警但尚未处理"的中间态。
2. `POST /api/prescriptions`：**落库前**强制校验，`block` 级直接 409。
   只有显式 `acknowledge_warnings=true` 才放行，且告警以快照形式存入
   `prescriptions.warnings`——规则日后若调整，历史处方仍能还原当时的判断依据。

## 错误约定

| 状态码 | 含义 |
|---|---|
| 400 | 参数格式错误（Pydantic 自动返回） |
| 404 | 患者/就诊不存在 |
| 409 | 处方存在阻断级配伍禁忌，`detail.warnings` 携带完整告警 |
| 415 | 上传文件类型不支持 |
