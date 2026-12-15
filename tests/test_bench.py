import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))
import ai_route_bench as bench

PROXY = "http://localhost:7890"


def response(status=200, body=b"", location=""):
    return (f"HTTP/1.1 {status} Test\r\nLocation: {location}\r\n"
            f"Content-Length: {len(body)}\r\n\r\n").encode() + body


def trace(code):
    return response(body=b"ip=PRIVATE\nloc=" + code + b"\n")


def stream(raw):
    return io.BufferedReader(io.BytesIO(raw))


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        for key in ("create_connection", "getaddrinfo"):
            guard = patch.object(bench.socket, key, side_effect=AssertionError("network"))
            guard.start()
            self.addCleanup(guard.stop)

    def test_cli_parses_wire_responses_without_exposing_raw_data(self):
        replies = [trace(b"JP"), response(404), response(302, location="/unsupported-region?PRIVATE"),
                   trace(b"JP"), trace(b"US"), response(500), response(), response(403)]
        with tempfile.TemporaryDirectory() as folder, patch.object(
            bench.http.client, "HTTPConnection"
        ) as conn, patch.object(bench.ssl, "SSLContext") as tls, contextlib.redirect_stdout(
            io.StringIO()
        ) as output:
            sock = tls.return_value.wrap_socket.return_value.__enter__.return_value
            sock.makefile.side_effect = list(map(stream, replies))
            path = Path(folder) / "report.json"
            bench.main(["--proxy", PROXY, "--rounds", "2", "--out", str(path)])
            raw = path.read_text()
            report = json.loads(raw)
            self.assertEqual(conn.return_value.connect.call_count, 8)
            self.assertEqual(conn.call_args.args, bench.parse_proxy(PROXY)[1:])
            self.assertEqual(conn.return_value.set_tunnel.call_args_list[0].args, ("claude.ai", 443))
            self.assertEqual(sock.sendall.call_count, 8)
            self.assertTrue(sock.sendall.call_args_list[1].args[0].startswith(b"HEAD / "))
            self.assertNotIn("PRIVATE", raw + output.getvalue())
            self.assertNotIn("localhost", raw + output.getvalue())
            self.assertNotIn('"ip"', raw)
            self.assertIn("| Claude |", output.getvalue())
            self.assertIs(report["consistent"], False)
            data = report["endpoints"]
            self.assertTrue(data["Claude"]["samples"][0]["supported"])
            self.assertEqual(data["Google AI API"]["success_rate"], 0.5)
            self.assertTrue(data["Gemini"]["samples"][0]["unsupported_redirect"])
            self.assertEqual(data["ChatGPT"]["samples"][1]["status"], 403)

    def test_socks_uses_destination_name_and_rejects_failed_handshake(self):
        sock = MagicMock()
        sock.makefile.return_value = stream(bytes([5, 0, 5, 0, 0, 1]) + bytes(6))
        bench.socks_connect(sock, "claude.ai")
        self.assertIn(b"claude.ai", sock.sendall.call_args.args[0])
        for raw in (b"", bytes([5, 2]), bytes([5, 0, 5, 1, 0, 1])):
            sock.makefile.return_value = stream(raw)
            with self.assertRaises(OSError):
                bench.socks_connect(sock, "claude.ai")

    def test_proxy_failure_never_falls_back(self):
        for scheme in ("socks5", "socks5h", "http"):
            proxy = bench.parse_proxy(f"{scheme}://localhost:1080")
            with patch.object(bench.socket, "create_connection", side_effect=OSError("PRIVATE")) as dial:
                report = bench.run(proxy, 1)
                self.assertEqual(dial.call_count, 4)
                for call in dial.call_args_list:
                    self.assertEqual(call.args[0], proxy[1:])
                self.assertNotIn("PRIVATE", json.dumps(report))
                self.assertIsNone(report["consistent"])
                self.assertIsNone(report["endpoints"]["Claude"]["ttfb_ms"]["p95"])

    def test_missing_and_malformed_regions(self):
        for code in (b"", b"XX", b"ZZ", b"JP\nloc=US", b"PRIVATE"):
            with bench.http.client.HTTPResponse(bench.TimedReader(
                    MagicMock(makefile=lambda mode: stream(trace(code))))) as reply:
                reply.begin()
                self.assertFalse(bench.inspect_response(bench.TARGETS[0], reply)["ok"])

    def test_complete_and_incomplete_consistency(self):
        def sample(loc):
            return dict(loc=loc, ok=True, tls_ms=1, ttfb_ms=2)
        for last, expected in (("JP", True), (None, None)):
            rows = [sample("JP"), sample(None), sample(None), sample(last)]
            with patch.object(bench, "measure", side_effect=rows):
                self.assertIs(bench.run(None, 1)["consistent"], expected)

    def test_hong_kong_http_reach_does_not_imply_region_support(self):
        replies = [trace(b"HK"), response(404), response(), trace(b"HK")]
        with patch.object(bench, "tunnel"), patch.object(bench.ssl, "SSLContext") as tls:
            sock = tls.return_value.wrap_socket.return_value.__enter__.return_value
            sock.makefile.side_effect = list(map(stream, replies))
            report = bench.run(None, 1)
        self.assertEqual(report["retrieved_on"], "2026-12-14")
        self.assertTrue(report["consistent"])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            bench.display(report)
        table = output.getvalue()
        self.assertIn("HTTP reach", table)
        self.assertNotIn("| OK |", table)
        for name, result in report["endpoints"].items():
            row = result["samples"][0]
            self.assertTrue(row["ok"])
            self.assertEqual(row["region_code"], "HK")
            self.assertIs(row["supported"], name == "Gemini")
            line = next(line for line in table.splitlines() if line.startswith(f"| {name} |"))
            self.assertIn("listed" if name == "Gemini" else "地区不受支持", line)
            if name in ("Gemini", "Google AI API"):
                self.assertIsNone(row["loc"])
                self.assertIn("inferred", line)
            else:
                self.assertIsNone(row["unsupported_redirect"])

    def test_google_ai_api_supports_aland_islands(self):
        results = {"Claude": [{"loc": "AX"}], "ChatGPT": [{"loc": "AX"}],
                   "Google AI API": [{"loc": None}]}
        bench.classify_round(results)
        self.assertIs(results["Google AI API"][0]["supported"], True)

    def test_inference_requires_two_agreeing_traces_in_same_round(self):
        codes = [("JP", "JP"), ("JP", "HK"), ("US", None), ("CN", "CN"), ("UA", "UA")]
        rows = [dict(loc=loc, ok=True, tls_ms=1, ttfb_ms=2)
                for a, b in codes for loc in (a, None, None, b)]
        with patch.object(bench, "measure", side_effect=rows):
            data = bench.run(None, len(codes))["endpoints"]
        self.assertEqual([r["supported"] for r in data["Gemini"]["samples"]],
                         [True, None, None, None, True])
        self.assertEqual([r["supported"] for r in data["Google AI API"]["samples"]],
                         [True, None, None, False, True])
        for name in ("Claude", "ChatGPT"):
            self.assertIsNone(data[name]["samples"][-1]["supported"])

    def test_interrupted_run_leaves_no_report(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            for error, expected in ((KeyboardInterrupt, KeyboardInterrupt), (OSError, SystemExit)):
                with patch.object(bench, "run", side_effect=error), self.assertRaises(
                    expected
                ), contextlib.redirect_stderr(io.StringIO()):
                    bench.main(["--proxy", PROXY, "--out", str(path)])
                self.assertFalse(path.exists())

    def test_nearest_rank_excludes_failures(self):
        rows = [dict(ok=i <= 20, tls_ms=i, ttfb_ms=i * 2) for i in range(1, 22)]
        self.assertEqual(bench.summarize(rows)["ttfb_ms"], {"p50": 20, "p95": 38})

    def test_local_only_and_no_overwrite(self):
        for value in ("direct", "http://example.org:8080", "http://@localhost:80",
                      "http://localhost:80/path", "https://localhost:80", "http://localhost"):
            with self.assertRaises(argparse.ArgumentTypeError):
                bench.parse_proxy(value)
        with contextlib.redirect_stderr(io.StringIO()), patch.object(bench, "run") as run:
            for count in ("0", "21", "1"):
                with self.assertRaises(SystemExit):
                    bench.main(["--proxy", PROXY, "--rounds", count, "--out", __file__])
            run.assert_not_called()

    def test_first_byte_includes_tunnel_and_handshake(self):
        context = MagicMock()
        secure = context.wrap_socket.return_value.__enter__.return_value
        secure.makefile.return_value = stream(trace(b"JP"))
        with patch.object(bench, "tunnel"), patch.object(
            bench, "perf_counter", side_effect=[0, 0.1, 0.15, 0.25]
        ):
            row = bench.measure(None, bench.TARGETS[0], context)
        self.assertEqual(row["tls_ms"], 50)
        self.assertEqual(row["ttfb_ms"], 250)
        self.assertEqual(context.wrap_socket.call_args.kwargs["server_hostname"], "claude.ai")

    def test_rule_sets_match(self):
        rules = ROOT / "rules"
        obj = json.loads((rules / "sing-box/ai-domains.json").read_text())
        expected = {f"DOMAIN,{d},AI" for d in obj["domain"]}
        expected.update(f"DOMAIN-SUFFIX,{d},AI" for d in obj["domain_suffix"])
        self.assertEqual(len(expected), 26)
        self.assertEqual(len(obj["domain"]) + len(obj["domain_suffix"]), 26)
        video = {"tiktok.com", "tiktokv.com", "tiktokcdn.com", "tiktokcdn-us.com",
                 "byteoversea.com", "ibytedtos.com", "muscdn.com", "musical.ly"}
        self.assertTrue(video.isdisjoint(obj["domain"] + obj["domain_suffix"]))
        for name in ("clash/ai-domains.yaml", "shadowrocket/ai-domains.conf"):
            lines = (rules / name).read_text().splitlines()
            self.assertCountEqual([s.lstrip(" -") for s in lines if "DOMAIN" in s], expected)
