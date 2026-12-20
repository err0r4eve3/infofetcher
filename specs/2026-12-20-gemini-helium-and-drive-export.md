# LLM 切到 Gemini Helium，事件全集每日上传 Drive

状态：已确认　日期：2026-12-20　时间预算：1 个会话

## 问题

评审和简报去重从 12-13 起被 CPA 拒绝（HTTP 400，json_schema 的 maxItems 不受支持），24 小时内 833 条失败，事件全集只剩原文摘录。Gemini agent 访问不了 infofetcher.error.moe，用户要求改成每天把事件全集放进 Google Drive。用户原话：“llm接入aistudio的gemini helium吧 限制使用额度”“用rclone”。

## 目标

1. LLM_* 调用改走 AI Studio 的 OpenAI 兼容端点，模型 `gemini-helium`，思考强度 low。
2. LLM_* 调用按 UTC 自然日计费：超出 `LLM_DAILY_BUDGET_USD` 后当天不再请求，第二天自动恢复，重启也保留已用额度。
3. OVH 每天导出前 24 小时的全部事件（Markdown），用 rclone 上传到 Drive 的 Infofetcher 文件夹。

## 非目标

- 翻译（TRANSLATION_*）保持 CPA。
- 用 Drive API 自写客户端、Apps Script，以及新增公开的全部事件接口。

## 约束与必须保持的契约

- 单价按 Google 公布的价格：输入 $1.50/M，输出 $7.50/M。思考 token 按输出计（total − prompt）。
- 密钥只放 `.env.homeserver`，经 stdin 传入，不进仓库和日志。
- rclone 授权范围 `drive.file`。

## 关键决策

| 决策 | 理由 | 否决的方案与排除理由 |
|---|---|---|
| 额度计数写入 /app/data 的 JSON 文件 | post_chat 拿不到数据库连接；数据卷已持久化 | 只存内存：重启后清零，崩溃循环会绕过上限 |
| 额度用完返回 RateLimited，评审本轮停下、不记失败 | 不消耗 3 次重试名额，第二天自动续上 | 记为失败：3 次后事件永久放弃 |
| 默认每日 $5 | 估计全量评审约 $12/天（推断，见回复），先压住 | 不限额：违背用户要求 |

## 验收标准

1. 部署后 30 分钟内出现 `gemini-helium` 的成功评审（event_assessments status=done 新增）。验证：生产库查询。
2. 预算设为极小值时，下一次调用返回“今日额度已用完”，评审不新增 failed 行。验证：单元测试 + 生产日志。
3. 手动触发一次导出任务，Drive 的 Infofetcher 文件夹出现当天文件，Gemini 能读。验证：rclone lsl + Drive 页面。
4. systemd timer 已安装，每天北京时间 07:40 运行（早于 Gemini 的 08:00 总结）。验证：systemctl list-timers 与次日文件。

## 待决定

- 每日额度默认 $5，用户可改 `LLM_DAILY_BUDGET_USD`。
