# 业务接口与发布契约

`POST /answer` 接收对象。`text` 为查询内容，`context` 包含业务参数，`limit` 限制返回条数。
`session` 与正整数 `turn` 必须一起出现。只有运营角色可以显式回放 `at`。时间为 UTC Unix 秒，区间左闭右开。
请求中的角色字段不参与授权。HTTP 角色由凭证分配，CLI 的 `--role` 由已获本地数据库访问权限的操作员传入。

`GET /healthz` 返回健康状态和当前发布游标。`GET /routes` 列出所有路由。
`POST /answer/batch` 接收最多 30 个无会话请求，返回逐条结果与汇总。
`POST /answer/consult` 处理同一次咨询的多个子问。请求携带 `session` 与正整数 `turn`，可在 `parts` 中为每个子问单独给出 `text` 与覆盖用 `context`（如 `required_sections` 锁定规程分册、`purpose` 区分用途）。各子问独立走授权、时效与检索链路：具备有效依据的子问先签发回执，缺依据的子问返回 `manual-review` 并在 `follow_up` 中列出补问。正式引文只取该子问可查阅的条文，越权命中仅计入 `exclusions`。同一（会话、轮次、子问）的原样重试返回原结果，不重复签发；新一轮补答不覆盖先前轮次已签发的答复。
`POST /answer/inspect` 返回查询归一、来源、许可过滤、召回和排序的统计，需要运营角色。

## 发布与回滚

`POST /publications` 需要 `expected_cursor`、`effective` 和 `patch`。
`records` 用于全量档案，`changes` 接收包含 `action`、`id`、`at` 的记录级事件。`upsert` 另带 `record`。
档案记录需要 `id`、`label`，可带 `begin`、`until`、`updated`、`text`、`tags`、`roles` 与 `meta`。
发布游标单调递增。SQLite 事务并发比较当前游标。冲突返回 409，运营员可查看 `GET /versions` 后重提。
回滚请求提供 `expected_cursor`、`generation`、`effective`。回滚产生新游标，保留中间发布历史。
回执包含游标、来源摘要、原因码、匹配证据和实际业务行动。需要转人工时 `status` 为 `manual-review`。

## 身份与部署

`OPERATOR_KEY` 提供运营密钥。`READER_KEYS` 为 JSON 对象，键是读取密钥，值形如 `{"id":"reader-01","roles":["membership"]}`。
`--sample` 会加载演示角色和固定时钟，供本机操作。服务接收最大 512 KB 的请求体。持久化文件启用 SQLite WAL。
具体的档案字段、查询、变更与业务状态可以查看本工程自带的数据文件。
