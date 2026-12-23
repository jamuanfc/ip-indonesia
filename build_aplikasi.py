#!/usr/bin/env python3
"""Bangun katalog aplikasi (domain inti + IP + indeks JSON) dari hasil feed yang sudah ada (tanpa library tambahan).

Input: aplikasi/daftar.json, diisi tangan: daftar entri (arti tiap kolom ada di README, "Katalog aplikasi").
Sumber IP tiap aplikasi (boleh lebih dari satu, digabung):
  - asn        AS<nomor>_*.csv di root repo, dibuat build_feed.py dari asn_tambahan.txt
  - ip_dari    satu berkas prefix yang sudah ada, mis. layanan/Zoom_ip.csv
  - m365_id    id endpoint di web service resmi endpoints.office.com

Hasil di folder aplikasi/, per aplikasi (tanpa header):
  - <kode>_domain.csv        dua baris per domain: 'contoh.com' dan '*.contoh.com'
  - <kode>_ip.csv            prefix IPv4 lalu IPv6, yang bersebelahan digabung; tidak dibuat bila tanpa sumber IP
  - <kode>_domain_versa.csv, <kode>_ip_versa.csv   format Versa, sama dengan feed layanan dan feed ASN
  - katalog.json             indeks semua aplikasi (tanpa jam, supaya commit hanya terjadi bila isi berubah)

Pengaman, semua dihitung di memori dulu:
  - ConfigError (daftar.json salah, domain bersama, prefix terlalu lebar, terlalu banyak, IP dua aplikasi
    tumpang tindih): run gagal, TIDAK ada berkas yang ditulis;
  - FeedError (sumber gagal, IP susut > 10%): berkas lama aplikasi itu dipertahankan, aplikasi lain tetap
    diperbarui, dan skrip keluar dengan kode 1.
ASN yang belum punya berkas hanya diberi peringatan. Perbandingan dengan v2fly/domain-list-community (MIT)
hanya laporan: tidak pernah mengubah daftar, dan gagal diunduh hanya peringatan.
"""
import argparse, hashlib, ipaddress, json, os, re, sys
from pathlib import Path

import build_feed as bf
import build_layanan as bl
from build_feed import FeedError

OUT_DIR = "aplikasi"
INPUT_FILE = "daftar.json"
CATALOG_FILE = "katalog.json"
FORMAT_VERSION = 1
V2FLY_URL = "https://raw.githubusercontent.com/v2fly/domain-list-community/master/data/"
GROUPS = ("rapat", "pesan", "sosial", "video", "belanja", "kerja")
USES = ("jalur", "blokir", "analitik")
KINDS = ("domain", "domain_versa", "ip", "ip_versa")
REQUIRED = {"kode": str, "nama": str, "kelompok": str, "domain": list, "pakai": dict}
OPTIONAL = {"asn": list, "ip_dari": str, "m365_id": list, "grup_ip": str, "bagian_dari": str,
            "v2fly": str, "catatan": str}
MAX_DOMAINS = 200
MAX_IPV4 = 5_000
CODE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
HOST = re.compile(rf"({LABEL}\.)+(?=[a-z])[a-z0-9-]*[a-z0-9]")       # TLD diawali huruf: alamat IP ditolak
IP_FILE = re.compile(r"(layanan/)?[A-Za-z0-9][A-Za-z0-9_-]*\.csv")
OUT_FILE = re.compile(r"^.+_(?:domain|ip)(?:_versa)?\.csv$")
# Domain yang dipakai bersama banyak layanan/situs: memblokir atau mengarahkannya mengenai aplikasi lain.
# Host spesifik di bawahnya boleh (mis. youtubei.googleapis.com, teams.microsoft.com).
SHARED = frozenset("""
    google.com googleapis.com gstatic.com googleusercontent.com ggpht.com googletagmanager.com
    google-analytics.com googlesyndication.com doubleclick.net l.google.com firebaseio.com app-measurement.com
    microsoft.com cloud.microsoft windows.net core.windows.net blob.core.windows.net windows.com live.com
    azure.com azureedge.net azurefd.net azurewebsites.net trafficmanager.net msecnd.net visualstudio.com aka.ms
    apple.com icloud.com mzstatic.com amazon.com amazonaws.com s3.amazonaws.com cloudfront.net awsglobalaccelerator.com
    cloudflare.com cloudflare.net cdn.cloudflare.net workers.dev pages.dev fastly.net fastlylb.net
    edgesuite.net edgekey.net akadns.net llnwd.net cdn77.org b-cdn.net jsdelivr.net unpkg.com
    digicert.com sectigo.com comodoca.com usertrust.com globalsign.com godaddy.com entrust.net identrust.com
    lencr.org letsencrypt.org starfieldtech.com quovadisglobal.com
    docker.com docker.io github.com githubusercontent.com hcaptcha.com recaptcha.net cookielaw.org
    app.link onelink.me appsflyer.com appsflyersdk.com branch.io adjust.com amplitude.com appdynamics.com
    sentry.io giphy.com walkme.com rackcdn.com clouddrive.com sparkpostmail.com cisco.com intel.com bit.ly
""".split())
SHARED_PATTERN = re.compile(r"akamai[a-z0-9-]*\.[a-z]+")
PUBLIC_SUFFIX = re.compile(r"(ac|biz|co|com|desa|edu|go|gov|mil|my|net|or|org|ponpes|sch|web)\.[a-z]{2}")   # mis. co.id


class ConfigError(FeedError):
    """Kesalahan yang harus dibetulkan di daftar.json: tidak ada berkas yang boleh berubah."""


# ---------------------------------------------------------------- daftar.json

def is_int_list(value):
    return all(type(v) is int and v > 0 for v in value) and len(set(value)) == len(value)


def domain_error(domain):
    if not isinstance(domain, str) or not HOST.fullmatch(domain) or len(domain) > 253:
        return "bukan domain yang valid (huruf kecil, tanpa '*.', tanpa https://)"
    if domain in SHARED or SHARED_PATTERN.fullmatch(domain):
        return "dipakai bersama banyak layanan, tulis host spesifiknya"
    if PUBLIC_SUFFIX.fullmatch(domain):
        return "akhiran umum, bukan milik satu aplikasi"
    return None


def entry_errors(e):
    """Semua kesalahan satu entri (tanpa membandingkan dengan entri lain)."""
    if not isinstance(e, dict):
        return ["entri bukan objek JSON"]
    types = {**REQUIRED, **OPTIONAL}
    errors = [f"kolom '{k}' tidak dikenal" for k in e if k not in types]
    errors += [f"kolom '{k}' wajib diisi" for k in REQUIRED if k not in e]
    errors += [f"kolom '{k}' harus {t.__name__}" for k, t in types.items() if k in e and not isinstance(e[k], t)]
    if errors:
        return errors
    if not CODE.fullmatch(e["kode"]):
        errors.append("kode hanya boleh huruf kecil, angka, dan -")
    if not e["nama"].strip():
        errors.append("nama kosong")
    if e["kelompok"] not in GROUPS:
        errors.append(f"kelompok '{e['kelompok']}' tidak dikenal (pilih {', '.join(GROUPS)})")
    if set(e["pakai"]) != set(USES) or not all(isinstance(v, bool) for v in e["pakai"].values()):
        errors.append(f"pakai harus berisi tepat {', '.join(USES)} dengan nilai true/false")
    for key in ("asn", "m365_id"):
        if not is_int_list(e.get(key, [])):
            errors.append(f"{key} harus daftar nomor tanpa duplikat")
    if "ip_dari" in e and (not IP_FILE.fullmatch(e["ip_dari"]) or e["ip_dari"].endswith("_versa.csv")):
        errors.append(f"ip_dari '{e['ip_dari']}' harus berkas prefix polos, mis. layanan/Zoom_ip.csv")
    for key in ("grup_ip", "v2fly"):
        if key in e and not CODE.fullmatch(e[key]):
            errors.append(f"{key} hanya boleh huruf kecil, angka, dan -")
    if not e["domain"]:
        errors.append("domain kosong")
    if len(e["domain"]) > MAX_DOMAINS:
        errors.append(f"{len(e['domain'])} domain (maksimal {MAX_DOMAINS})")
    errors += [f"domain '{d}': {why}" for d in e["domain"] if (why := domain_error(d))]
    return errors


def parents(domain):
    """'a.b.com' -> 'a.b.com', 'b.com', 'com'."""
    parts = domain.split(".")
    return [".".join(parts[i:]) for i in range(len(parts))]


def domain_clashes(entries):
    """Domain yang ditulis dua kali, atau yang sudah tercakup domain induknya (subdomain selalu ikut)."""
    owner, errors = {}, []
    for e in entries:
        for d in e["domain"]:
            if d in owner:
                errors.append(f"domain '{d}' ditulis dua kali ({owner[d]} dan {e['kode']})")
            owner[d] = e["kode"]
    for d, code in owner.items():
        errors += [f"domain '{d}' ({code}) sudah tercakup '{p}' ({owner[p]})" for p in parents(d)[1:] if p in owner]
    return errors


def read_catalog(path):
    """-> daftar entri yang valid; ConfigError berisi semua kesalahan sekaligus."""
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path.name} tidak terbaca: {e}")
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{path.name} harus berisi daftar entri [{{...}}, ...]")
    errors = []
    for n, e in enumerate(entries, 1):
        label = e.get("kode") if isinstance(e, dict) else None
        errors += [f"{label or f'entri ke-{n}'}: {why}" for why in entry_errors(e)]
    if not errors:
        codes = [e["kode"] for e in entries]
        errors += [f"kode '{c}' dipakai dua kali" for c in sorted(set(codes)) if codes.count(c) > 1]
        errors += [f"{e['kode']}: bagian_dari '{e['bagian_dari']}' bukan kode aplikasi lain di daftar"
                   for e in entries if "bagian_dari" in e and e["bagian_dari"] not in set(codes) - {e["kode"]}]
        errors += domain_clashes(entries)
    if errors:
        raise ConfigError(f"{path.name}: " + "; ".join(errors))
    return entries


# ---------------------------------------------------------------- IP

def m365_loader(get):
    """Fungsi id -> daftar IP; web service diunduh paling banyak sekali per jalan (juga bila gagal)."""
    cache = {}

    def load(ids):
        if not cache:
            try:
                data = bl.load_json(get, bl.M365_URL, "Microsoft 365")
                bl.require(isinstance(data, list) and all(isinstance(e, dict) and "id" in e for e in data),
                           "Microsoft 365", "bukan daftar entri ber-id")
                cache["ips"] = {e["id"]: e.get("ips", []) for e in data}
            except FeedError as e:
                cache["error"] = e
        if "error" in cache:
            raise cache["error"]
        for i in ids:
            if not cache["ips"].get(i):
                raise FeedError(f"endpoints.office.com: id {i} tidak ada atau tidak punya IP")
        return [ip for i in ids for ip in cache["ips"][i]]
    return load


def source_ips(entry, root, m365):
    """-> (teks prefix dari semua sumber IP entri, [peringatan])."""
    raw, warnings = [], []
    paths = []
    for asn in entry.get("asn", []):
        found = sorted(p for p in root.glob(f"AS{asn}_*.csv") if not p.name.endswith("_versa.csv"))
        if not found:
            warnings.append(f"{entry['kode']}: AS{asn} belum punya berkas AS{asn}_*.csv, IP-nya belum masuk katalog "
                            f"(pastikan AS{asn} ada di asn_tambahan.txt dan 'Update feed IP' sudah jalan)")
        paths += found
    if "ip_dari" in entry:
        paths.append(root / entry["ip_dari"])
    for path in paths:
        lines = path.read_text().split() if path.exists() else []
        if not lines:
            raise FeedError(f"sumber IP {path.name} tidak ada atau kosong")
        raw += lines
    if entry.get("m365_id"):
        raw += m365(entry["m365_id"])
    return raw, warnings


def too_wide(net):
    return net.prefixlen < bf.WIDEST[net.version]


def merged(raw, code):
    """Teks prefix -> himpunan prefix tanpa duplikat, yang bersebelahan/bertumpuk digabung."""
    good, bad = bl.clean_ips(raw)
    for text in bad:                               # clean_ips juga menolak yang terlalu lebar: itu ConfigError
        try:
            wide = too_wide(ipaddress.ip_network(text))
        except ValueError:
            wide = False
        if wide:
            raise ConfigError(f"{code}: prefix {text} terlalu lebar")
    if bad:
        raise FeedError(f"sumber berisi prefix tidak valid: {', '.join(bad[:5])}")
    nets = {n for v in (4, 6) for n in ipaddress.collapse_addresses(n for n in good if n.version == v)}
    wide = [str(n) for n in nets if too_wide(n)]
    if wide:
        raise ConfigError(f"{code}: prefix {', '.join(wide)} terlalu lebar setelah digabung")
    if count(nets, 4) > MAX_IPV4:
        raise ConfigError(f"{code}: {count(nets, 4)} prefix IPv4 (maksimal {MAX_IPV4})")
    return nets


def count(nets, version):
    return sum(n.version == version for n in nets)


def check_shrink(old, new):
    """FeedError bila IP susut > 10%: jumlah alamat, atau jumlah prefix bila alamatnya juga berkurang
    (jumlah prefix saja bisa turun hanya karena prefix bersebelahan digabung)."""
    for v in (4, 6):
        a, b = [n for n in old if n.version == v], [n for n in new if n.version == v]
        size_a, size_b = (sum(n.num_addresses for n in nets) for nets in (a, b))
        floor = 1 - bl.MAX_SHRINK
        if size_b < size_a * floor or (size_b < size_a and len(b) < len(a) * floor):
            raise FeedError(f"IPv{v} susut {len(a)} -> {len(b)} prefix, alamat {1 - size_b / size_a:.0%} "
                            f"berkurang (> {bl.MAX_SHRINK:.0%})")


def read_nets(path):
    return {ipaddress.ip_network(l) for l in path.read_text().split()} if path.exists() else set()


def may_share(a, b):
    """Dua aplikasi boleh berbagi IP: grup_ip sama, atau yang satu ditandai bagian_dari yang lain."""
    return (a.get("grup_ip") and a.get("grup_ip") == b.get("grup_ip")
            or a.get("bagian_dari") == b["kode"] or b.get("bagian_dari") == a["kode"])


def check_overlaps(entries, nets_by_code):
    """ConfigError bila IP dua aplikasi bersinggungan tanpa penanda. Prefix satu aplikasi tidak saling
    bertumpuk (sudah digabung), jadi cukup menyapu dari alamat terkecil sambil mengingat akhir prefix
    terakhir tiap aplikasi."""
    by_code, clashes = {e["kode"]: e for e in entries}, {}
    for v in (4, 6):
        last = {}
        rows = sorted((int(n.network_address), int(n.broadcast_address), code, str(n))
                      for code, nets in nets_by_code.items() for n in nets if n.version == v)
        for start, end, code, net in rows:
            for other, (other_end, other_net) in last.items():
                if other != code and other_end >= start and not may_share(by_code[code], by_code[other]):
                    clashes.setdefault(tuple(sorted((code, other))), f"{other_net} dan {net}")
            last[code] = (end, net)
    if clashes:
        raise ConfigError("IP dua aplikasi tumpang tindih tanpa grup_ip yang sama atau bagian_dari: "
                          + "; ".join(f"{a} dan {b} ({where})" for (a, b), where in sorted(clashes.items())))


# ---------------------------------------------------------------- build

def app_files(entry, nets):
    """{jenis: isi berkas} satu aplikasi."""
    lines = [row for d in sorted(entry["domain"]) for row in (d, f"*.{d}")]
    files = {"domain": "".join(f"{l}\n" for l in lines), "domain_versa": bl.url_versa_text(lines)}
    if nets:
        files.update(ip=bf.text(nets), ip_versa=bf.versa_text(f"{entry['kode']}_ip.csv", nets))
    return files


def catalog_entry(entry, files, nets, ok):
    domains = sum(not l.startswith("*") for l in files.get("domain", "").splitlines())
    return {"kode": entry["kode"], "nama": entry["nama"], "kelompok": entry["kelompok"],
            "grup_ip": entry.get("grup_ip"), "bagian_dari": entry.get("bagian_dari"),
            "pakai": {k: entry["pakai"][k] for k in USES}, "catatan": entry.get("catatan", ""),
            "jumlah_domain": domains, "jumlah_ipv4": count(nets, 4), "jumlah_ipv6": count(nets, 6),
            "berkas": {kind: {"nama": f"{entry['kode']}_{kind}.csv",
                              "sha256": hashlib.sha256(files[kind].encode()).hexdigest()}
                       for kind in KINDS if kind in files},
            "status": "ok" if ok else "gagal"}


def build(root, get=bf.fetch):
    """-> (isi katalog per aplikasi, {kode gagal: alasan}, [peringatan]). Berkas aplikasi yang gagal tidak diubah."""
    out_dir = root / OUT_DIR
    entries = read_catalog(out_dir / INPUT_FILE)
    m365 = m365_loader(get)
    contents, nets_by_code, failed, warnings = {}, {}, {}, []
    for entry in entries:
        code = entry["kode"]
        old = read_nets(out_dir / f"{code}_ip.csv")
        try:
            raw, notes = source_ips(entry, root, m365)
            warnings += notes
            nets = merged(raw, code)
            if any(entry.get(k) for k in ("asn", "ip_dari", "m365_id")):   # sumber IP dihapus = sengaja
                check_shrink(old, nets)
            contents[code] = app_files(entry, nets)
        except ConfigError:
            raise
        except FeedError as e:
            failed[code], nets = str(e), old
            contents[code] = {kind: path.read_text() for kind in KINDS
                              if (path := out_dir / f"{code}_{kind}.csv").exists()}
        nets_by_code[code] = nets
    check_overlaps(entries, nets_by_code)

    rows = [catalog_entry(e, contents[e["kode"]], nets_by_code[e["kode"]], e["kode"] not in failed) for e in entries]
    files = {f"{code}_{kind}.csv": body for code, kinds in contents.items() for kind, body in kinds.items()}
    for name, body in files.items():
        tmp = out_dir / f".{name}.tmp"
        tmp.write_text(body)
        os.replace(tmp, out_dir / name)
    for path in list(out_dir.iterdir()):           # aplikasi atau sumber IP yang dihapus dari daftar.json
        if OUT_FILE.match(path.name) and path.name not in files:
            path.unlink()
    bl.write_json(out_dir / CATALOG_FILE, {"versi_format": FORMAT_VERSION, "aplikasi": rows})
    return rows, failed, warnings


# ---------------------------------------------------------------- pembanding v2fly (laporan saja)

def v2fly_missing(raw, domains):
    """-> (domain di daftar v2fly yang belum tercakup domain kita, jumlah baris yang dilewati).
    Baris: '[domain:|full:]<domain> [@atribut ...] [# komentar]'; include/regexp/keyword dan TLD dilewati."""
    missing, skipped = set(), 0
    for line in raw.decode("utf-8", "replace").splitlines():
        tokens = line.split("#", 1)[0].split()
        if not tokens:
            continue
        host = tokens[0].lower().removeprefix("domain:").removeprefix("full:")
        if not HOST.fullmatch(host):
            skipped += 1
        elif not set(parents(host)) & set(domains):
            missing.add(host)
    return sorted(missing), skipped


def v2fly_report(entries, get=bf.fetch):
    """Baris laporan; berhenti mengunduh setelah dua kegagalan (tiap kegagalan menunggu tiga percobaan)."""
    lines, failures = [], 0
    for entry in entries:
        if "v2fly" not in entry:
            continue
        label = f"{entry['kode']} (v2fly: {entry['v2fly']})"
        if failures >= 2:
            lines.append(f"{label}: PERINGATAN, dilewati karena unduhan sebelumnya gagal")
            continue
        try:
            missing, skipped = v2fly_missing(get(V2FLY_URL + entry["v2fly"]), entry["domain"])
        except FeedError as e:
            failures += 1
            lines.append(f"{label}: PERINGATAN, tidak bisa dibandingkan: {e}")
            continue
        lines.append(f"{label}: {len(missing)} domain belum ada di daftar kita, {skipped} baris pola/include dilewati"
                     + (f": {', '.join(missing)}" if missing else ""))
    return lines


# ---------------------------------------------------------------- main

def table(rows):
    lines = ["| Aplikasi | Domain | IPv4 | IPv6 | Status |", "|---|---:|---:|---:|---|"]
    return lines + [f"| {r['kode']} | {r['jumlah_domain']} | {r['jumlah_ipv4']} | {r['jumlah_ipv6']} | {r['status']} |"
                    for r in rows]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=Path(__file__).resolve().parent, type=Path,
                    help="root repo, berisi aplikasi/daftar.json (bawaan: folder skrip)")
    args = ap.parse_args()
    try:
        rows, failed, warnings = build(args.root)
    except FeedError as e:
        print(f"GAGAL, tidak ada berkas yang diubah: {e}", file=sys.stderr)
        return 1
    lines = table(rows) + [""]
    lines += [f"- GAGAL {code}, berkas lama dipertahankan: {why}" for code, why in failed.items()]
    lines += [f"- PERINGATAN {w}" for w in warnings]
    lines += ["", "Pembanding v2fly (laporan saja, daftar tidak diubah):", ""]
    lines += [f"- {l}" for l in v2fly_report(read_catalog(args.root / OUT_DIR / INPUT_FILE))]
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("### Katalog aplikasi diperbarui\n\n" + "\n".join(lines) + "\n")
    if failed:
        print(f"GAGAL: {', '.join(failed)} (aplikasi lain tetap diperbarui)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
