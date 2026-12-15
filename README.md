# ai-route-bench

[简体中文](README.zh-CN.md)

Compare region codes, redirects and first-byte latency through a local proxy.
For workflows using Claude, Antigravity and ChatGPT, check which endpoints the
proxy reaches. Google AI API and Gemini are separate network checks. Neither
tests a signed-in Antigravity session.

## Why run it?

A fast download can coincide with a slow first byte or a different region on
each connection. Run the same command during and outside peak hours, using a
new filename each time. Compare success counts before comparing latency.

## Quick start

Use Python 3.9+ and an existing local HTTP CONNECT or SOCKS5 proxy.
Replace the port below. No packages or credentials are needed.

```sh
python3 bench/ai_route_bench.py --proxy http://localhost:7890 --rounds 5 --out report.json
python3 -m json.tool report.json
```

For SOCKS use `socks5h://localhost:1080`. Both SOCKS schemes send the target
hostname to the proxy. Only loopback proxies are accepted. The tool never
falls back to a direct connection or overwrites an existing file.

Illustrative excerpt for two rounds, with synthetic timings.

| Endpoint | HTTP | Region | Region support | HTTP reach | TLS p50/p95 ms | TTFB p50/p95 ms |
|---|---|---|---|---|---|---|
| Claude | 200,200 | HK | unsupported / 地区不受支持 | 100.0% | 43 / 52 | 139 / 172 |
| Gemini | 200,503 | HK (inferred) | listed | 50.0% | 57 / 57 | 188 / 188 |

## Method and limits

Each round opens four fresh connections in sequence. The socket timeout is
eight seconds per operation. Redirects are never followed.

| Request | HTTP reach criterion |
|---|---|
| GET https://claude.ai/cdn-cgi/trace | 200 and one recognized uppercase two-letter region code (loc) in a body of at most 8 KiB |
| HEAD https://generativelanguage.googleapis.com/ | 2xx or 3xx without a flagged redirect, or 404 at the API root |
| HEAD https://gemini.google.com/ | Same as above except 404 fails |
| GET https://chatgpt.com/cdn-cgi/trace | Same trace criterion as Claude |

A 3xx Location containing `unsupported`, `unavailable-in-region` or
`not-available-in` triggers a flag. This heuristic can miss or misclassify
redirects. A 404 at the API root only confirms an HTTP response.
Gemini can return 200 even where restricted. HTTP reach and region support
are separate. Neither confirms account access.

Official lists checked on 2026-12-14. Consult the current policies before use.

[Claude](https://www.anthropic.com/legal/supported-regions) · [ChatGPT](https://help.openai.com/en/articles/7947663-chatgpt-supported-countries) · [Gemini](https://support.google.com/gemini/answer/13575153?hl=en) · [Gemini API](https://ai.google.dev/gemini-api/docs/available-regions)

Claude and ChatGPT each use their own trace. Claude includes territories of
listed countries. Both Google checks use an inferred region only when the
two traces agree in that round. Split routing can invalidate this inference.
`listed` means on the list, `unsupported` means outside it, and `unknown`
covers missing evidence or conditional access. Gemini web in mainland China
requires Workspace. Claude and ChatGPT have exceptions within Ukraine.
Distinct regions and matching verdicts appear in order of first observation.

`consistent` is true when both traces agree across every round, false on any
conflict and null when evidence is incomplete with no observed conflict.

Choose 1–20 rounds (default 5). Success rate uses all attempts. TLS measures
the handshake. TTFB runs from proxy connection start to the first response byte.
Nearest-rank percentiles use successes only. Empty samples give null.
Below 20 successes p95 is the maximum. Repeat at comparable times for trends.
No IP, proxy address, headers or raw bodies appear in reports. Hosts still see
the exit address. These checks cannot predict account restrictions, payment
or registration checks, shared use risk or long-session stability.

## Split routing

[Rules](rules/) include 26 entries checked on 2026-12-06 for
ChatGPT / OpenAI, Claude, Google AI, Cursor, GitHub Copilot, Perplexity, Grok.
Antigravity is excluded. Google hosts and `copilot.github.com` use exact matches.
Merge the Clash/Mihomo snippet manually into `rules`. It has no provider `payload`.
Place Clash/Mihomo and Shadowrocket entries before the catch-all rule.
Put the sing-box/Karing object early in `route.rules`. Replace `AI` with an
existing group or outbound. Keep the default route for everyday traffic.

Run offline tests with `python3 -m unittest discover -s tests -v`.
See [report fields](datasets/README.md).

## Public resources

- [Interactive rule generator](https://dengyue.xyz/tools/ai-rules) (Chinese)
- [Evening-peak measurements](https://dengyue.xyz/measurements) (Chinese)

[MIT License](LICENSE)
