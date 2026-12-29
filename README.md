# Curse of Aros 1.60.2 — Protocol Reverse Engineering & Network Tooling

Repo ini berisi hasil reverse engineering protokol jaringan **Curse of Aros 1.60.2** (client Android asli, server `135.125.183.79:21539`), proxy MITM tanpa root/patch APK, parser paket, alat walk, pelacak boost world, ekstraksi item database, dan eksperimen companion app.

Pendekatan utama: **network-only**. APK asli tetap utuh dan login Google tetap aman; traffic game dialihkan lewat PCAPdroid SOCKS5 ke proxy di laptop yang mendekripsi/mengenkripsi ulang stream ISAAC, lalu bisa membaca state, mengedit state lokal, atau menginjeksi frame C2S/S2C lewat control port.

> Catatan: `cheat/README.md` adalah dokumentasi jalur lama berbasis Frida (root/repackage). Jalur yang dipakai dan diverifikasi di repo ini adalah proxy jaringan (`cheat/mitm_proxy.py`), tanpa patch APK dan tanpa root.

## Daftar isi

- [Arsitektur](#arsitektur)
- [Struktur repo](#struktur-repo)
- [Setup PCAPdroid + proxy](#setup-pcapdroid--proxy)
- [Pemakaian tool](#pemakaian-tool)
- [Temuan protokol](#temuan-protokol)
- [Boost world](#boost-world)
- [Inventory dan item database](#inventory-dan-item-database)
- [Walking animation dan anti-ban](#walking-animation-dan-anti-ban)
- [Yang belum terpecahkan](#yang-belum-terpecahkan)
- [Yang tidak di-commit](#yang-tidak-di-commit)
- [Batasan dan etika](#batasan-dan-etika)

## Arsitektur

```
HP (Curse of Aros APK asli, signature utuh)
  │  Wi-Fi sama dengan laptop
  │  PCAPdroid 2.0.5:
  │    - TLS decryption OFF
  │    - SOCKS5 redirection ON
  │    - auth OFF
  │    - app filter = com.bitgate.curseofaros
  ▼
Laptop 192.168.100.15:8050  (SOCKS5 listener)
  │
  ├── cheat/mitm_proxy.py
  │     - deteksi koneksi game: frame pertama op=1 (HELLO)
  │     - handshake/login: seed ISAAC dari LOGIN_OK dengan SEED_ADD
  │     - relay dua arah, decrypt C2S/S2C, logging ke mitm_session.jsonl
  │     - control JSON line di 127.0.0.1:8061
  │     - parser state: entity S2C 101/102/103, inventory 500, boost 940/920,
  │       clock 417, dll.
  │
  └── control clients:
        cheat/mitm_ctl.py      status/where/npcs/players/walk/inject/...
        cheat/walkstream.py    stream C2S 100 + 105 + S2C 102
        cheat/boost_now.py     baca state boost world dari log/state
        cheat/boost_watch.py   watcher live S2C 940/920/607/417
        cheat/pdetail.py       ekstraksi detail player S2C 101
```

Kenapa tidak patch APK: key/signature game di-generate server BitGate; re-sign APK membuat client tidak cocok. Proxy mempertahankan APK dan login asli.

## Struktur repo

```
.
├── README.md                       dokumen ini
├── .gitignore
├── cheat/
│   ├── mitm_proxy.py               SOCKS5 + ISAAC MITM proxy + control port (inti)
│   ├── mitm_ctl.py                 CLI kontrol proxy (JSON line 127.0.0.1:8061)
│   ├── walkstream.py               walk bertahap via inject C2S 100/105 + S2C 102
│   ├── walk.py                     walk sederhana (stream op100)
│   ├── boost_now.py                status boost world saat ini / --watch
│   ├── boost_watch.py              watcher boost per-world dari log
│   ├── pdetail.py                  ekstraksi record player S2C 101
│   ├── selftest_mitm.py            self-test loopback proxy + mock server/client
│   ├── _analyze101.py              analisis pola record S2C 101
│   ├── aros_cheat.js               agen Frida (jalur alternatif/legacy)
│   ├── cheat_cli.py                CLI Frida (jalur alternatif/legacy)
│   ├── README.md                   dokumentasi jalur Frida (legacy)
│   └── screen.png                  screenshot referensi
├── extract/
│   ├── aros_proto/aros_proto/             proto awal (isaac, codec, proxy, opcodes)
│   └── aros_proto_updated/aros_proto/     proto yang dipakai mitm_proxy.py
│       ├── isaac.py, codec.py, proxy.py
│       ├── pcap_to_jsonl.py, extract.py, fetch_worlds.py, build_doc.py
│       ├── opcodes.json, selftest.py, README.md
│       └── frida/aros_hooks.js
├── data/
│   ├── item_db.json                1557 item: id, nama, dsb.
│   └── state_snapshot.json         snapshot state (posisi/entity/inventory)
├── companion/
│   ├── AndroidManifest.xml, build.sh
│   ├── res/…
│   ├── src/com/kai/aroscompanion/  overlay/aksesibilitas eksperimen
│   └── s1.png, s2.png              screenshot UI eksperimen
└── (tidak di-commit) log capture, APK, decompiled, build, keystore
```

## Setup PCAPdroid + proxy

1. Pastikan HP dan laptop satu Wi-Fi. Cek IP laptop:

   ```bash
   hostname -I
   # contoh: 192.168.100.15
   ```

2. Di HP, buka PCAPdroid 2.0.5:
   - `Settings -> SOCKS5 proxy`: host = IP laptop, port = `8050`, auth OFF.
   - `TLS decryption`: **OFF**.
   - App filter: `com.bitgate.curseofaros`.
   - Mulai capture.

3. Di laptop:

   ```bash
   cd cheat
   python3 mitm_proxy.py --socks 0.0.0.0:8050 --ctl 127.0.0.1:8061 --log mitm_session.jsonl
   ```

   Output awal kira-kira:

   ```
   SOCKS5 listening on 0.0.0.0:8050, control on 127.0.0.1:8061, log=mitm_session.jsonl
   game conn=1 -> 135.125.183.79:21539 (MITM)
   ```

4. Login game seperti biasa. Koneksi non-game (Firebase/HTTPS) diteruskan apa adanya; hanya koneksi yang frame pertamanya `op=1 (HELLO)` yang di-MITM.

5. Cek dari laptop:

   ```bash
   python3 mitm_ctl.py status
   python3 mitm_ctl.py where
   python3 mitm_ctl.py npcs --radius 400 --limit 20
   python3 mitm_ctl.py players
   python3 mitm_ctl.py frames -n 30
   python3 mitm_ctl.py plain -n 20
   ```

   `where` mengembalikan `self_id`, posisi lokal client, posisi server terakhir, jumlah NPC/player, dan `parse_err`.

Catatan: `boost_now.py`/`boost_watch.py` menggunakan path state default `/home/adit/.hermes/cache/scratch/boost_watch.json` (lingkungan asli tempat tool dibuat). Jika dijalankan di mesin lain, sesuaikan konstanta `STATE` di kedua file atau buat direktori tersebut.

## Pemakaian tool

### Control CLI (`mitm_ctl.py`)

```bash
python3 mitm_ctl.py status
python3 mitm_ctl.py where
python3 mitm_ctl.py npcs --radius 400
python3 mitm_ctl.py players
python3 mitm_ctl.py frames -n 30
python3 mitm_ctl.py plain -n 30

# stream walk (C2S op100 + op105, opsional S2C 102)
python3 mitm_ctl.py walk 4500 4497 --step 2.7 --interval 0.05 --max-seconds 20
python3 mitm_ctl.py tele 4500 4497          # C2S op100 sekali (raw; hati-hati teleport)
python3 mitm_ctl.py move 3                  # C2S op105 arah 0=N 1=E 2=S 3=W
python3 mitm_ctl.py target 12345            # C2S op420 target NPC
python3 mitm_ctl.py target 4695956 --player
python3 mitm_ctl.py say halo
python3 mitm_ctl.py claim
python3 mitm_ctl.py inject c2s 100 4591bfcf458c8852
python3 mitm_ctl.py inject s2c 102 ...
```

### Walk stream (`walkstream.py`)

```bash
python3 walkstream.py 4507.87 4497.04
python3 walkstream.py 4507.87 4497.04 --speed 55 --interval 0.05 --jitter 0.10
python3 walkstream.py 4507.87 4497.04 --no-s2c   # hanya inject C2S (posisi layar tidak ikut di-set)
```

Default mengikuti profil client asli:

- speed `55` unit/s, jitter kecepatan `±12%`, interval `0.05` s dengan jitter `±10%`.
- deadband C2S 100: kirim hanya jika `|dx| > 2.0` atau `|dy| > 2.0` dari posisi terakhir terkirim.
- arah C2S 105 memakai sektor 35° (`0=N, 1=E, 2=S, 3=W`), dikirim hanya saat arah berubah.
- jika `--s2c` aktif, proxy menginjeksi S2C 102 untuk memindahkan actor self di layar lokal; ini yang membuat tampilan lokal terlihat melompat/blink karena `k2()` set posisi langsung. Untuk animasi native, gunakan keyboard emulation di bawah.

### Keyboard emulation (animasi native)

Client membaca keyboard di `act()` self: `Gdx.input.isKeyPressed` untuk `A` (29), `D` (32), `W` (51), `S` (47), dan panah `UP/DOWN/LEFT/RIGHT` (19–22). Jika tombol ditahan, client sendiri yang jalan, `e2()` (walk sprite) terpanggil, dan client sendiri mengirim C2S 100/105 natural.

Android 16 (SDK 36) mendukung `--duration`:

```bash
# tahan tombol A (kiri) 1.2 detik — ini key event, bukan tap/touch
adb shell input keyboard keyevent --duration 1200 KEYCODE_A

# contoh lain
adb shell input keyboard keyevent --duration 800 KEYCODE_D
adb shell input keyboard keyevent --duration 800 KEYCODE_W
adb shell input keyboard keyevent --duration 800 KEYCODE_S
```

Hasil tes terverifikasi (device terhubung via adb, proxy conn 4 aktif):

- `KEYCODE_A` ditahan `1200 ms`: posisi client `(4507.87, 4497.04)` → `(4447.79, 4497.04)`, jarak `57.6` unit (~50 unit/s).
- Client mengirim 24 paket C2S 100 natural selama gerakan.
- Tidak ada koreksi S2C 102 dari server setelah gerakan.
- Karena gerakan lewat cabang keyboard, animasi jalan native (`e2()`) aktif di layar HP; tidak ada blink.

Untuk diagonal, dua key event yang ditahan bersamaan belum diuji; cara termudah adalah menggabungkan dua perintah adb background atau memakai `scrcpy --keyboard=uhid` (virtual HID keyboard, butuh adb juga).

### Boost (`boost_now.py` / `boost_watch.py`)

```bash
python3 boost_watch.py                # watch live log (tulis state)
python3 boost_watch.py --from-log 0   # replay seluruh log lalu watch
python3 boost_now.py                  # status world/conn sekarang
python3 boost_now.py --watch          # refresh tiap detik
```

## Temuan protokol

### Framing dan enkripsi

- TCP ke `135.125.183.79:21539`; frame: panjang `u32` + `u16 opcode` + payload.
- Koneksi game diawali C2S `op=1 HELLO`; server membalas `op=2 LOGIN_OK` berisi seed (4 int) untuk stream ISAAC.
- Arah C2S dan S2C memakai seed berbeda; `SEED_ADD` di `codec.py`. Semua payload setelah handshake didekripsi/dienkripsi ulang oleh proxy.
- `opcodes.json` berisi tabel nama opcode hasil ekstraksi.

### Opcode penting

| Arah | Op | Isi / fungsi |
|---|---|---|
| C2S | 100 | Posisi self `>2f` (x, y). Client hanya kirim saat displacement > 2.0. |
| C2S | 105 | Arah gerak `>B`: `0=N, 1=E, 2=S, 3=W` (sektor 35°), hanya saat arah berubah. |
| C2S | 403 | Pickup item (contoh payload teramati `00000000002521dd00`). |
| C2S | 420 | Target attack: `byte type + int id` (NPC/player), clear `00 ffffffff`. |
| C2S | 511 | Drop item: `byte slot`. |
| C2S | 605 | Chat. |
| C2S | 9001 | Command string (mis. `tele x y`). |
| S2C | 101 | Record player lain: bit0 = moveTo (x,y float), bit2 = facing (subtype 4, direction byte), chat, dll. |
| S2C | 102 | Update self `>iffh` (id, x, y, dir) — `k2()` set posisi langsung, hapus target `t0`. |
| S2C | 103 | Record NPC (id `0x26xxxx`). |
| S2C | 202 | Aksi/pose entity. |
| S2C | 417 | Clock sync (`client_ms`, `server_ms`), tiap ~60 s. |
| S2C | 500 | Inventory: `u16 slotCount`, per slot `i16 itemId` (-1 kosong) + `i64 qty`, lalu `i64 gold`, `i32 shard`. |
| S2C | 518 | Container 400 slot (mis. index 0 Magic Gift lv5, index 2 Melee Gift lv5). |
| S2C | 528 | Unlock list (93 id) — belum di-map. |
| S2C | 607 | Pesan login, mis. `"This World has a +50% XP boost active, gifted by Smit"`. |
| S2C | 920 | Data boost tambahan. |
| S2C | 940 | Key-value boost: `u16 ns=8`, lalu 8×(`u16 key`, `u16 strlen`, string). |

### Entity tracking

- Self id saat pengujian: `4695956`.
- S2C 101 untuk self hanya berisi facing + chat (1.088 facing, 43 chat) dan **tidak pernah** moveTo; 329.318 record moveTo tercatat untuk player lain (id 4.6–4.7 juta).
- Observer melihat player lain berjalan melalui S2C 101 moveTo → `O1(x,y)` → `t0` → interpolasi `P1()/h2()` → `e2()` (walk sprite), lalu `d2()` (idle) saat sampai. NPC memakai S2C 103.
- Untuk self, `act()` hanya memanggil `e2()` jika ada vektor joystick lokal (`util/d.f/g`) atau tombol keyboard yang ditekan. Tidak ada paket S2C yang menyetel input joystick/`H0`.

## Boost world

State boost **per world**, bukan global akun:

- S2C 940 ns8 key 1 = `"Smit"` (pemberi), key 2 = `"boost_disabled"`, key 9 = `"Smit"` + 9 byte ekstra `0089672e0e015f01e601` (belum didekode), key 10 = `"This world is ..."`, key 11 = label HUD:

  ```
  Boost: [#ffff00]+50% XP[]
  Time left: [#90f0ff]51m[]
  ```

- S2C 417 memberi jam server untuk mengonversi label menit ke waktu WIB.
- S2C 607 saat login hanya konfirmasi teks; data realtime datang dari S2C 940/920 lewat TCP push.

### Cara mendapat expiry exact

Label HUD hanya floor menit. Dengan menangkap dua klik Boost Info yang terpisah 0,6 detik tepat saat menit turun (rollover):

```
22:22:51.4  "53m"
22:22:51.99 "52m"   -> sisa 51m-an, batas expiry di dalam jendela [22:22:51.99 + 51m, +52m)
```

Hasil pada capture 28 Des 2026: expiry `23:15:51.617 WIB` dengan window `23:15:51.244 .. 23:15:51.990` (lebar 0,75 s), boost `+50% XP`, giver `Smit`. Ini bukan angka `~time`; batasnya berasal dari rollover label + floor per menit + jam server S2C 417.

Status world saat pengujian:

| World / conn | Waktu server | Boost |
|---|---|---|
| World 1 conn 1 | ~22:24 | `+50% XP`, Smit, expiry 23:15:51.617 WIB |
| World 2 conn 2 (pindah 22:36:47) | 22:36 | tidak ada data boost (server tidak kirim 607/940/920) |
| World 1 conn 3 (login 22:39:46) | 22:39 | tidak ada data boost di login itu |
| World 3 conn 4 (login 22:42:40) | 22:42:40 | `+50% XP`, Smit, expiry 23:15:51.617 WIB, sisa 33m11s, 607 login aktif |

Karena itu `boost_watch.py` meng-key state berdasarkan World (dari pesan `playing on World N`) agar pindah world tidak memakai expiry world lain.

## Inventory dan item database

- S2C 500 memuat 36 slot; saat pengujian 15 terisi, gold 336, shard 0:

  ```
  0:122 Pine logs x1           8:1126 Fishing Chest x1
  1:444 Cooked Anchovies x1    9:645 Ignite tome x1
  2:227 Bronze Axe x1         10:39 Bronze Cap x1
  3:422 Salt x1               11:21 Broken Wooden Sword x1
  4:367 Bronze Rod x1         12:395 Grasshopper x3
  5:98 Bronze Pickaxe x1       13:1181 Bat Eye x1
  6:22 Bronze Sword x1        14:1 Potion x283
  7:22 Bronze Sword x1
  ```

- Nama item diambil dari `assets.zip` → `items.bit` (XOR key `-182759125`), menghasilkan `data/item_db.json` berisi 1557 item; bukan dari S2C 817.
- Drop C2S 511 slot → pickup C2S 403 → S2C 414 → S2C 500 refresh.
- Package/session log berukuran besar (>32 MB) bisa memiliki payload terpotong 96 byte bila parser lama dipakai; versi `mitm_proxy.py` sekarang memakai parser penuh dan logging longgar.

## Walking animation dan anti-ban

### Fakta gerakan

- C2S 100: posisi `>2f`; deadband client asli: kirim hanya jika `|dx| > 2.0` atau `|dy| > 2.0`.
- Profil 11.643 frame C2S 100 natural: langkah median `2.72` unit, interval median `50.0 ms` (p25 44.5, p75 55.1), kecepatan median `55.3` unit/s (p25–p75 47–67).
- C2S 105: 1.940 frame vs 11.643 frame posisi; byte arah `0=N, 1=E, 2=S, 3=W`; sektor 35°, bukan 45°.
- Server membroadcast gerakan pemain lain lewat S2C 101 → observer melihat animasi jalan (`e2()`) dan idle (`d2()`).
- Untuk self, S2C 102 (`k2()`) memindahkan actor langsung tanpa interpolasi dan menghapus target `t0`; tidak ada handler S2C yang memberi input joystick lokal.

### Kenapa injeksi network membuat blink

`walkstream.py` mengirim C2S 100 tiap ~50 ms (langkah ~2.7 unit) dan menginjeksi S2C 102 lokal agar layar ikut bergerak. `k2()` memindahkan actor self langsung per langkah, dan sinkronisasi server (S2C 102) bisa menarik posisi di tengah jalan, sehingga tampak seperti blink/lompat cepat. Observer lain tetap melihat gerakan wajar karena mereka menerima S2C 101 moveTo/interpolasi, tetapi layar sendiri tidak memanggil `e2()`.

### Solusi animasi native: keyboard emulation

Karena `act()` self mengecek `Gdx.input.isKeyPressed` (WASD/arrow), cukup kirim hardware key event lewat adb:

```bash
adb shell input keyboard keyevent --duration 1200 KEYCODE_A
```

Ini **bukan tap/touch**: key event masuk ke input stack Android, client memprosesnya sebagai tombol ditahan, berjalan dengan kecepatan normal, memanggil `e2()` (animasi langkah), dan client sendiri mengirim C2S 100/105. Hasil tes: 57.6 unit dalam 1.2 s, 24 paket C2S 100 natural, tanpa koreksi S2C 102. Ini jalur yang dipakai untuk gerakan beranimasi dan paling mendekati client asli.

Alternatif tanpa root lain: `scrcpy --keyboard=uhid` (virtual HID keyboard via adb) untuk keydown/keyup tahan lama; `adb shell sendevent /dev/input/...` biasanya butuh root; `--longpress` adalah fallback pada Android lama yang belum mendukung `--duration`.

### Aturan anti-ban

1. Jangan teleport/lompat; semua perpindahan lewat langkah kecil bertahap.
2. Jangan garis lurus yang menembus tile terlarang (batu/air); 17 koreksi server tercatat saat garis lurus seperti itu. Micro-step tanpa injeksi op100 atau pergerakan native keyboard menghindari koreksi.
3. Gunakan kecepatan wajar ~55 unit/s, interval ~50 ms, jitter ±10–12%; hindari kecepatan tetap sempurna.
4. Kirim C2S 105 hanya saat arah berubah, sektor 35°.
5. Hormati deadband 2.0; jangan kirim posisi final paksa jika masih dalam radius deadband.
6. Hindari belokan/lawan arah berulang yang tidak wajar; untuk aktivitas nyata, gunakan keyboard native.
7. Belum ada verifikasi apakah server menghitung statistik anomali; gunakan di akun uji/risiko sendiri.

## Yang belum terpecahkan

- S2C 940 key 9 byte ekstra `0089672e0e015f01e601` (setelah `"Smit"`) belum didekode; dugaan awal terkait anchor timestamp/expiry.
- S2C 528 (93 id unlock list) belum di-map.
- S2C 940 apakah dikirim persis tiap 60 detik atau event-driven.
- Key 10 S2C 940 (`"This world is ..."`) fungsi pastinya belum didekode.
- Interpolasi lokal S2C 102 ~16 ms untuk menghaluskan blink belum dicoba karena jalur keyboard native sudah memberi animasi asli.
- Gerakan diagonal dengan dua key event bersamaan belum diuji.
- Server-side check untuk teleport/speed belum diketahui; jangan dipakai untuk akun utama.
- Root/Frida: status root HP belum dipastikan; jalur Frida di `cheat/README.md` belum diuji live.

## Yang tidak di-commit

Dikecualikan lewat `.gitignore`:

- `cheat/mitm_session.jsonl` (~148 MB) dan `cheat/mitm_proxy.log` (~32 MB) — log capture besar dan bisa memuat data sesi.
- `extract/aros_session_*.jsonl` — log sesi capture.
- `extract/apk/`, `extract/decompiled/`, `*.apk` — binary APK dan hasil decompile.
- `companion/build/`, `companion/keystore.jks` — output build dan private key signing lokal (build.sh membuat ulang keystore).
- `__pycache__/`, `*.pyc`.

Semua log/capture di atas tetap ada di mesin lokal; siapa pun yang menjalankan ulang tool dapat mereproduksinya dari APK dan traffic sendiri.

## Batasan dan etika

Proyek ini dibuat untuk riset protokol dan pengujian pada akun/perangkat sendiri. Jangan gunakan untuk merusak ekonomi pemain lain atau melanggar aturan layanan game. Repo berisi tooling offensif/reverse engineering; simpan tetap privat atau hanya bagikan ke pihak yang berwenang.

## Lisensi

Tidak ada lisensi khusus; kode disediakan apa adanya untuk keperluan riset pribadi.
