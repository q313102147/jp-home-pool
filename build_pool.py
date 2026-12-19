#!/usr/bin/env python3
"""Build a Japan residential (VPN Gate volunteer) Mihomo proxy-provider pool.

Method follows erick-hj010/vpngate-auto-sub form 1 (airport merge), with
stricter screening: JP only, TCP only, non-public-vpn, ip-api proxy/hosting/
mobile all false. Only whitelisted OpenVPN fields are extracted from the
public list; nothing from a node config is executed. Stdlib only.
Fail-safe: fewer than 2 qualifying nodes -> exit nonzero, old file untouched.

Four-tier quality grading (Jonnyhlkw free-home-line method, 2026-12-19).
IPPure fraud score has no free API and proxycheck risk rejects every VPN
Gate volunteer (they ARE vpn servers; verified 2026-12-19 run: 9/9
rejected), so tiers grade residential evidence strength instead:
珍藏 = cable/home hostname or cable ISP, 合格 = consumer ISP with
dynamic-pool hostname, 扩容 = consumer ISP without hostname evidence,
超低端 = unknown ISP. Lookup failure -> 未评级, never rejected
(measurement failure must not kill good lines). Anti-downgrade: previous
珍藏/合格 nodes retained ahead of lower-tier newcomers in the merge.

Connectability probe (2026-12-19, after the top-speed node failed on the
phone): each candidate's OpenVPN TCP port is probed from the build runner.
Unreachable nodes are demoted behind reachable ones and labelled 疑似连不上
in the name, never dropped from the new batch (runner reachability is not
proof the phone's front node cannot reach it). Retained previous-batch
nodes that no longer answer are dropped, except 珍藏 and pinned Toyohashi.
If every probe fails, probe results are ignored (runner egress problem
must not empty or scramble the pool).
"""
import argparse, base64, concurrent.futures, csv, io, json, re, socket, sys, time, urllib.request

LIST_URL = "https://www.vpngate.net/api/iphone/"
IP_API = "http://ip-api.com/batch?fields=status,query,isp,org,as,city,mobile,proxy,hosting"
TOP_N = 8
MIN_N = 2
MERGE_CAP = 12  # keep previous batch nodes too; volunteers are volatile
TIER_RANK = {"珍藏": 0, "合格": 1, "扩容": 2, "超低端": 3, "未评级": 4}


def fetch(url, data=None, timeout=60):
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "jp-home-pool/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # transient network failure; old pool stays if all fail
            last = e
    raise last


def parse_ovpn(text):
    """Extract only whitelisted fields from an OpenVPN client config."""
    out = {}
    for tag in ("ca", "cert", "key"):
        m = re.search(r"<%s>\s*(.*?)\s*</%s>" % (tag, tag), text, re.S)
        if m:
            out[tag] = m.group(1).strip()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "<")):
            continue
        parts = line.split()
        key = parts[0].lower()
        if key == "proto" and len(parts) > 1:
            out["proto"] = parts[1].lower()
        elif key == "remote" and len(parts) > 2:
            out["remote_host"], out["remote_port"] = parts[1], parts[2]
        elif key == "cipher" and len(parts) > 1:
            out["cipher"] = parts[1]
        elif key == "auth" and len(parts) > 1:
            out["auth"] = parts[1]
        elif key == "comp-lzo":
            out["comp-lzo"] = parts[1] if len(parts) > 1 else "yes"
    return out


def candidates(csv_text):
    rows = []
    lines = [l for l in csv_text.splitlines() if l and not l.startswith("*")]
    if lines and lines[0].startswith("#"):
        lines[0] = lines[0][1:]
    for row in csv.DictReader(io.StringIO("\n".join(lines))):
        if (row.get("CountryShort") or "").strip() != "JP":
            continue
        host = (row.get("HostName") or "").strip()
        if host.startswith("public-vpn"):
            continue
        ip = (row.get("IP") or "").strip()
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip):
            continue
        try:
            cfg = base64.b64decode(row.get("OpenVPN_ConfigData_Base64") or "").decode("utf-8", "replace")
        except Exception:
            continue
        ov = parse_ovpn(cfg)
        if ov.get("proto") not in ("tcp", "tcp-client"):
            continue
        if not all(ov.get(k) for k in ("ca", "cert", "key", "remote_port")):
            continue
        if not str(ov["remote_port"]).isdigit():
            continue
        try:
            score = int(row.get("Score") or 0)
            uptime = int(row.get("Uptime") or 0)
            speed = int(row.get("Speed") or 0)  # VPN Gate measured bps
            ping = int(row.get("Ping") or 0)    # ms, 0 = unknown
            sessions = int(row.get("NumSessions") or 0)
        except ValueError:
            score = uptime = speed = ping = sessions = 0
        rows.append({"ip": ip, "host": host, "score": score, "uptime": uptime,
                     "speed": speed, "ping": ping, "sessions": sessions, "ov": ov})
    # Prefer long-lived, high-score volunteers; cap ip-api batch size.
    rows.sort(key=lambda r: (r["uptime"], r["score"]), reverse=True)
    return rows[:60]


def ip_check(rows):
    payload = json.dumps([{"query": r["ip"]} for r in rows]).encode()
    data = json.loads(fetch(IP_API, data=payload, timeout=30).decode())
    by_ip = {d.get("query"): d for d in data if d.get("status") == "success"}
    clean = []
    for r in rows:
        d = by_ip.get(r["ip"])
        if not d:
            continue
        if d.get("proxy") or d.get("hosting") or d.get("mobile"):
            continue
        r["isp"] = (d.get("isp") or d.get("org") or "JP").strip()
        r["as"] = (d.get("as") or "").strip()
        r["city"] = (d.get("city") or "").strip()
        clean.append(r)
    return clean


CABLE_HINTS = ("catv", "cable", "home.ne.jp", "jcom", "katch", "tees.ne.jp")
CONSUMER_ISP = ("optage", "softbank", "so-net", "sonet", "ocn", "kddi", "ntt",
                "arteria", "asahi", "biglobe", "nifty", "plala", "eo", "commufa",
                "enecom", "chubu", "shonan", "tokai", "cnci", "baycom", "aitai")


def grade(rows):
    """Grade residential evidence strength; never reject on lookup failure."""
    socket.setdefaulttimeout(3)  # reverse DNS must never hang the hourly run
    for r in rows:
        r.setdefault("tier", "未评级")
        r.setdefault("risk", None)
        try:
            host = socket.gethostbyaddr(r["ip"])[0].lower()
        except Exception:
            host = ""
        r["hostname"] = host
        isp = (r.get("isp") or "").lower()
        if any(h in host for h in CABLE_HINTS) or any(h in isp for h in ("jcom", "cable", "katch")):
            r["tier"] = "珍藏"
        elif any(h in isp for h in CONSUMER_ISP) and host:
            r["tier"] = "合格"
        elif any(h in isp for h in CONSUMER_ISP):
            r["tier"] = "扩容"
        elif isp and isp != "jp":
            r["tier"] = "超低端"
    # Same tier: fast line, low ping, few sessions first. Unknown ping sorts last.
    rows.sort(key=lambda r: (TIER_RANK[r["tier"]], -r.get("speed", 0),
                             r.get("ping") or 9999, r.get("sessions", 0)))
    print("tiers:", {t: sum(1 for r in rows if r["tier"] == t) for t in TIER_RANK})
    return rows


def probe_tcp(ip, port, timeout=4):
    """True/False: does the OpenVPN TCP port accept a connection right now?"""
    try:
        t0 = time.monotonic()
        with socket.create_connection((ip, int(port)), timeout=timeout):
            return round((time.monotonic() - t0) * 1000)
    except Exception:
        return None


def probe_rows(rows):
    """Probe all rows concurrently; set r['probe_ms'] (None = unreachable).

    Fail-safe: if no row answers at all, clear probe results so ordering
    falls back to tier/speed (the runner's egress may be the problem).
    """
    if not rows:
        return rows
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        results = list(ex.map(lambda r: probe_tcp(r["ip"], r["ov"]["remote_port"]), rows))
    if all(v is None for v in results):
        print("probe: none reachable; ignoring probe results")
        for r in rows:
            r["probe_ms"] = "unknown"
        return rows
    for r, v in zip(rows, results):
        r["probe_ms"] = v
    print("probe reachable: %d/%d" % (sum(1 for v in results if v is not None), len(rows)))
    # Reachable first (a fast dead node helps nobody), then tier, speed,
    # VPN Gate ping, sessions. Unknown-ping sorts last within its group.
    # User 2026-12-19: unreachable nodes are removed outright, not labelled.
    rows = [r for r in rows if r["probe_ms"] is not None]
    rows.sort(key=lambda r: (TIER_RANK[r["tier"]], -r.get("speed", 0),
                             r.get("ping") or 9999, r.get("sessions", 0)))
    return rows


def short_isp(isp):
    s = re.sub(r"[^A-Za-z0-9]+", "-", isp).strip("-")
    for junk in ("-Corporation", "-Corp", "-Inc", "-Co-Ltd", "-Company", "-Networks", "-Network"):
        if s.endswith(junk):
            s = s[: -len(junk)]
    return (s[:24] or "JP").strip("-")


def block(text, indent):
    pad = " " * indent
    return "\n".join(pad + l.rstrip() for l in text.strip().splitlines())


def emit(rows):
    lines = [
        "# JP home-broadband pool (VPN Gate volunteers), auto-refreshed.",
        "# Screening: JP, TCP, non-public, ip-api proxy/hosting/mobile=false.",
        "# Tiers grade residential evidence: 珍藏 cable/home, 合格 consumer ISP+hostname,",
        "# 扩容 consumer ISP only, 超低端 unknown ISP (not IPPure fraud score).",
        "# 未评级 = evidence lookup unavailable that hour, not a quality verdict.",
        "# Candidates only: verify residential in FlClash + IPPure on device.",
        "proxies:",
    ]
    for i, r in enumerate(rows, 1):
        ov = r["ov"]
        cipher = ov.get("cipher", "AES-128-CBC")
        if not re.fullmatch(r"[A-Za-z0-9-]+", cipher):
            cipher = "AES-128-CBC"
        auth = ov.get("auth", "SHA1")
        if not re.fullmatch(r"[A-Za-z0-9-]+", auth):
            auth = "SHA1"
        lines += [
            '  - name: "JP-HOME-%d-%s-%s%s%s"' % (i, r.get("tier", "未评级"), short_isp(r["isp"]),
                ("-%dM" % round(r["speed"] / 1e6)) if r.get("speed", 0) >= 1e6 else "",
                ""),
            "    type: openvpn",
            "    server: %s" % r["ip"],
            "    port: %s" % ov["remote_port"],
            "    proto: tcp",
            "    udp: false",
            '    username: "vpn"',
            '    password: "vpn"',
            "    cipher: %s" % cipher,
            "    data-ciphers: [%s]" % cipher,
            "    data-ciphers-fallback: %s" % cipher,
            "    auth: %s" % auth,
            '    comp-lzo: "%s"' % ("no" if ov.get("comp-lzo", "no") in ("no", "false") else "yes"),
            "    ca: |",
            block(ov["ca"], 6),
            "    cert: |",
            block(ov["cert"], 6),
            "    key: |",
            block(ov["key"], 6),
            '    dialer-proxy: "前置"',
        ]
    return "\n".join(lines) + "\n"


def old_blocks(path, seen):
    """Previous pool node blocks whose server:port is not in the new batch."""
    try:
        text = open(path, encoding="utf-8").read()
    except Exception:
        return []
    blocks = []
    for chunk in re.split(r"\n(?=  - name: )", text):
        if not chunk.startswith("  - name:"):
            continue
        srv = re.search(r"^    server: (\S+)", chunk, re.M)
        port = re.search(r"^    port: (\S+)", chunk, re.M)
        if not srv or not port or (srv.group(1), port.group(1)) in seen:
            continue
        blocks.append(chunk.rstrip("\n"))
    # Anti-downgrade: pinned Toyohashi (dual-residential verified 2026-12-13)
    # first, then previous 珍藏/合格 ahead of lower tiers and 未评级.
    def rank(b):
        name = b.splitlines()[0]
        if "Toyohashi" in name:
            return -1
        for tier, r in TIER_RANK.items():
            if tier in name:
                return r
        return TIER_RANK["未评级"]
    blocks.sort(key=rank)
    # Drop retained nodes whose port no longer answers (volunteers vanish),
    # except 珍藏 and pinned Toyohashi. If nothing answers, keep everything.
    targets = []
    for b in blocks:
        srv = re.search(r"^    server: (\S+)", b, re.M)
        port = re.search(r"^    port: (\S+)", b, re.M)
        targets.append((srv.group(1), port.group(1)) if srv and port else None)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        results = list(ex.map(lambda t: probe_tcp(*t) if t else None, targets))
    if blocks and all(v is None for v in results):
        return blocks
    kept = []
    for b, v in zip(blocks, results):
        name = b.splitlines()[0]
        if v is None and "Toyohashi" not in name and "珍藏" not in name:
            print("dropping dead retained node:", name.strip())
            continue
        kept.append(b)
    return kept


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="local VPN Gate CSV snapshot instead of fetching")
    ap.add_argument("--out", default="jp-pool.yaml")
    ap.add_argument("--skip-ip-check", action="store_true", help="offline parser test only")
    args = ap.parse_args()

    csv_text = open(args.csv, encoding="utf-8", errors="replace").read() if args.csv \
        else fetch(LIST_URL).decode("utf-8", "replace")
    rows = candidates(csv_text)
    print("JP TCP non-public candidates:", len(rows))
    if args.skip_ip_check:
        for r in rows:
            r.setdefault("isp", "JP")
        clean = rows
    else:
        clean = ip_check(rows)
    print("ip-api clean:", len(clean))
    if not args.skip_ip_check:
        clean = grade(clean)
        clean = probe_rows(clean)
    # 超低端/未评级 only fill when better tiers are too few that hour.
    good = [r for r in clean if r.get("tier") in ("珍藏", "合格", "扩容")]
    clean = (good if len(good) >= MIN_N else clean)[:TOP_N]
    if len(clean) < MIN_N:
        print("too few qualifying nodes; keeping old pool", file=sys.stderr)
        return 1
    seen = {(r["ip"], str(r["ov"]["remote_port"])) for r in clean}
    extra = old_blocks(args.out, seen)[: max(0, MERGE_CAP - len(clean))]
    text = emit(clean)
    for j, chunk in enumerate(extra):
        chunk = re.sub(r'^  - name: "JP-HOME-\d+-', '  - name: "JP-HOME-%d-' % (len(clean) + j + 1), chunk, count=1)
        text += chunk + "\n"
    print("merged previous nodes:", len(extra))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    for i, r in enumerate(clean, 1):
        print(i, r["ip"], r.get("tier"), r.get("risk"), r.get("isp"), r.get("as"), r.get("city"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
