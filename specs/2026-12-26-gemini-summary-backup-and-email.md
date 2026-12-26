# Gemini 每日总结写回 Drive、OVH 长期备份与邮件抄送

状态：实现中　日期：2026-12-26　时间预算：1 个会话

## 问题

Gemini 定时任务「Infofetcher 每日总结」目前只把总结发在对话流里，未写回 Google Drive，也缺少服务端长期备份和邮件抄送（`twobirdsfly2026@outlook.com`）。已核实 Drive「Infofetcher 每日事件」仅含原始事件导出，无总结文件。

## 目标

1. Gemini「Infofetcher 每日总结」每次总结后将含原文链接的总结写入 Google Drive「Infofetcher 每日总结」文件夹（按日命名，如 `infofetcher-summary-2026-12-26`）。
2. OVH 定时从 Drive 拉取新总结，转为保留超链接的 Markdown 长期备份到 `/var/lib/infofetcher-daily-summaries/`（不随 14 天原始事件轮换删除）。
3. OVH 首次同步到当天有效总结后，经 `noreply@error.moe` 发信给 `errorsliveforever@gmail.com` 并抄送 `twobirdsfly2026@outlook.com`，同一日期最多发送 1 次。

## 非目标

- 修改 `export_events.sql` 或 `render_events.py` 的事件导出逻辑。
- 给 2026-12-25 及更早的历史补档总结补发邮件。

## 约束与必须保持的契约

- `infofetcher-daily-events.timer`（UTC 23:40 导出当日 `infofetcher-events-*.md` 到「Infofetcher 每日事件」）保持不变（读自 `scripts/daily-events-drive/run.sh`）。
- SMTP 凭据与 rclone 令牌只存服务器 `0600` root 文件（`/etc/infofetcher-daily-summary.env`、`/root/.config/rclone/rclone.conf`），不进仓库、日志或命令行参数。

## 关键决策

| 决策 | 理由 | 否决的方案与排除理由 |
|---|---|---|
| Gemini 写回 Drive，OVH 拉取备份并发信 | Gemini Agent 发外部邮件需人工确认，无法无人值守 | Gemini 直接发 Gmail：无人值守定时任务会被确认门拦截 |
| OVH 每 20 分钟轮询并用 `sending/sent` 状态文件去重 | Gemini 定时触发时间有浮动，状态占位防止异常重试重复发信 | 固定单次定时：Gemini 晚跑会漏发；无 `sending` 占位：超时重跑会重发 |
| Google 文档按 HTML 导出并解包跳转链接转 Markdown | OVH 的 rclone 1.60 不支持原生 md 导出，txt 导出会丢超链接 | `txt` 导出：丢失全部报道原文链接 |

## 设计矩阵

| 目标 \ 设计参数 | P1 Drive 总结目录与 Gemini 写回约定 | P2 sync_summaries.py 拉取转存与状态表 | P3 SMTP 发信抄送与 systemd timer |
|---|---|---|---|
| 1 Gemini 写回总结到 Drive | X | | |
| 2 OVH 拉取并长期备份 Markdown | X | X | |
| 3 首次同步后发信抄送且幂等 | X | X | X |

## 验收标准

1. 当 Gemini 执行每日总结时，系统在 Google Drive「Infofetcher 每日总结」写入含报道链接的当日 `infofetcher-summary-2026-12-26` 等文档。验证：`gdrive readonly ls` 与导出文本检查。
2. 当 Drive 出现新日期有效总结（不含占位符且正文 ≥200 字）时，系统导出 `/var/lib/infofetcher-daily-summaries/infofetcher-summary-2026-12-26.md` 等按日文件并保留超链接。验证：OVH 文件字数与 Markdown 链接检查。
3. 当新日期总结首次同步完成时，系统发信至 `errorsliveforever@gmail.com` 并抄送 `twobirdsfly2026@outlook.com`，再次运行不重发。验证：`ovh-ksle6-bhs-emby` 上 Stalwart 投递日志双域 `250` 确认，以及二次运行日志 `emailed=0`。

## 里程碑

| M | 内容 | 验收 |
|---|---|---|
| M0 | 预建 Drive 总结目录与占位文档，实测 Gemini 写回能力与无人值守确认门 | 1 |
| M1 | 实现 `sync_summaries.py`、单测、部署 OVH systemd timer 并实测双域投递与幂等 | 2,3 |

## 待决定

- 历史总结补发策略：已定：历史补档只存备份不发邮件，从 2026-12-26 起发信并抄送
