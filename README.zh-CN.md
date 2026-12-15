# ai-route-bench

[English](README.md)

通过本地代理比较地区识别、重定向和首字节延迟。
使用 Claude、Antigravity、ChatGPT 时，可先检查相关网络端点。
Google AI API 和 Gemini 分别检测，均无法验证 Antigravity 登录后的实际体验。

## 为什么测

下载很快，首字节仍可能很慢，每次连接识别到的地区也可能不同。
在晚高峰和平峰各跑一次，每次换用新文件名。先比较成功次数，再比较延迟。

## 快速开始

需要 Python 3.9 及以上版本和已运行的本地 HTTP CONNECT 或 SOCKS5 代理。
将示例端口换成本地代理端口。无需安装第三方包，无需凭据。

```sh
python3 bench/ai_route_bench.py --proxy http://localhost:7890 --rounds 5 --out report.json
python3 -m json.tool report.json
```

SOCKS 示例用 `socks5h://localhost:1080`。两种 SOCKS 写法均由代理解析目标域名。
仅接受本机回环地址。代理失败时不会直连，已有报告不会被覆盖。

以下为两轮虚构数据节选。

| Endpoint | HTTP | Region | Region support | HTTP reach | TLS p50/p95 ms | TTFB p50/p95 ms |
|---|---|---|---|---|---|---|
| Claude | 200,200 | HK | unsupported / 地区不受支持 | 100.0% | 43 / 52 | 139 / 172 |
| Gemini | 200,503 | HK (inferred) | listed | 50.0% | 57 / 57 | 188 / 188 |

## 方法与局限

每轮依次建立四次新连接。单次套接字操作超时为 8 秒。只检查重定向响应，不跟随跳转。

| 请求 | HTTP 可达条件 |
|---|---|
| GET https://claude.ai/cdn-cgi/trace | 状态码 200，正文不超过 8 KiB，且只有一个可识别的两位大写地区码 loc |
| HEAD https://generativelanguage.googleapis.com/ | 2xx 或未触发地区提示的 3xx，根路径 404 也计为可达 |
| HEAD https://gemini.google.com/ | 同上，404 计为失败 |
| GET https://chatgpt.com/cdn-cgi/trace | 与 Claude 相同 |

3xx 跳转地址含 `unsupported`、`unavailable-in-region` 或 `not-available-in` 时标记地区提示，可能误判或漏判。
接口根路径返回 404 只能证明收到 HTTP 响应。
Gemini 返回 200 也可能受地区限制。HTTP 可达率与地区支持分列，均无法证明账号可用。

按 2026-12-14 的官方清单分别核对，最新范围以各平台公告为准。

[Claude](https://www.anthropic.com/legal/supported-regions) · [ChatGPT](https://help.openai.com/en/articles/7947663-chatgpt-supported-countries) · [Gemini](https://support.google.com/gemini/answer/13575153?hl=en) · [Gemini API](https://ai.google.dev/gemini-api/docs/available-regions)

Claude 和 ChatGPT 各用自身返回的地区码。Claude 含所列国家的属地。
Google 两项仅在同轮两个地区码齐全且相同时推断地区，标为 `inferred`。分流可能使推断失准。
`listed` 表示列入清单，`unsupported` 表示地区不受支持，`unknown` 表示证据不足或附条件。
Gemini 网页版在中国大陆仅限 Workspace，Claude 和 ChatGPT 对乌克兰部分地区有限制。
多轮结果按首次出现顺序列出不同地区及对应判定。

两处地区码每轮齐全且全部一致时，`consistent` 为 true。出现冲突为 false，缺失且未见冲突为 null。

可测 1 至 20 轮，默认 5 轮。成功率按全部尝试计算。
TLS 只计握手耗时，TTFB 从连接代理开始计至收到首字节。
百分位只取成功样本，按升序取对应排名，向上取整。无成功样本时为 null。
不足 20 个成功样本时，p95 等于最大值。观察趋势请在相同时段重复测试。

报告不含 IP、代理地址、响应头或原始正文。目标站点仍能看到出口地址。
检测仅反映网络连通、地区识别和延迟变化，无法验证长连接稳定性。
账号限制还受注册资料、付款方式和共享使用等因素影响，检测通过不保证账号不会受限。

## 分流规则

[规则片段](rules/)含 2026-12-06 核对的 26 条规则，覆盖 ChatGPT / OpenAI、Claude、Google AI、Cursor、GitHub Copilot、Perplexity、Grok，不含 Antigravity。
Google 主机和 `copilot.github.com` 仅精确匹配。
Clash/Mihomo 片段需手工合并到 `rules`，不可作为 `payload` 规则集导入。
Clash/Mihomo 和 Shadowrocket 条目放在兜底规则之前，sing-box/Karing 对象放在 `route.rules` 前部。
将 `AI` 换为已有策略组或出站名。日常访问保留默认路线。

离线测试用 `python3 -m unittest discover -s tests -v`。另见[报告字段](datasets/README.md)。

## 公开资源

- [在线生成分流规则](https://dengyue.xyz/tools/ai-rules)
- [晚高峰测量](https://dengyue.xyz/measurements)

[MIT 许可证](LICENSE)
