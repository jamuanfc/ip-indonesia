#!/usr/bin/env python3
"""Uji build_bad_actor.py dengan data sintetis (tanpa jaringan): python3 test_build_bad_actor.py"""
import datetime, json, sys, tempfile, unittest
from pathlib import Path

import build_bad_actor as bb
from build_feed import FeedError

TODAY = datetime.date(2026, 12, 19)


def drop(prefixes, v):
    """drop_v4/v6.json tiruan: satu objek JSON per baris + baris metadata di akhir."""
    rows = [json.dumps({"cidr": p, "sblid": f"SBL{i}", "rir": "apnic"}) for i, p in enumerate(prefixes)]
    rows.append(json.dumps({"type": "metadata", "timestamp": 1766102400, "size": 1, "records": len(prefixes)}))
    return ("\n".join(rows) + "\n").encode()


class Pengaman(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "bad_actor").mkdir()
        (self.root / "layanan").mkdir()
        (self.root / "layanan" / "Zoom_ip.csv").write_text("170.114.0.0/16\n")
        (self.root / "layanan" / "Zoom_ip_versa.csv").write_text("Zoom_ip1,ipv4-prefix,170.114.0.0/16\n")
        (self.root / "layanan" / "Zoom_url.csv").write_text("zoom.us\n")
        (self.root / "AS8075_Microsoft_Corporation.csv").write_text("20.0.0.0/11\n")
        (self.root / "bad_actor" / "sumber_otomatis.txt").write_text(
            "# komentar\nhttps://contoh.test/drop_v4.json  # v4\nhttps://contoh.test/drop_v6.json\n")
        self.v4 = [f"45.{i}.0.0/16" for i in range(10)]
        self.v6 = ["2a06:1280::/29"]
        self.manual("""
            # komentar
            202.155.80.0/22   blokir         2026-12-19  2027-03-19  RHS-PSP
            177.4.36.136/32   blokir         2026-12-19  2027-03-19  RHS-PSP  # IP tunggal
            9.176.224.0/20    blokir_pantau  2026-12-19  2027-03-19  RHS-PSP
            202.155.64.0/20   pantau         2026-12-19  2027-03-19  RHS-PSP
            2001:df0:1::/48   blokir         2026-12-19  2027-03-19  RHS-PSP
        """)

    def manual(self, body):
        (self.root / "bad_actor" / "bad_prefix_manual.txt").write_text(
            "\n".join(l.strip() for l in body.splitlines()) + "\n")

    def get(self, url):
        if "drop_v4" in url:
            return drop(self.v4, 4)
        if "drop_v6" in url:
            return drop(self.v6, 6)
        raise AssertionError(url)

    def build(self, get=None, today=TODAY):
        return bb.build(self.root, get or self.get, today)

    def read(self, name):
        return (self.root / "bad_actor" / name).read_text()

    def test_file_per_aksi_format_fortigate_dan_versa(self):
        summary, problems = self.build()
        self.assertEqual(problems, [])
        self.assertEqual(self.read("bad_prefix_blokir.csv"), "177.4.36.136/32\n202.155.80.0/22\n2001:df0:1::/48\n")
        self.assertEqual(self.read("bad_prefix_blokir_versa.csv"),
                         "bad_prefix_blokir1,ipv4-prefix,177.4.36.136/32\n"
                         "bad_prefix_blokir2,ipv4-prefix,202.155.80.0/22\n"
                         "bad_prefix_blokir3,ipv6-prefix,2001:df0:1::/48\n")
        self.assertEqual(self.read("bad_prefix_blokir_pantau.csv"), "9.176.224.0/20\n")
        self.assertEqual(self.read("bad_prefix_pantau.csv"), "202.155.64.0/20\n")  # tidak masuk file blokir
        self.assertNotIn("202.155.64.0/20", self.read("bad_prefix_blokir.csv"))
        auto = self.read("bad_prefix_otomatis.csv").split()
        self.assertEqual(len(auto), 11)
        self.assertEqual(auto[-1], "2a06:1280::/29")
        for name in ("bad_prefix_blokir.csv", "bad_prefix_otomatis.csv", "bad_prefix_gabungan.csv"):
            for line in self.read(name).splitlines():
                self.assertNotIn(" ", line)
                self.assertNotIn("#", line)                       # tanpa header/komentar/kolom lain

    def test_gabungan_berisi_semua_manual_dan_otomatis_tanpa_duplikat(self):
        self.v4.append("202.155.80.0/22")                         # juga ada di manual: ditulis sekali
        summary, problems = self.build()
        parts = set()
        for name in ("blokir", "blokir_pantau", "pantau", "otomatis"):
            parts |= set(self.read(f"bad_prefix_{name}.csv").split())
        lines = self.read("bad_prefix_gabungan.csv").split()
        self.assertEqual(sorted(lines), sorted(parts))
        self.assertEqual(len(lines), len(set(lines)))
        self.assertEqual(len(lines), 5 + 11)                      # 5 manual + 11 otomatis, 1 tumpang tindih
        self.assertEqual(lines[-1], "2a06:1280::/29")             # IPv4 dulu, lalu IPv6
        self.assertIn("202.155.64.0/20", lines)                   # entri 'pantau' ikut
        rows = [l.split(",") for l in self.read("bad_prefix_gabungan_versa.csv").splitlines()]
        self.assertEqual([r[2] for r in rows], lines)
        self.assertEqual(rows[0][0], "bad_prefix_gabungan1")
        self.assertEqual(summary["bad_prefix_gabungan.csv"], 16)

    def test_otomatis_membuang_prefix_yang_dilindungi(self):
        self.v4 += ["170.114.10.0/24", "20.1.0.0/16", "10.0.0.0/8"]
        summary, problems = self.build()
        auto = self.read("bad_prefix_otomatis.csv").split()
        for bad in ("170.114.10.0/24", "20.1.0.0/16", "10.0.0.0/8"):
            self.assertNotIn(bad, auto)
        self.assertIn("dibuang", summary["bad_prefix_otomatis.csv"])
        self.assertEqual(problems, [])

    def test_sumber_otomatis_gagal_file_lama_dipertahankan_manual_tetap_diperbarui(self):
        self.build()
        before = self.read("bad_prefix_otomatis.csv")

        def broken(url):
            raise FeedError(f"unduh gagal {url}")
        self.manual("103.194.125.29/32 blokir 2026-12-19 2027-03-19 RHS-PSP\n")
        summary, problems = self.build(broken)
        self.assertEqual(self.read("bad_prefix_otomatis.csv"), before)
        self.assertEqual(self.read("bad_prefix_blokir.csv"), "103.194.125.29/32\n")
        self.assertTrue(any("otomatis" in p for p in problems))
        combined = self.read("bad_prefix_gabungan.csv").split()  # manual baru + otomatis lama
        self.assertEqual(sorted(combined), sorted(before.split() + ["103.194.125.29/32"]))

    def test_otomatis_susut_atau_terlalu_sedikit_tidak_menulis(self):
        self.build()
        before = self.read("bad_prefix_otomatis.csv")
        self.v4 = self.v4[:5]                                   # 11 -> 6
        _, problems = self.build()
        self.assertTrue(any("susut" in p for p in problems))
        self.assertEqual(self.read("bad_prefix_otomatis.csv"), before)
        self.v4 = []                                            # sumber kosong
        _, problems = self.build()
        self.assertTrue(any("format tidak dikenali" in p for p in problems))
        self.assertEqual(self.read("bad_prefix_otomatis.csv"), before)

    def test_format_sumber_berubah_tidak_menulis(self):
        self.build()
        before = self.read("bad_prefix_otomatis.csv")
        _, problems = self.build(lambda url: b"<html>maintenance</html>\n")
        self.assertTrue(any("format tidak dikenali" in p for p in problems))
        self.assertEqual(self.read("bad_prefix_otomatis.csv"), before)

    def test_format_daftar_generik(self):
        raw = (b"# Feodo / FireHOL / Spamhaus txt / CSV\n; komentar\n// komentar\n\n"
               b"1.2.3.4\n5.6.7.0/24 ; SBL1\n8.8.4.0/24,keterangan\n9.9.9.9 | catatan\n"
               b'{"ip": "11.0.0.1"}\n{"prefix": "2a00:1::/32"}\n{"type": "metadata", "records": 6}\n')
        nets, skipped = bb.parse_list(raw, "u")
        self.assertEqual(sorted(map(str, nets)), ["1.2.3.4/32", "11.0.0.1/32", "2a00:1::/32",
                                                  "5.6.7.0/24", "8.8.4.0/24", "9.9.9.9/32"])
        self.assertEqual(skipped, 0)
        nets, skipped = bb.parse_list(b"".join(b"%d.1.1.0/24\n" % i for i in range(30, 59)) + b"1.2.3.4/8\n", "u")
        self.assertEqual((len(nets), skipped), (29, 1))        # sedikit baris rusak: dilewati
        with self.assertRaisesRegex(FeedError, "format tidak dikenali"):
            bb.parse_list(b"<html>\n<body>1.2.3.4</body>\n</html>\n", "u")

    def test_daftar_sumber_salah_menggagalkan_otomatis_saja(self):
        (self.root / "bad_actor" / "sumber_otomatis.txt").write_text("http://contoh.test/a.txt\n")
        summary, problems = self.build()
        self.assertTrue(any("https" in p for p in problems))
        self.assertTrue((self.root / "bad_actor" / "bad_prefix_blokir.csv").exists())
        self.assertFalse((self.root / "bad_actor" / "bad_prefix_otomatis.csv").exists())
        self.assertEqual(len(self.read("bad_prefix_gabungan.csv").split()), 5)  # manual saja

    def test_manual_salah_tidak_menulis_apa_pun(self):
        cases = (
            ("202.155.80.0/22 blokir\n", "tulis"),
            ("103.160.154155.0/24 pantau 2026-12-19 2027-03-19 RHS\n", "bukan prefix"),
            ("202.155.80.5/22 blokir 2026-12-19 2027-03-19 RHS\n", "bukan prefix"),
            ("10.1.0.0/16 blokir 2026-12-19 2027-03-19 RHS\n", "bogon"),
            ("36.0.0.0/8 blokir 2026-12-19 2027-03-19 RHS\n", "terlalu lebar"),
            ("1.2.3.4/32 tolak 2026-12-19 2027-03-19 RHS\n", "aksi"),
            ("1.2.3.4/32 blokir 19-12-2026 2027-03-19 RHS\n", "tanggal"),
            ("1.2.3.4/32 blokir 2026-12-19 2026-01-01 RHS\n", "sebelum"),
            ("1.2.3.4/32 blokir 2026-12-19 2027-03-19 A\n1.2.3.4/32 pantau 2026-12-19 2027-03-19 B\n", "baris 1"),
            ("170.114.5.0/24 blokir 2026-12-19 2027-03-19 RHS\n", "layanan"),
        )
        for body, why in cases:
            with self.subTest(body=body):
                self.manual(body)
                with self.assertRaisesRegex(FeedError, why):
                    self.build()
                self.assertEqual(sorted(p.name for p in (self.root / "bad_actor").iterdir()),
                                 ["bad_prefix_manual.txt", "sumber_otomatis.txt"])

    def test_manual_di_dalam_asn_tambahan_hanya_peringatan(self):
        self.manual("20.5.6.7/32 blokir 2026-12-19 2027-03-19 RHS\n")    # mis. VM Azure penyerang
        summary, problems = self.build()
        self.assertEqual(self.read("bad_prefix_blokir.csv"), "20.5.6.7/32\n")
        self.assertIn("AS8075", summary["peringatan_asn_tambahan"])
        self.assertEqual(problems, [])

    def test_lewat_tanggal_tinjau_tetap_diblokir_tetapi_run_gagal(self):
        summary, problems = self.build(today=datetime.date(2027, 3, 10))
        self.assertIn("202.155.80.0/22", summary["tinjau_dalam_14_hari"])
        self.assertEqual(problems, [])
        summary, problems = self.build(today=datetime.date(2027, 3, 20))
        self.assertIn("202.155.80.0/22", self.read("bad_prefix_blokir.csv"))
        self.assertTrue(any("lewat tanggal tinjau" in p for p in problems))

    def test_file_input_repo_valid(self):
        """bad_prefix_manual.txt dan sumber_otomatis.txt di repo ini lolos validasi."""
        here = Path(__file__).resolve().parent / "bad_actor"
        self.assertGreater(len(bb.read_manual(here / "bad_prefix_manual.txt")), 0)
        self.assertGreater(len(bb.read_sources(here / "sumber_otomatis.txt")), 0)


if __name__ == "__main__":
    sys.exit(unittest.main())
