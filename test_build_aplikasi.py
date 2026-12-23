#!/usr/bin/env python3
"""Uji build_aplikasi.py dengan data sintetis (tanpa jaringan): python3 test_build_aplikasi.py"""
import copy, hashlib, ipaddress, json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import build_aplikasi as ba
import build_bad_actor as bb
from build_feed import FeedError

PAKAI = {"jalur": True, "blokir": False, "analitik": True}


def app(kode, domain, **extra):
    return {"kode": kode, "nama": kode.title(), "kelompok": "sosial", "domain": domain, "pakai": PAKAI, **extra}


def nets(*prefixes):
    return {ipaddress.ip_network(p) for p in prefixes}


class Katalog(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.out = self.root / "aplikasi"
        self.out.mkdir()
        (self.root / "layanan").mkdir()
        self.asn(100, [f"31.{i}.0.0/24" for i in range(0, 40, 2)] + ["2a03:2880::/32"])
        self.write("AS100_Contoh_versa.csv", "AS100_Contoh1,ipv4-prefix,99.0.0.0/24\n")
        self.write("layanan/Kantor_ip.csv", "52.112.0.0/14\n13.107.6.0/24\n2603:1063::/38\n")
        self.m365 = [{"id": 11, "ips": ["52.112.0.0/14"]}, {"id": 12, "urls": ["*.x.com"], "ips": ["2603:1063::/38"]},
                     {"id": 13, "urls": ["y.com"]}]
        self.apps = [
            app("pesan-a", ["a.com", "a.net"], asn=[100], grup_ip="grup"),
            app("sosial-b", ["b.com"], asn=[100], grup_ip="grup", catatan="catatan b"),
            app("rapat-c", ["rapat.contoh.com"], m365_id=[11, 12], bagian_dari="kantor"),
            app("kantor", ["kantor.com"], ip_dari="layanan/Kantor_ip.csv"),
            app("video-d", ["d.com"]),
        ]

    def write(self, name, body):
        (self.root / name).write_text(body)

    def asn(self, number, prefixes):
        self.write(f"AS{number}_Contoh.csv", "".join(f"{p}\n" for p in prefixes))

    def get(self, url):
        if url == ba.bl.M365_URL:
            return json.dumps(self.m365).encode()
        raise AssertionError(f"uji tidak boleh mengunduh {url}")

    def build(self, get=None):
        (self.out / "daftar.json").write_text(json.dumps(self.apps))
        return ba.build(self.root, get or self.get)

    def read(self, name):
        return (self.out / name).read_text()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.out.iterdir() if p.name != "daftar.json"}

    def catalog(self):
        return {a["kode"]: a for a in json.loads(self.read("katalog.json"))["aplikasi"]}

    def assert_config_error(self, why):
        before = self.snapshot()
        with self.assertRaisesRegex(ba.ConfigError, why):
            self.build()
        self.assertEqual(self.snapshot(), before)

    # ------------------------------------------------------------ hasil

    def test_format_berkas(self):
        _, failed, warnings = self.build()
        self.assertEqual((failed, warnings), ({}, []))
        self.assertEqual(self.read("pesan-a_domain.csv"), "a.com\n*.a.com\na.net\n*.a.net\n")
        self.assertEqual(self.read("pesan-a_domain_versa.csv").splitlines()[:2],
                         ["string,a.com,trustworthy", r"patterns,([^/]*\\.)?a\\.com(/.*)?$,trustworthy"])
        ips = self.read("pesan-a_ip.csv").splitlines()
        self.assertEqual((len(ips), ips[0], ips[-1]), (21, "31.0.0.0/24", "2a03:2880::/32"))
        self.assertNotIn("99.0.0.0/24", ips)                     # AS*_versa.csv tidak dibaca
        self.assertEqual(self.read("pesan-a_ip_versa.csv").splitlines()[-1], "pesan-a_ip21,ipv6-prefix,2a03:2880::/32")
        self.assertEqual(self.read("rapat-c_ip.csv"), "52.112.0.0/14\n2603:1063::/38\n")
        self.assertEqual(self.read("kantor_ip.csv"), "13.107.6.0/24\n52.112.0.0/14\n2603:1063::/38\n")
        self.assertEqual(sorted(p.name for p in self.out.glob("video-d*")),
                         ["video-d_domain.csv", "video-d_domain_versa.csv"])       # tanpa sumber IP

    def test_prefix_bersebelahan_digabung_tanpa_duplikat(self):
        self.asn(100, ["31.0.0.0/24", "31.0.1.0/24", "31.0.0.0/25", "31.0.0.0/24", "2a03::/33", "2a03:0:8000::/33"])
        self.build()
        self.assertEqual(self.read("pesan-a_ip.csv"), "31.0.0.0/23\n2a03::/32\n")

    def test_katalog(self):
        self.build()
        doc = json.loads(self.read("katalog.json"))
        self.assertEqual((doc["versi_format"], set(doc)), (1, {"versi_format", "aplikasi"}))
        self.assertEqual([a["kode"] for a in doc["aplikasi"]], [a["kode"] for a in self.apps])
        cat = self.catalog()
        self.assertEqual(set(cat["sosial-b"]), {
            "kode", "nama", "kelompok", "grup_ip", "bagian_dari", "pakai", "catatan", "jumlah_domain",
            "jumlah_ipv4", "jumlah_ipv6", "berkas", "status"})
        self.assertEqual((cat["sosial-b"]["grup_ip"], cat["sosial-b"]["catatan"]), ("grup", "catatan b"))
        self.assertEqual((cat["rapat-c"]["bagian_dari"], cat["kantor"]["bagian_dari"]), ("kantor", None))
        self.assertEqual([cat["pesan-a"][k] for k in ("jumlah_domain", "jumlah_ipv4", "jumlah_ipv6", "status")],
                         [2, 20, 1, "ok"])
        self.assertEqual(set(cat["video-d"]["berkas"]), {"domain", "domain_versa"})
        for a in doc["aplikasi"]:
            for f in a["berkas"].values():
                self.assertEqual(f["sha256"], hashlib.sha256((self.out / f["nama"]).read_bytes()).hexdigest())

    def test_jalan_kedua_sama_persis(self):
        self.build()
        before = self.snapshot()
        self.build()
        self.assertEqual(self.snapshot(), before)

    def test_aplikasi_atau_sumber_ip_dihapus_berkasnya_ikut_dihapus(self):
        self.build()
        self.apps = [a for a in self.apps if a["kode"] != "pesan-a"]
        del self.apps[0]["asn"]                                   # sosial-b: sumber IP sengaja dihapus
        _, failed, _ = self.build()
        self.assertEqual(failed, {})
        self.assertEqual(list(self.out.glob("pesan-a*")) + list(self.out.glob("sosial-b_ip*")), [])
        self.assertTrue((self.out / "sosial-b_domain.csv").exists())
        self.assertTrue((self.out / "daftar.json").exists())

    def test_asn_tanpa_berkas_hanya_peringatan(self):
        self.apps[4]["asn"] = [777]
        self.apps[0]["asn"] = [100, 778]
        _, failed, warnings = self.build()
        self.assertEqual(failed, {})
        self.assertEqual(len(warnings), 2)
        self.assertIn("AS777 belum punya berkas", " ".join(warnings))
        self.assertFalse((self.out / "video-d_ip.csv").exists())
        self.assertEqual(self.catalog()["pesan-a"]["jumlah_ipv4"], 20)

    def test_feed_lama_dan_prefix_terlindungi_tidak_terpengaruh(self):
        before = {p: p.read_bytes() for p in [*self.root.glob("*.csv"), *self.root.glob("layanan/*")]}
        self.apps.append(app("lain", ["lain.com"], asn=[200]))
        self.asn(200, ["45.0.0.0/24"])
        self.build()
        (self.root / "AS200_Contoh.csv").unlink()                 # tinggal di aplikasi/lain_ip.csv
        layanan, asn = bb.protected(self.root)
        net = ipaddress.ip_network("45.0.0.0/24")
        self.assertEqual((layanan.hits(net), asn.hits(net)), ([], []))
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    # ------------------------------------------------------------ pengaman per aplikasi

    def test_sumber_gagal_berkas_lama_dipertahankan_aplikasi_lain_diperbarui(self):
        self.build()
        old = self.snapshot()

        def broken(url):
            raise FeedError("unduh gagal")
        self.asn(100, [f"31.{i}.0.0/24" for i in range(0, 42, 2)] + ["2a03:2880::/32"])
        self.apps[2]["domain"].append("rapat-baru.com")
        _, failed, _ = self.build(broken)
        self.assertEqual(set(failed), {"rapat-c"})
        for name in ("rapat-c_domain.csv", "rapat-c_ip.csv", "rapat-c_ip_versa.csv"):
            self.assertEqual(self.read(name).encode(), old[name])
        self.assertIn("31.40.0.0/24", self.read("pesan-a_ip.csv"))
        cat = self.catalog()
        self.assertEqual([cat["rapat-c"][k] for k in ("status", "jumlah_domain", "jumlah_ipv4")], ["gagal", 1, 1])
        self.assertEqual(cat["rapat-c"]["berkas"]["ip"]["sha256"], hashlib.sha256(old["rapat-c_ip.csv"]).hexdigest())

    def test_sumber_gagal_pada_aplikasi_baru(self):
        self.m365 = [{"id": 11, "ips": ["52.112.0.0/14"]}]        # id 12 hilang
        self.apps[3]["ip_dari"] = "layanan/TidakAda_ip.csv"
        _, failed, _ = self.build()
        self.assertEqual(set(failed), {"rapat-c", "kantor"})
        self.assertEqual((self.catalog()["kantor"]["berkas"], self.catalog()["kantor"]["status"]), ({}, "gagal"))
        self.assertTrue((self.out / "pesan-a_ip.csv").exists())

    def test_endpoint_tanpa_ip_atau_json_rusak(self):
        self.apps[2]["m365_id"] = [13]
        self.assertEqual(set(self.build()[1]), {"rapat-c"})
        for body in (b"<html>", b"{}", b'["x"]'):
            self.assertEqual(set(self.build(lambda url: body)[1]), {"rapat-c"})

    def test_prefix_rusak_atau_bogon_di_sumber(self):
        for bad in ("bukan-ip", "10.0.0.0/24"):
            self.asn(100, ["31.0.0.0/24", bad])
            self.assertEqual(set(self.build()[1]), {"pesan-a", "sosial-b"})

    def test_ip_susut_lebih_dari_10_persen(self):
        self.build()
        old = self.read("pesan-a_ip.csv")
        self.asn(100, [f"31.{i}.0.0/24" for i in range(0, 34, 2)] + ["2a03:2880::/32"])     # 20 -> 17
        _, failed, _ = self.build()
        self.assertIn("susut 20 -> 17", failed["pesan-a"])
        self.assertEqual(self.read("pesan-a_ip.csv"), old)
        self.asn(100, [f"31.{i}.0.0/24" for i in range(0, 36, 2)] + ["2a03:2880::/32"])     # 20 -> 18 = tepat 10%
        self.assertEqual(self.build()[1], {})
        (self.root / "AS100_Contoh.csv").unlink()                 # berkas ASN hilang setelah pernah ada
        _, failed, warnings = self.build()
        self.assertEqual((set(failed), len(warnings)), ({"pesan-a", "sosial-b"}, 2))

    def test_susut_menghitung_alamat_bukan_hanya_baris(self):
        many = nets(*(f"31.0.{i}.0/24" for i in range(0, 40, 2)))
        ba.check_shrink(many, nets("31.0.0.0/18"))                # 20 baris jadi 1, tidak ada alamat hilang
        with self.assertRaisesRegex(FeedError, "susut"):          # baris hampir sama, tetapi /12 hilang
            ba.check_shrink(many | nets("40.0.0.0/12"), many)
        with self.assertRaisesRegex(FeedError, "susut"):          # alamat hampir sama, separuh baris hilang
            ba.check_shrink(many | nets("40.0.0.0/12"), nets("40.0.0.0/12", "31.0.0.0/24"))
        with self.assertRaisesRegex(FeedError, "IPv6"):           # IPv6 dijaga terpisah
            ba.check_shrink(many | nets("2a03::/32"), many)

    # ------------------------------------------------------------ kesalahan daftar.json

    def test_entri_salah(self):
        self.build()
        good = copy.deepcopy(self.apps)
        cases = (
            ({"kode": "Pesan_A"}, "kode hanya"), ({"nama": " "}, "nama kosong"), ({"kelompok": "lain"}, "kelompok"),
            ({"pakai": {"jalur": True}}, "pakai"), ({"pakai": {**PAKAI, "blokir": 1}}, "pakai"),
            ({"asn": ["100"]}, "asn"), ({"asn": [True]}, "asn"), ({"asn": [100, 100]}, "asn"), ({"asn": 100}, "asn"),
            ({"ip_dari": "../rahasia.csv"}, "ip_dari"), ({"ip_dari": "layanan/Kantor_ip_versa.csv"}, "ip_dari"),
            ({"v2fly": "../x"}, "v2fly"), ({"grup_ip": "Grup IP"}, "grup_ip"), ({"domian": []}, "tidak dikenal"),
            ({"bagian_dari": "tidak-ada"}, "bagian_dari"), ({"bagian_dari": "pesan-a"}, "bagian_dari"),
            ({"kode": "kantor"}, "dipakai dua kali"), ({"domain": []}, "domain kosong"),
            ({"domain": [f"a{i}.com" for i in range(201)]}, "maksimal 200"),
        )
        for change, why in cases:
            with self.subTest(change=str(change)[:60]):
                self.apps = copy.deepcopy(good)
                self.apps[0].update(change)
                self.assert_config_error(why)
        self.apps = copy.deepcopy(good)
        del self.apps[1]["pakai"]
        self.assert_config_error("wajib")
        for body in ("[", "{}", "[]", "[1]"):
            (self.out / "daftar.json").write_text(body)
            with self.assertRaises(ba.ConfigError):
                ba.build(self.root, self.get)

    def test_domain_salah_atau_dipakai_bersama(self):
        for d in ("*.a.com", "https://a.com", "A.com", "a.com/", "com", "a..com", "-a.com", "1.2.3.4", 5):
            self.assertIn("valid", ba.domain_error(d), d)
        for d in ("google.com", "googleapis.com", "gstatic.com", "microsoft.com", "apple.com", "amazonaws.com",
                  "cloudfront.net", "akamai.net", "akamaized.net", "akamaihd.net", "akamaiedge.net", "azureedge.net",
                  "digicert.com", "docker.com", "hcaptcha.com", "cloud.microsoft", "s3.amazonaws.com"):
            self.assertIn("bersama", ba.domain_error(d), d)
        for d in ("co.id", "web.id", "com.br"):
            self.assertIn("akhiran umum", ba.domain_error(d), d)
        for d in ("youtubei.googleapis.com", "teams.microsoft.com", "teams.cloud.microsoft", "wa.me", "shope.ee",
                  "d1.cloudfront.net", "x.akamaized.net", "shopee.co.id"):
            self.assertIsNone(ba.domain_error(d), d)
        self.apps[0]["domain"].append("google.com")
        self.assert_config_error("google.com")

    def test_domain_ganda_atau_induk(self):
        good = copy.deepcopy(self.apps)
        for target, domain, why in ((1, "a.com", "dua kali"), (0, "a.com", "dua kali"), (1, "x.y.a.com", "tercakup 'a.com'"),
                                    (3, "contoh.com", "tercakup 'contoh.com'"), (0, "x.a.com", "tercakup")):
            with self.subTest(domain=domain, target=target):
                self.apps = copy.deepcopy(good)
                self.apps[target]["domain"].append(domain)
                self.assert_config_error(why)
        self.apps = copy.deepcopy(good)
        self.apps[1]["domain"].append("bukana.com")               # akhiran teks sama, bukan subdomain
        self.build()

    def test_prefix_terlalu_lebar(self):
        self.build()
        for wide in (["30.0.0.0/7"], ["30.0.0.0/8", "31.0.0.0/8"], ["2000::/15"]):    # /8 + /8 = /7
            with self.subTest(wide=wide):
                self.asn(100, wide)
                self.assert_config_error("terlalu lebar")

    def test_terlalu_banyak_prefix(self):
        self.asn(100, [f"31.{i // 128}.{i % 128 * 2}.0/24" for i in range(5001)])
        self.assert_config_error("5001 prefix IPv4")

    def test_ip_tumpang_tindih(self):
        self.build()
        good = copy.deepcopy(self.apps)
        self.apps[1]["grup_ip"] = "lain"
        self.assert_config_error("pesan-a dan sosial-b")
        self.apps = copy.deepcopy(good)
        del self.apps[2]["bagian_dari"]
        self.assert_config_error("kantor dan rapat-c")
        self.apps = copy.deepcopy(good)                            # bersarang, bukan prefix yang sama
        self.apps.append(app("lain", ["lain.com"], asn=[200]))
        self.asn(200, ["52.115.255.0/24"])
        self.assert_config_error("kantor dan lain")

    # ------------------------------------------------------------ v2fly

    def test_v2fly_hanya_laporan(self):
        raw = (b"# komentar\ninclude:lain\nregexp:(^|\\.)a.+\\.com$\nkeyword:abc\nyoutube\n\n"
               b"a.com\nsub.a.com @ads\nfull:x.akamaized.net @!cn\ndomain:baru.com # ket\na-palsu.com @cn\n")
        self.assertEqual(ba.v2fly_missing(raw, ["a.com"]), (["a-palsu.com", "baru.com", "x.akamaized.net"], 4))
        self.apps[0]["v2fly"] = "contoh"
        self.build()
        before = self.snapshot()
        urls = []
        lines = ba.v2fly_report(self.apps, lambda url: urls.append(url) or raw)
        self.assertEqual(urls, ["https://raw.githubusercontent.com/v2fly/domain-list-community/master/data/contoh"])
        self.assertIn("3 domain belum ada", lines[0])
        self.assertEqual(self.snapshot(), before)

    def test_v2fly_gagal_hanya_peringatan(self):
        calls = []

        def broken(url):
            calls.append(url)
            raise FeedError("unduh gagal")
        for a in self.apps:
            a["v2fly"] = "contoh"
        lines = ba.v2fly_report(self.apps, broken)
        self.assertEqual((len(lines), len(calls)), (5, 2))         # berhenti setelah dua kegagalan
        self.assertTrue(all("PERINGATAN" in l for l in lines))

    def test_kode_keluar(self):
        self.build()

        def run(get):
            with mock.patch.object(sys, "argv", ["x", "--root", str(self.root)]), \
                 mock.patch.object(ba.build, "__defaults__", (get,)), \
                 mock.patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(self.root / "ringkasan.md")}), \
                 mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                return ba.main()

        def broken(url):
            raise FeedError("unduh gagal")
        self.assertEqual(run(self.get), 0)
        self.assertIn("| pesan-a | 2 | 20 | 1 | ok |", (self.root / "ringkasan.md").read_text())
        self.assertEqual(run(broken), 1)
        (self.out / "daftar.json").write_text("[]")
        self.assertEqual(run(self.get), 1)

    # ------------------------------------------------------------ isi repo

    def test_daftar_repo_valid_dan_asn_tercatat(self):
        """aplikasi/daftar.json di repo ini lolos validasi dan semua ASN-nya ada di asn_tambahan.txt."""
        here = Path(__file__).resolve().parent
        entries = ba.read_catalog(here / "aplikasi" / "daftar.json")
        used = {a for e in entries for a in e.get("asn", [])}
        self.assertEqual(used - set(ba.bf.read_extra(here / "asn_tambahan.txt")), set())


if __name__ == "__main__":
    sys.exit(unittest.main())
