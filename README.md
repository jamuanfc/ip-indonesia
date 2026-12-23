# ip-indonesia

Daftar prefix IP per ASN, diperbarui otomatis setiap hari pukul 05:00 WIB oleh GitHub Actions
(`.github/workflows/update.yml`). Dipakai sebagai *External Connector* (IP Address) di FortiGate
atau disalin langsung.

| File | Isi |
|---|---|
| `all_indonesia_ips.csv` | semua prefix (IPv4 lalu IPv6) yang diumumkan ASN Indonesia, satu per baris |
| `asn_indonesia.csv` | daftar ASN Indonesia: `asn,nama,jumlah_prefix` |
| `asn_dunia.csv` | daftar semua ASN dunia (~120 rb): `asn,nama,negara,jumlah_prefix`, untuk mencari nomor ASN |
| `AS<nomor>_<Nama>.csv` | prefix satu ASN, hanya untuk ASN yang ditulis di `asn_tambahan.txt` |
| `<nama>_versa.csv` | pasangan setiap file prefix di atas dalam format *address file* Versa, isinya sama |
| `asn_tambahan.txt` | daftar ASN tambahan (negara mana pun), diisi pemilik repo |

URL untuk FortiGate: `https://raw.githubusercontent.com/jamuanfc/ip-indonesia/master/all_indonesia_ips.csv`

## Format Versa

Setiap file prefix (`all_indonesia_ips.csv` dan `AS<nomor>_<Nama>.csv`) punya pasangan `..._versa.csv`
yang langsung bisa diunggah di Versa Director (*Objects & Connectors > Objects > Custom Objects > Address Files*):

```
AS8075_Microsoft_Corporation1,ipv4-prefix,1.186.0.0/16
AS8075_Microsoft_Corporation2,ipv4-prefix,2.58.103.0/24
AS8075_Microsoft_Corporation1333,ipv6-prefix,2a14:f180:130b::/48
```

Nama objek = nama file + nomor urut; IPv6 memakai `ipv6-prefix`. Menambah ASN di `asn_tambahan.txt`
otomatis membuat kedua file (polos + versa). Mengunggah file dengan nama yang sama di Director
menggantikan seluruh isi file lama.

## Sumber data (data publik RIPE NCC, 3 unduhan per jalan)

- ASN dunia + nama + negara: <https://ftp.ripe.net/ripe/asnames/asn.txt> (negara `ID` = ASN Indonesia)
- Tabel BGP gabungan RIPE RIS: `riswhoisdump.IPv4.gz` / `.IPv6.gz` (prefix -> ASN asal); rute yang
  hanya dilihat 1 peer RIS dibuang (derau), bogon dan prefix lebih lebar dari /8 (IPv4) atau /16 (IPv6) ditolak.

## Menambah ASN

1. Cari nomor ASN di `asn_dunia.csv`: buka file itu -> tombol *Raw* -> Ctrl+F nama organisasinya
   (mis. `Zoom`). File ini terlalu besar untuk tampilan tabel GitHub, jadi pakai *Raw*. Pilih baris dengan
   `jumlah_prefix` lebih dari 0; `0` = ASN itu sedang tidak mengumumkan prefix, file-nya belum dibuat.
   Satu organisasi bisa punya beberapa ASN (mis. per negara): tambahkan semua yang relevan.
2. Buka `asn_tambahan.txt` -> ikon pensil -> tulis nomor ASN satu per baris (mis. `8075`) -> *Commit changes*.
   Workflow langsung berjalan; sekitar dua menit kemudian `AS8075_Microsoft_Corporation.csv` tersedia.
   Menghapus baris = file ASN itu ikut dihapus pada jalan berikutnya.

## Layanan (URL + IP per aplikasi)

Selain per ASN, feed juga bisa dibuat per layanan dari daftar resmi vendornya. Workflow terpisah
(`.github/workflows/update_layanan.yml`, setiap hari 05:20 WIB, skrip `build_layanan.py`), jadi
feed ASN di atas tidak terpengaruh bila feed layanan gagal.

1. Buka `layanan_tambahan.txt` -> ikon pensil -> tulis `Nama URL` satu per baris, mis.
   `Microsoft365 https://learn.microsoft.com/en-us/microsoft-365/enterprise/urls-and-ip-address-ranges?view=o365-worldwide`
   -> *Commit changes*.
2. Sekitar satu menit kemudian folder `layanan/` berisi empat file (vendor yang hanya menerbitkan IP:
   dua file `_ip` saja):

| File | Isi | Dipakai di |
|---|---|---|
| `<Nama>_url.csv` | domain, wildcard apa adanya (`*.teams.microsoft.com`) | FortiGate *External Connector* tipe *Domain Name* |
| `<Nama>_ip.csv` | prefix IPv4 lalu IPv6 | FortiGate *External Connector* tipe *IP Address* |
| `<Nama>_url_versa.csv` | `string,<fqdn>,trustworthy`; domain wildcard jadi `patterns,<regex>,trustworthy` | Versa *URL Category* (unggah file) |
| `<Nama>_ip_versa.csv` | `<Nama>_ip1,ipv4-prefix,<prefix>` | Versa *Address Files* |

Folder `layanan/` juga berisi dua file JSON untuk aplikasi lain (mis. panel di server lokal), diperbarui
setiap run dan hanya di-commit bila isinya berubah:

| File | Isi |
|---|---|
| `layanan/sumber.json` | sumber yang didukung: `nama`, `url`, `domain` (ada daftar domain atau hanya IP), `keterangan`, `baris` (baris siap tempel ke `layanan_tambahan.txt`) |
| `layanan/status.json` | hasil terakhir tiap layanan di `layanan_tambahan.txt`: `nama`, `sumber`, `status` (`ok`/`gagal`), `pesan`, `jumlah_url`, `jumlah_ip`, `dilewati`, `file` |

Contoh regex Versa: `*.protection.outlook.com` ->
`patterns,([^/]*\\.)?protection\\.outlook\\.com(/.*)?$,trustworthy`: cocok dengan `protection.outlook.com` dan
semua subdomainnya (`\` ditulis `\\` sesuai aturan Versa).

Tiap URL harus dikenali oleh *adapter* di `build_layanan.py` yang mengambil data dari sumber resmi
yang bisa dibaca mesin, bukan dari HTML halaman. URL yang belum punya adapter membuat run gagal
dengan pesan "sumber belum didukung". Yang sudah didukung (URL lengkapnya ada di `layanan_tambahan.txt`):

- **Microsoft 365** (worldwide): halaman di atas -> web service resmi `endpoints.office.com`, semua endpoint
  (semua kategori dan service area).
- **Zoom**: `https://support.zoom.com/hc/en/article?id=zm_kb&sysparm_article=KB0060548` -> semua domain dan IP
  di tabel firewall artikel itu (termasuk domain pihak ketiga yang dicantumkan Zoom, mis. `gstatic.com` dan
  server CRL/OCSP sertifikat). File `assets.zoom.us/docs/ipranges/ZoomApps.txt` sengaja tidak dipakai: isinya
  ~1.700 IP CloudFront yang dipakai bersama banyak situs lain.
- **Webex**: artikel *Network Requirements for Webex Services* -> domain (kolom pertama) dan IP dari tabelnya,
  kecuali tabel riwayat revisi (berisi IP lama yang sudah dihapus).
- **GitHub**: API resmi `api.github.com/meta` -> IP semua layanan dan objek `domains`. IP runner GitHub Actions
  tidak dipakai (ribuan range Azure yang dipakai bersama).
- **Atlassian**: artikel *IP addresses and domains for Atlassian cloud products* (domain) + JSON resmi
  `ip-ranges.atlassian.com` (IP). Atlassian Government Cloud (AS) tidak diambil.

Hanya IP (vendor tidak menerbitkan daftar domain yang bisa dibaca mesin):

- **Google**: `goog.json` dikurangi `cloud.json`, sesuai anjuran Google: IP semua layanan Google (Search,
  Workspace, YouTube, ...) tanpa IP pelanggan Google Cloud. Tidak ada daftar khusus Workspace.
- **Okta**: JSON resmi, semua *cell* (cell org Anda tidak diketahui skrip).
- **Salesforce**: JSON resmi `ip-ranges.salesforce.com`, semua region.
- **Cloudflare_InboundOnly**: IP proxy Cloudflare. **Hanya untuk mengizinkan trafik MASUK** dari Cloudflare
  ke server Anda: IP ini dipakai bersama jutaan situs, jadi jangan dipakai sebagai allowlist keluar.
- **Zscaler**: `config.zscaler.com` untuk cloud di URL (`zscaler.net`, `zscalertwo.net`, ...): Cloud
  Enforcement Node Ranges semua kota + svpnIPs + range *future* yang dianjurkan Zscaler.

## Bad prefix (IP/prefix terkait bad actor)

Folder `bad_actor/`, workflow terpisah (`.github/workflows/update_bad_actor.yml`, setiap hari 05:40 WIB,
skrip `build_bad_actor.py`). Format hasilnya sama dengan file prefix ASN: satu prefix per baris (polos) +
pasangan `_versa.csv`.

| File | Diisi | Isi / dipakai di |
|---|---|---|
| `bad_prefix_manual.txt` | tangan | **input**, bukan feed (FortiGate akan menolak isinya): `<prefix> <aksi> <ditambahkan> <tinjau> <sumber>` |
| `sumber_otomatis.txt` | tangan | **input**: satu URL daftar IP/prefix publik per baris (bawaan: Spamhaus DROP v4 + v6) |
| `bad_prefix_blokir.csv` | skrip | entri manual `blokir` -> policy **deny** |
| `bad_prefix_blokir_pantau.csv` | skrip | entri manual `blokir_pantau` -> policy **deny** terpisah, mudah dimatikan bila ada dampak |
| `bad_prefix_pantau.csv` | skrip | entri manual `pantau` -> **jangan** dipakai untuk deny: policy allow + log |
| `bad_prefix_otomatis.csv` | skrip | gabungan semua URL di `sumber_otomatis.txt` -> policy **deny** |
| `bad_prefix_gabungan.csv` | skrip | semua file di atas (3 aksi manual + otomatis), tanpa duplikat. Berisi entri `pantau`, jadi kalau dipakai untuk **deny**, entri `pantau` ikut terblokir |

URL untuk FortiGate (contoh): `https://raw.githubusercontent.com/jamuanfc/ip-indonesia/master/bad_actor/bad_prefix_blokir.csv`

**Urutan policy:** banyak prefix bad actor ada di dalam `all_indonesia_ips.csv`. Policy deny bad prefix
harus berada **di atas** policy allow Indonesia. Kalau tidak, trafik dari prefix itu tetap diizinkan.

Menambah entri manual: buka `bad_prefix_manual.txt` -> ikon pensil -> tambah baris, mis.
`103.194.125.29/32  blokir  2026-12-19  2027-03-19  RHS-PSP  # catatan` -> *Commit changes*.
IP tunggal ditulis `/32` (IPv6 `/128`). Sekitar satu menit kemudian file hasil diperbarui.
Menambah sumber otomatis: tambah URL di `sumber_otomatis.txt`. Format yang dibaca generik: IP/CIDR per baris
(komentar `#`/`;`, kolom lain setelah spasi/koma/`;` diabaikan) atau JSON per baris `{"cidr": ...}`.
Pilih hanya daftar yang *false positive*-nya rendah.

Pengaman feed bad prefix:
- Entri manual yang salah (format, prefix tidak valid, bogon, lebih lebar dari /16 untuk IPv4 atau /32 untuk
  IPv6, duplikat, tanggal salah) atau yang mengenai IP layanan di `layanan/` membuat run gagal, dan tidak
  ada file yang diubah. Entri di dalam prefix ASN `asn_tambahan.txt` hanya diberi peringatan (mis. IP Azure
  penyerang).
- Entri otomatis yang mengenai IP layanan atau prefix ASN tambahan dibuang dan dicatat di ringkasan run.
- Kalau sebuah sumber otomatis gagal diunduh, lebih dari 10% barisnya bukan IP/prefix, atau gabungannya susut
  lebih dari 25%, `bad_prefix_otomatis.csv` tidak diubah (file manual tetap diperbarui, `bad_prefix_gabungan.csv`
  memakai isi otomatis yang lama) dan run gagal (email).
- Entri yang lewat tanggal `tinjau` tetap diblokir (tidak dilepas diam-diam), tetapi run gagal (email) sampai
  barisnya diperpanjang, diubah, atau dihapus. Entri yang jatuh tempo dalam 14 hari dicantumkan di ringkasan run.

Uji: `python3 test_build_bad_actor.py`.

## Katalog aplikasi

Folder `aplikasi/`, workflow terpisah (`.github/workflows/update_aplikasi.yml`, setiap hari 05:50 WIB, skrip
`build_aplikasi.py`). Per aplikasi (WhatsApp, TikTok, Zoom, ...) ada domain inti + IP + satu indeks JSON, untuk
dibaca aplikasi lain: aturan jalur, blokir, QoS, analitik trafik. IP-nya diambil dari hasil feed di atas.

| File | Isi |
|---|---|
| `aplikasi/daftar.json` | **input**, diisi tangan: satu entri per aplikasi |
| `aplikasi/<kode>_domain.csv` | dua baris per domain: `contoh.com` dan `*.contoh.com` |
| `aplikasi/<kode>_ip.csv` | prefix IPv4 lalu IPv6, yang bersebelahan digabung; tidak ada bila aplikasi tanpa sumber IP |
| `aplikasi/<kode>_domain_versa.csv`, `aplikasi/<kode>_ip_versa.csv` | pasangan format Versa (*URL Category* dan *Address Files*) |
| `aplikasi/katalog.json` | indeks semua aplikasi, untuk dibaca program |

URL indeks: `https://raw.githubusercontent.com/jamuanfc/ip-indonesia/master/aplikasi/katalog.json`

### Menambah aplikasi

1. Pastikan tiap domain memang milik aplikasi itu (dokumentasi resmi vendor atau data pendaftaran domain).
2. Bila aplikasinya punya ASN sendiri: tambahkan ASN-nya di `asn_tambahan.txt` dan tunggu `AS<nomor>_*.csv` dibuat.
   ASN yang belum punya berkas hanya memunculkan peringatan; IP-nya menyusul pada jalan berikutnya.
3. Tambahkan entri di `aplikasi/daftar.json` -> *Commit changes*. Workflow langsung berjalan.
   Menghapus entri = berkas aplikasi itu ikut dihapus.

| Kolom `daftar.json` | Wajib | Arti |
|---|---|---|
| `kode` | ya | huruf kecil, angka, `-`; dipakai sebagai nama berkas |
| `nama` | ya | nama untuk ditampilkan |
| `kelompok` | ya | `rapat`, `pesan`, `sosial`, `video`, `belanja`, atau `kerja` |
| `domain` | ya | domain inti tanpa `*.`; subdomain selalu ikut |
| `pakai` | ya | `{"jalur": ..., "blokir": ..., "analitik": ...}`: kegunaan yang disarankan, `true`/`false` |
| `asn` | | nomor ASN; IP dari `AS<nomor>_*.csv` |
| `ip_dari` | | berkas prefix yang sudah ada, mis. `layanan/Zoom_ip.csv` |
| `m365_id` | | id endpoint dari `endpoints.office.com` |
| `grup_ip` | | aplikasi dengan `grup_ip` sama memakai IP yang sama: IP-nya **tidak bisa** membedakan aplikasinya |
| `bagian_dari` | | kode aplikasi induk yang IP-nya mencakup IP aplikasi ini (mis. `teams` di dalam `microsoft365`): taruh aturan aplikasi ini **di atas** aturan induknya |
| `v2fly` | | nama berkas pembanding di v2fly/domain-list-community |
| `catatan` | | keterangan untuk pemakai |

Kolom `katalog.json`: `versi_format` (sekarang `1`), lalu per aplikasi `kode`, `nama`, `kelompok`, `grup_ip`,
`bagian_dari`, `pakai`, `catatan` (sama dengan di atas; `null` = tidak diisi), `jumlah_domain`, `jumlah_ipv4`,
`jumlah_ipv6`, `berkas` (per jenis `domain`, `domain_versa`, `ip`, `ip_versa`: `nama` dan `sha256`), dan `status`
(`gagal` = berkasnya masih isi lama). Tidak ada jam pembuatan, supaya commit hanya dibuat bila isi berubah.

### Batasnya

- **Server cache di ISP dan CDN tidak ada di daftar IP.** Netflix, YouTube, TikTok, dan Meta menaruh server di
  jaringan ISP atau memakai CDN pihak ketiga, dengan IP milik ISP/CDN itu. Daftar IP saja tidak mencakup semua trafik.
- **Blokir WhatsApp pakai domain, bukan IP.** IP Meta dipakai bersama WhatsApp, Instagram, dan Facebook
  (`grup_ip` `meta`): memblokir IP-nya memutus ketiganya.
- YouTube dan Tokopedia hanya punya domain. IP Google dipakai bersama semua layanan Google.
- Domain inti bukan allowlist lengkap: domain pihak ketiga yang dibutuhkan aplikasi (sertifikat, CDN, login) tidak
  dimasukkan. Untuk allowlist Microsoft 365, Zoom, dan Webex pakai `layanan/<Nama>_url.csv`.

### Pengaman katalog

- Sumber gagal, atau IP susut lebih dari 10% (jumlah alamat, atau jumlah prefix bila alamatnya juga berkurang):
  berkas lama aplikasi itu dipertahankan, aplikasi lain tetap diperbarui, dan run gagal (email). Bila susutnya
  memang disengaja (mis. menghapus satu ASN), hapus `aplikasi/<kode>_ip.csv` di commit yang sama.
- Kesalahan di `daftar.json` membuat run gagal dan tidak ada berkas yang berubah: format salah, satu domain (atau
  induknya) ada di dua aplikasi, domain yang dipakai bersama (`google.com`, `cloudfront.net`, ...), prefix lebih
  lebar dari /8 (IPv6: /16), lebih dari 200 domain atau 5.000 prefix IPv4, atau IP dua aplikasi tumpang tindih
  tanpa `grup_ip` yang sama atau `bagian_dari`.
- ASN di `asn_tambahan.txt` juga menjadi prefix terlindungi di feed bad prefix: entri otomatis yang mengenainya
  dibuang, entri manual hanya diberi peringatan.

Uji: `python3 test_build_aplikasi.py`.

### Pembanding v2fly

Ringkasan run mencantumkan domain di [v2fly/domain-list-community](https://github.com/v2fly/domain-list-community)
(lisensi MIT, hak cipta para kontributornya) yang belum ada di daftar kita. Ini **hanya laporan**, tidak pernah
ditambahkan otomatis: daftar itu juga memuat domain salah ketik dan domain pihak lain. Periksa pemiliknya sebelum
menambahkan.

## Pengaman

Bila sumber gagal diunduh atau terlalu kecil, hasil terlalu sedikit, atau prefix Indonesia susut lebih
dari 10% dibanding hari sebelumnya, tidak ada file yang diubah: run ditandai gagal dan GitHub mengirim
email ke pemilik repo. Commit hanya dibuat bila isi berubah. Uji: `python3 test_build_feed.py`.
Feed layanan memakai pengaman yang sama (sumber gagal atau rusak, hasil terlalu sedikit, daftar URL atau IP
susut lebih dari 10%), per layanan: file layanan yang gagal tidak diubah, layanan lain tetap diperbarui,
dan run tetap ditandai gagal (email). Uji: `python3 test_build_layanan.py`.
