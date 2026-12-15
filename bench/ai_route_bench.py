"""Public HTTPS timing through an explicit local proxy. Python 3.9+."""
import argparse
from contextlib import contextmanager
import http.client
import ipaddress
import json
import math
from pathlib import Path
import re
import socket
import ssl
from time import perf_counter
from urllib.parse import urlsplit

CONFIG = json.loads(Path(__file__).with_name("endpoints.json").read_text("utf-8"))
TARGETS = CONFIG["targets"]
LISTS = CONFIG["region_lists"]
KNOWN_CODES = set(CONFIG["unlisted_everywhere"]).union(*(item["codes"] for item in LISTS.values()))
TIMEOUT = 8


def parse_proxy(value):
    try:
        url = urlsplit(value)
        host = url.hostname
        if host == "localhost":
            # Use the IPv4 loopback without consulting the system resolver.
            host = str(ipaddress.IPv4Address(bytes((127, 0, 0, 1))))
        if (url.scheme in ("http", "socks5", "socks5h") and url.port
                and ipaddress.ip_address(host).is_loopback and url.username is None
                and url.path in ("", "/") and not url.query and not url.fragment):
            return url.scheme, host, url.port
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Use a local HTTP or SOCKS5 proxy with port and no credentials / 请指定无认证的本地 HTTP 或 SOCKS5 代理和端口")


def read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise OSError("short reply")
        data.extend(chunk)
    return bytes(data)


def socks_connect(sock, host):
    with sock.makefile("rb", buffering=0) as stream:
        sock.sendall(b"\x05\x01\x00")
        if read_exact(stream, 2) != b"\x05\x00":
            raise OSError("unsupported method")
        name = host.encode("ascii")
        sock.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + b"\x01\xbb")
        reply = read_exact(stream, 4)
        if reply[:3] != b"\x05\x00\x00":
            raise OSError("connect failed")
        size = {1: 4, 4: 16}.get(reply[3])
        if reply[3] == 3:
            size = read_exact(stream, 1)[0]
        if not size:
            raise OSError("invalid address")
        read_exact(stream, size + 2)


@contextmanager
def tunnel(proxy, host):
    scheme, address, port = proxy
    if scheme == "http":
        conn = http.client.HTTPConnection(address, port, timeout=TIMEOUT)
        try:
            conn.set_tunnel(host, 443)
            conn.connect()
            yield conn.sock
        finally:
            conn.close()
    else:
        with socket.create_connection((address, port), TIMEOUT) as sock:
            socks_connect(sock, host)
            yield sock


class TimedReader:
    """Peek on the same buffered stream HTTPResponse will consume."""

    def __init__(self, sock):
        self.sock = sock

    def makefile(self, mode):
        stream = self.sock.makefile(mode)
        try:
            if not stream.peek(1):
                raise OSError("empty response")
            self.first_byte = perf_counter()
            return stream
        except OSError:
            stream.close()
            raise


def inspect_response(target, response):
    status = response.status
    region = None
    redirect = None
    if target["method"] == "GET":
        if status == 200:
            body = response.read(8193)
            matches = re.findall(rb"(?m)^loc=([A-Z]{2})\r?$", body)
            if len(body) <= 8192 and len(matches) == 1 and matches[0].decode("ascii") in KNOWN_CODES:
                region = matches[0].decode("ascii")
        ok = region is not None
    else:
        location = response.getheader("Location", "").lower()
        redirect = 300 <= status < 400 and any(
            part in location for part in ("unsupported", "unavailable-in-region", "not-available-in")
        )
        ok = (200 <= status < 400 and not redirect) or (
            target["name"] == "Google AI API" and status == 404
        )
    return dict(status=status, loc=region, unsupported_redirect=redirect, ok=ok)


def measure(proxy, target, context):
    url = urlsplit(target["url"])
    host = url.hostname
    path = (url.path or "/") + ("?" + url.query if url.query else "")
    request = (f"{target['method']} {path} HTTP/1.1\r\nHost: {host}\r\n"
               "Connection: close\r\n\r\n").encode("ascii")
    start = perf_counter()
    with tunnel(proxy, host) as sock:
        before_tls = perf_counter()
        with context.wrap_socket(sock, server_hostname=host) as secure:
            tls_ms = (perf_counter() - before_tls) * 1000
            secure.sendall(request)
            reader = TimedReader(secure)
            with http.client.HTTPResponse(reader, method=target["method"]) as response:
                response.begin()
                result = inspect_response(target, response)
            return dict(result, tls_ms=round(tls_ms, 2),
                        ttfb_ms=round((reader.first_byte - start) * 1000, 2))


def percentiles(values):
    ordered = sorted(values)
    return {f"p{p}": ordered[math.ceil(len(ordered) * p / 100) - 1] if ordered else None
            for p in (50, 95)}


def summarize(samples):
    good = [row for row in samples if row["ok"]]
    return dict(successes=len(good), success_rate=round(len(good) / len(samples), 6),
                tls_ms=percentiles(row["tls_ms"] for row in good),
                ttfb_ms=percentiles(row["ttfb_ms"] for row in good), samples=samples)


def classify_round(results):
    # HEAD supplies no region. Only use agreeing traces from this round as a proxy.
    claude = results["Claude"][-1]["loc"]
    shared = claude if claude == results["ChatGPT"][-1]["loc"] else None
    for name, samples in results.items():
        row = samples[-1]
        policy = LISTS[name]
        inferred = name in ("Gemini", "Google AI API")
        code = shared if inferred else row["loc"]
        row["region_basis"] = ("inferred" if inferred else "trace") if code else None
        row["region_code"] = code
        if not code or code in policy["conditional"]:
            row["supported"] = None
        else:
            row["supported"] = code in policy["codes"]


def run(proxy, rounds):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    results = {target["name"]: [] for target in TARGETS}
    regions = []
    for _ in range(rounds):
        for target in TARGETS:
            try:
                row = measure(proxy, target, context)
            except (OSError, http.client.HTTPException, ValueError):
                row = dict(ok=False, status=None, loc=None, unsupported_redirect=None,
                           tls_ms=None, ttfb_ms=None)
            loc = row["loc"]
            if loc:
                regions.append(loc)
            results[target["name"]].append(row)
        classify_round(results)
    consistent = None
    if len(set(regions)) > 1:
        consistent = False
    elif len(regions) == 2 * rounds:
        consistent = True
    return dict(rounds=rounds, consistent=consistent, retrieved_on=CONFIG["retrieved_on"],
                endpoints={name: summarize(rows) for name, rows in results.items()})


def display(report):
    print("| Endpoint | HTTP | Region | Region support | HTTP reach | TLS p50/p95 ms | TTFB p50/p95 ms |")
    print("|---|---|---|---|---|---|---|")
    for name, data in report["endpoints"].items():
        rows = data["samples"]
        statuses = ",".join(str(row["status"] or "-") for row in rows)
        labels = {True: "listed", False: "unsupported / 地区不受支持", None: "unknown"}
        checks = []
        for row in rows:
            code = row["region_code"] or "-"
            if row["region_basis"] == "inferred":
                code += " (inferred)"
            check = (code, labels[row["supported"]])
            if check not in checks:
                checks.append(check)
        regions, support = (", ".join(items) for items in zip(*checks))
        times = [" / ".join("-" if v is None else str(v) for v in data[key].values())
                 for key in ("tls_ms", "ttfb_ms")]
        print(f"| {name} | {statuses} | {regions} | {support} | {data['success_rate']:.1%} | "
              f"{times[0]} | {times[1]} |")
    print("\nTrace consistency =", json.dumps(report["consistent"]))


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--proxy", type=parse_proxy, required=True)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 1 <= args.rounds <= 20:
        parser.error("Rounds must be 1–20 / 轮数须为 1 至 20")
    try:
        if args.out.exists() or args.out.is_symlink():
            parser.error("Output already exists / 报告文件已存在")
        report = run(args.proxy, args.rounds)
        with args.out.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2)
            output.write("\n")
    except OSError:
        parser.error("Check output path and system certificates / 请指定可写的新报告文件，并检查系统证书环境")
    display(report)


if __name__ == "__main__":
    main()
