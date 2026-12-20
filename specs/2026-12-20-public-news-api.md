# 公开只读新闻接口（给 Agent 做总结）

状态：实现中　日期：2026-12-20　时间预算：1 个会话

## 问题

外部 Agent 想拿本站筛选后的新闻做总结，现有接口都要登录会话或 Bearer 令牌（`/api/v2/brief/now` 用会话，`/mcp` 用 `MCP_API_TOKEN`，`/api/v2/intel/*` 用 `INTEL_API_TOKEN`）。用户要求：开放一个只读接口，免鉴权，但必须限流。

## 目标

1. 免鉴权的 `GET /api/public/v1/*` 只读接口：当前简报事件、某天日报 Markdown、站内检索，外加一个自描述索引页。
2. 每个客户端 IP 限流，另有全站总量上限；超限返回 429 和 `Retry-After`。
3. 返回内容只含公开字段：标题、摘要、为什么重要、来源名、原文链接、时间；去掉个人关注、反馈、已读、收藏等私有字段。

## 非目标

- 返回文章全文（只给摘录和原文链接，避免转载全文）。
- 写接口、触发 LLM 的接口（摘要生成、翻译、OSINT 检索、judge）。
- API Key 分级配额、按用户计量、持久化限流计数（进程内存够用，重启清零可接受）。
- 改 Cloudflare Worker 或 nginx。

## 约束与必须保持的契约

- 现有 `/api/v2/*`、`/mcp`、`/feeds/brief.xml` 的鉴权和响应格式不变（读自 world.rs、mcp.rs、editorial.rs）。
- 生产链路：客户端 → Cloudflare（infofetcher.error.moe Worker 或 error.moe）→ nginx → api:18181。2026-12-20 抓包实测：`CF-Connecting-IP` 为真实客户端 IP，`X-Real-IP` 是 Cloudflare 边缘 IP。
- `build_brief` 要扫描候选事件并打分，重复调用会压数据库；公开接口必须缓存结果。
- origin 仓库公开，代码里不能出现密钥。

## 关键决策

| 决策 | 理由 | 否决的方案与排除理由 |
|---|---|---|
| `X-Real-IP` 在 Cloudflare 网段时取 `CF-Connecting-IP`，否则取 `X-Real-IP`；IPv6 按 /64 | 实测两条入口都经过 Cloudflare | 只用 `X-Real-IP`：全部客户端会落到少数边缘 IP 的桶里 |
| 每 IP 30 次/分钟（检索 10 次）+ 全站 300 次/分钟，滑动窗口；被每 IP 额度拒绝的请求不计入全站 | 直连源站可伪造 `CF-Connecting-IP`，全站上限兜底保护数据库 | 只做每 IP：伪造头可绕过 |
| 简报 hours 取 6/12/24/48/72 档，每档按最大条数缓存 60 秒，同档并发只算一次 | 按 (hours, limit) 做键可轮换参数绕过缓存 | 每次现算：一次 `build_brief` 有数据库全扫 |
| 环境变量 `PUBLIC_API_ENABLED`（默认 true）关停 | 出问题时改 env 重启即可下线，不用重建镜像 | 只靠回滚镜像：恢复慢 |
| 新建模块 `public_api.rs`，复用 `world::build_brief`、`edition`、`search_article_items` | 和 MCP 同一套数据源，口径一致 | 复制 SQL：两份逻辑会漂移 |

## 验收标准

1. 当匿名请求 `GET /api/public/v1/brief` 时，系统返回 200 和事件列表，每条含 title、what_happened、why_it_matters、sources、url、published_at。验证：公网 curl `https://infofetcher.error.moe/api/public/v1/brief`。
2. 当响应序列化时，系统不输出 watch_ids、watch_names、feedback、is_read、is_favorite 字段，文本和日报 Markdown 里的“命中关注「…」”片段被删掉。验证：单元测试 + 公网响应 grep“watch”“命中关注”。
3. 当同一 IP 一分钟内第 31 次请求（检索第 11 次）时，系统返回 429 并带 `Retry-After`。验证：单元测试 + 公网连续 31 次 curl。
4. 当全站一分钟内总请求超过 300 次时，系统对新请求返回 429。验证：单元测试。
5. 当请求 `GET /api/public/v1/edition` 不带日期时，系统返回最新日报 Markdown；带 `date=2026-12-19` 这类日期时返回当天，没有时返回 404。验证：公网 curl。
6. 当请求 `GET /api/public/v1/search?q=伊朗` 时，系统返回最多 limit 条文章（标题、来源、摘录、链接、时间）；q 为空或超过 200 字时返回 400。验证：公网 curl。
7. 当 `PUBLIC_API_ENABLED=false` 时，系统对 `/api/public/v1/*` 返回 404。验证：单元测试。
8. 当登录态接口被匿名请求时，系统仍返回 401。验证：公网 curl `/api/v2/brief/now`。

## 待决定

- 限流数值：每 IP 30 次/分钟、全站 300 次/分钟（按默认值执行）。
- 是否开 CORS `*` 方便浏览器端 Agent：开，只对 GET（按默认值执行）。
