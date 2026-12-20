#!/usr/bin/env python3
"""Bangun feed bad prefix (IP/prefix terkait bad actor) untuk FortiGate dan Versa (tanpa library tambahan).

Input:
  - bad_actor/bad_prefix_manual.txt   diisi tangan: '<prefix> <aksi> <ditambahkan> <tinjau> <sumber>'
  - bad_actor/sumber_otomatis.txt     satu URL daftar IP/prefix publik per baris (bawaan: Spamhaus DROP).
                                      Format generik: IP/CIDR per baris (komentar '#'/';', kolom lain setelah
                                      spasi/koma/';' diabaikan) atau JSON per baris {"cidr": ...}

Hasil di folder bad_actor/ (satu prefix per baris, tanpa header, IPv4 lalu IPv6), masing-masing dengan
pasangan <nama>_versa.csv (format address file Versa, sama dengan build_feed.py):
  - bad_prefix_blokir.csv          entri manual 'blokir'          -> policy DENY
  - bad_prefix_blokir_pantau.csv   entri manual 'blokir_pantau'   -> policy DENY terpisah (mudah dimatikan)
  - bad_prefix_pantau.csv          entri manual 'pantau'          -> BUKAN untuk deny: policy allow + log
  - bad_prefix_otomatis.csv        gabungan sumber_otomatis.txt   -> policy DENY
  - bad_prefix_gabungan.csv        semua di atas (manual 3 aksi + otomatis), tanpa duplikat:
                                   untuk log/laporan/pencarian; BERISI entri 'pantau', jadi bukan
                                   pengganti file per aksi untuk policy deny

Prefix yang dilindungi = IP layanan (layanan/*_ip.csv) + prefix ASN di asn_tambahan.txt (AS*_*.csv):
  - entri otomatis yang bersinggungan dengan prefix yang dilindungi dibuang (dicatat di ringkasan);
  - entri manual yang bersinggungan dengan IP layanan ditolak (run gagal): memblokir layanan yang
    sengaja diizinkan hampir pasti salah tulis;
  - entri manual di dalam prefix ASN tambahan hanya diberi peringatan: penyerang sering memakai IP
    cloud (mis. Azure di AS8075), memblokir satu IP-nya wajar.

Pengaman: kesalahan di bad_prefix_manual.txt (format, prefix tidak valid/bogon/terlalu lebar, duplikat,
tanggal) menghentikan semuanya sebelum ada file yang ditulis. Bila salah satu sumber otomatis gagal
diunduh, formatnya tidak dikenali (> 10% baris bukan IP/prefix), atau gabungannya susut > 25%, file
otomatis TIDAK diubah (file manual tetap diperbarui, file gabungan memakai isi file otomatis lama) dan
skrip keluar dengan kode 1. Entri manual yang sudah lewat tanggal tinjau tetap diblokir (tidak dilepas
diam-diam), tetapi run ditandai gagal supaya pemilik repo mendapat email.
"""
import argparse, bisect, datetime, ipaddress, json, os, re, sys
from pathlib import Path

import build_feed as bf
from build_feed import FeedError

OUT_DIR = "bad_actor"
MANUAL_FILE = "bad_prefix_manual.txt"
ACTIONS = ("blokir", "blokir_pantau", "pantau")
AUTO_FILE = "bad_prefix_otomatis.csv"
ALL_FILE = "bad_prefix_gabungan.csv"
SOURCES_FILE = "sumber_otomatis.txt"
JSON_KEYS = ("cidr", "prefix", "ip", "ip_address")
MAX_INVALID = 0.10                 # > 10% baris sebuah sumber tidak valid = formatnya berubah/bukan daftar IP
MAX_SHRINK = 0.25                  # daftar otomatis boleh susut paling banyak 25% dari hasil sebelumnya
MANUAL_WIDEST = {4: 16, 6: 32}     # entri manual lebih lebar dari ini ditolak (salah ketik /8 = blokir massal)
WIB = datetime.timezone(datetime.timedelta(hours=7))
LAYANAN_IP = re.compile(r"^.+_ip\.csv$")
ASN_FILE = re.compile(r"^AS\d+_.*\.csv$")


def out_name(action):
    return f"bad_prefix_{action}.csv"


# ---------------------------------------------------------------- input manual

def parse_date(text, path, n, column):
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        raise FeedError(f"{path.name} baris {n}: kolom {column} '{text}' bukan tanggal YYYY-MM-DD")


def read_manual(path):
    """-> [(prefix, aksi, ditambahkan, tinjau, sumber, nomor baris)]; FeedError bila ada yang salah."""
    if not path.exists():
        return []
    entries, seen = [], {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        tokens = line.split("#", 1)[0].split()
        if not tokens:
            continue
        where = f"{path.name} baris {n}"
        if len(tokens) != 5:
            raise FeedError(f"{where}: tulis '<prefix> <aksi> <ditambahkan> <tinjau> <sumber>', "
                            f"bukan '{line.strip()}'")
        prefix, action, added, review, source = tokens
        try:
            net = ipaddress.ip_network(prefix)
        except ValueError:
            raise FeedError(f"{where}: '{prefix}' bukan prefix yang valid (bit host harus 0, mis. 10.1.2.0/24)")
        if not bf.usable(net):
            raise FeedError(f"{where}: {net} adalah alamat privat/khusus (bogon), tidak boleh masuk daftar")
        if net.prefixlen < MANUAL_WIDEST[net.version]:
            raise FeedError(f"{where}: {net} terlalu lebar (minimal /{MANUAL_WIDEST[net.version]})")
        if action not in ACTIONS:
            raise FeedError(f"{where}: aksi '{action}' tidak dikenal (pilih {', '.join(ACTIONS)})")
        added, review = parse_date(added, path, n, "ditambahkan"), parse_date(review, path, n, "tinjau")
        if review < added:
            raise FeedError(f"{where}: tanggal tinjau {review} sebelum tanggal ditambahkan {added}")
        if net in seen:
            raise FeedError(f"{where}: {net} sudah ditulis di baris {seen[net]}")
        seen[net] = n
        entries.append((net, action, added, review, source, n))
    return entries


# ---------------------------------------------------------------- prefix yang dilindungi

class Ranges:
    """Pencarian cepat 'apakah prefix ini bersinggungan dengan salah satu prefix di daftar?'."""

    def __init__(self, labelled):
        self.items = {4: [], 6: []}
        for label, net in labelled:
            self.items[net.version].append((int(net.network_address), int(net.broadcast_address), label))
        self.starts, self.max_end = {}, {}
        for v, items in self.items.items():
            items.sort()
            self.starts[v] = [s for s, _, _ in items]
            run, self.max_end[v] = -1, []
            for _, e, _ in items:
                run = max(run, e)
                self.max_end[v].append(run)

    def hits(self, net):
        """Label (nama file) semua prefix yang bersinggungan dengan net."""
        v, s, e = net.version, int(net.network_address), int(net.broadcast_address)
        i = bisect.bisect_right(self.starts[v], e)
        if i == 0 or self.max_end[v][i - 1] < s:
            return []
        return sorted({label for a, b, label in self.items[v][:i] if b >= s})


def read_prefix_files(paths):
    out = []
    for p in paths:
        for line in p.read_text().splitlines():
            if line.strip():
                out.append((p.name, ipaddress.ip_network(line.strip())))
    return out


def protected(root):
    """-> (Ranges IP layanan, Ranges prefix ASN tambahan)."""
    layanan_dir = root / "layanan"
    layanan = sorted(p for p in layanan_dir.iterdir() if LAYANAN_IP.match(p.name)) if layanan_dir.exists() else []
    asn = sorted(p for p in root.iterdir() if ASN_FILE.match(p.name) and not p.name.endswith("_versa.csv"))
    return Ranges(read_prefix_files(layanan)), Ranges(read_prefix_files(asn))


# ---------------------------------------------------------------- sumber otomatis

def read_sources(path):
    """sumber_otomatis.txt: satu URL https per baris, komentar setelah '#'."""
    if not path.exists():
        return []
    urls = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        token = line.split("#", 1)[0].strip()
        if not token:
            continue
        if not token.startswith("https://") or " " in token:
            raise FeedError(f"{path.name} baris {n}: tulis satu URL https://..., bukan '{line.strip()}'")
        if token in urls:
            raise FeedError(f"{path.name} baris {n}: URL sudah ditulis")
        urls.append(token)
    return urls


def entry_of(line):
    """Satu baris daftar -> teks IP/CIDR, atau None untuk baris kosong/komentar/metadata.
    Didukung: '1.2.3.0/24', '1.2.3.4', '1.2.3.0/24 ; SBL123', '1.2.3.4,keterangan', dan
    JSON per baris {"cidr"|"prefix"|"ip"|"ip_address": ...} (mis. Spamhaus DROP); kunci lain di objek diabaikan."""
    line = line.strip()
    if not line or line[0] in "#;" or line.startswith("//"):
        return None
    if line[0] == "{":
        try:
            obj = json.loads(line)
        except ValueError:
            return ""
        if not isinstance(obj, dict) or obj.get("type") == "metadata":
            return None
        return str(next((obj[k] for k in JSON_KEYS if k in obj), ""))
    return re.split(r"[\s,;|]", line, 1)[0]


def parse_list(raw, url):
    """Daftar IP/prefix generik -> (set prefix, jumlah baris dilewati); FeedError bila formatnya tidak dikenali."""
    nets, bad, rows = set(), [], 0
    for line in raw.decode("utf-8", "replace").splitlines():
        token = entry_of(line)
        if token is None:
            continue
        rows += 1
        try:
            net = ipaddress.ip_network(token)
        except ValueError:
            bad.append(line.strip()[:40])
            continue
        if not bf.usable(net):          # bogon atau lebih lebar dari /8 (IPv6 /16): dilewati
            bad.append(str(net))
            continue
        nets.add(net)
    if not nets or len(bad) > rows * MAX_INVALID:
        raise FeedError(f"{url}: format tidak dikenali ({len(nets)} prefix valid, {len(bad)} dari {rows} baris "
                        f"tidak valid{': ' + ', '.join(bad[:3]) if bad else ''})")
    return nets, len(bad)


def auto_prefixes(urls, get):
    nets, skipped, per_source = set(), 0, []
    for url in urls:
        got, bad = parse_list(get(url), url)
        nets |= got
        skipped += bad
        per_source.append(f"{url.split('//', 1)[1]} {len(got)}")
    return nets, skipped, per_source


# ---------------------------------------------------------------- build

def count_lines(path):
    return sum(1 for l in path.read_text().splitlines() if l.strip()) if path.exists() else 0


def build(root, get=bf.fetch, today=None):
    """-> (ringkasan, [masalah yang membuat run gagal]). File otomatis yang gagal tidak diubah."""
    today = today or datetime.datetime.now(WIB).date()
    out_dir = root / OUT_DIR
    entries = read_manual(out_dir / MANUAL_FILE)
    layanan, asn = protected(root)

    clash = [f"baris {n}: {net} ({', '.join(layanan.hits(net))})"
             for net, _, _, _, _, n in entries if layanan.hits(net)]
    if clash:
        raise FeedError(f"{MANUAL_FILE}: entri bersinggungan dengan IP layanan yang diizinkan: {'; '.join(clash)}")

    summary, problems, files = {}, [], {}
    for action in ACTIONS:
        nets = {net for net, a, *_ in entries if a == action}
        files.update(bf.with_versa(out_name(action), nets))
        summary[out_name(action)] = len(nets)
    warn = [f"{net} di dalam {', '.join(asn.hits(net))}" for net, *_ in entries if asn.hits(net)]
    if warn:
        summary["peringatan_asn_tambahan"] = "; ".join(warn)
    expired = [f"baris {n}: {net} (tinjau {review})" for net, _, _, review, _, n in entries if review < today]
    if expired:
        problems.append(f"{len(expired)} entri manual lewat tanggal tinjau (tetap diblokir): {'; '.join(expired)}")
    soon = [str(net) for net, _, _, review, _, _ in entries if today <= review < today + datetime.timedelta(days=14)]
    if soon:
        summary["tinjau_dalam_14_hari"] = ", ".join(soon)

    try:
        urls = read_sources(out_dir / SOURCES_FILE)
        if not urls:
            raise FeedError(f"{SOURCES_FILE} kosong")
        nets, skipped, per_source = auto_prefixes(urls, get)
        excluded = sorted((n for n in nets if layanan.hits(n) or asn.hits(n)),
                          key=lambda n: (n.version, n.network_address))
        nets -= set(excluded)
        old = count_lines(out_dir / AUTO_FILE)
        if old and len(nets) < old * (1 - MAX_SHRINK):
            raise FeedError(f"daftar otomatis susut {old} -> {len(nets)} (> {MAX_SHRINK:.0%})")
        files.update(bf.with_versa(AUTO_FILE, nets))
        auto = nets
        summary[AUTO_FILE] = (f"{old} -> {len(nets)} ({', '.join(per_source)})"
                              + (f"; dibuang (bersinggungan dengan prefix yang dilindungi) {len(excluded)}: "
                                 f"{', '.join(map(str, excluded[:20]))}" if excluded else "")
                              + (f"; baris tidak valid dilewati {skipped}" if skipped else ""))
    except FeedError as e:
        problems.append(f"{AUTO_FILE} GAGAL, file lama dipertahankan: {e}")
        summary[AUTO_FILE] = f"GAGAL, file lama dipertahankan ({count_lines(out_dir / AUTO_FILE)} prefix)"
        old_auto = out_dir / AUTO_FILE        # file gabungan tetap memakai isi otomatis yang terakhir berhasil
        auto = {net for _, net in read_prefix_files([old_auto])} if old_auto.exists() else set()

    combined = {net for net, *_ in entries} | auto
    files.update(bf.with_versa(ALL_FILE, combined))
    summary[ALL_FILE] = len(combined)

    out_dir.mkdir(exist_ok=True)
    for name, body in files.items():
        tmp = out_dir / f".{name}.tmp"
        tmp.write_text(body)
        os.replace(tmp, out_dir / name)
    return summary, problems


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=Path(__file__).resolve().parent, type=Path,
                    help="root repo, berisi bad_actor/bad_prefix_manual.txt (bawaan: folder skrip)")
    args = ap.parse_args()
    try:
        summary, problems = build(args.root)
    except FeedError as e:
        print(f"GAGAL, tidak ada file yang diubah: {e}", file=sys.stderr)
        return 1
    lines = [f"- {k}: {v}" for k, v in summary.items()] + [f"- MASALAH: {p}" for p in problems]
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("### Feed bad prefix diperbarui\n" + "\n".join(lines) + "\n")
    for p in problems:
        print(f"GAGAL: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
