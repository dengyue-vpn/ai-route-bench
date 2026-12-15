# Report format / 报告格式

[schema.json](schema.json) describes one run. Each endpoint has a success
count, a fraction from zero to one, TLS and TTFB percentiles in milliseconds,
and samples in round order. A null status means no usable response.
Repeat the command in the main README with the same settings and a fresh
output path. Compare similar time windows. No measured dataset is bundled.

每份报告记录一次运行。各端点列出成功次数、成功比例（0 至 1）、TLS 与 TTFB
百分位（毫秒）和按轮次排列的样本。状态码为空表示未取得可用响应。
按主文档命令使用相同设置，换新文件名复测。请比较相近时段。此处未附实测数据。

`retrieved_on` dates the policy snapshot. `ok`, `successes` and `success_rate`
measure HTTP reach only. `loc` is observed. `region_code` is checked against
the product list. `region_basis` is trace, inferred or null. `supported` is
true for listed regions, false for unsupported regions and null for unknown
or conditional cases. GET samples leave `unsupported_redirect` null.

`retrieved_on` 为清单日期。成功次数和比例只统计 HTTP 可达。
`loc` 仅存实测值，`region_code` 为核对清单的地区码，`region_basis` 标明实测、推断或未知。
`supported` 为 true 表示列入清单，false 表示地区不受支持，null 表示未知或附条件。
GET 样本的 `unsupported_redirect` 为空。
