# aros_proto — alat protokol Curse of Aros (APK 1.60.2)

Status: ditulis dari analisis statis. Tidak pernah dijalankan terhadap server atau perangkat asli.
Yang sudah dijalankan di sandbox: `selftest.py` (konsistensi internal codec) dan uji loopback proxy dengan server palsu.

| File | Fungsi |
|---|---|
| `fetch_worlds.py` | Ambil daftar world (host/port) dari CDN, opsi `--probe` untuk cek TCP/TLS |
| `proxy.py` | Proxy TCP pasif: decode dua arah, log JSONL, byte diteruskan tanpa diubah |
| `codec.py`, `isaac.py` | Framing, kompresi, cipher opcode (ISAAC) |
| `opcodes.json` | 204 opcode hasil ekstraksi (arah, handler, layout payload) |
| `frida/aros_hooks.js` | Hook di dalam proses: host/port, log paket, dump entity, redirect ke proxy |
| `extract.py`, `build_doc.py` | Pembuat ulang `opcodes.json` dan `NET_PROTOCOL.md` dari sumber hasil jadx |
| `pcap_to_jsonl.py` | Decode capture PCAPdroid (.pcap, bukan .pcapng) tanpa root/Frida, format JSONL sama seperti `proxy.py` |

Urutan pakai (root/Frida, APK asli tidak diresign):
1. `python fetch_worlds.py --probe`  -> catat host:port dan status TLS
2. `python proxy.py --listen 0.0.0.0:21539 --upstream HOST:PORT --log s.jsonl`
3. Di `frida/aros_hooks.js` isi `PROXY_HOST` (IP PC) lalu `frida -U -f com.bitgate.curseofaros -l aros_hooks.js`
4. Mainkan; baca `s.jsonl`

Urutan pakai (tanpa root, PCAPdroid):
1. Install PCAPdroid, capture ditujukan ke `com.bitgate.curseofaros`, mainkan APK asli (signature utuh) sampai masuk world, stop capture, export sebagai format "PCAP" (bukan PCAPNG).
2. Pindahkan file .pcap ke PC (share/export dari PCAPdroid, atau `adb pull` dari folder Download, tidak perlu root).
3. `python pcap_to_jsonl.py capture.pcap --out s.jsonl` (opsional `--port 21539` kalau sudah tahu port dari langkah fetch_worlds di atas). Tanpa `--port`, semua stream TCP akan dicoba dan ringkasan tiap stream dicetak supaya kamu pilih mana yang game.
4. `python pcap_to_jsonl.py --selftest` menjalankan pengecekan dengan pcap buatan sendiri (bukan capture asli) untuk membuktikan reassembly+framing+cipher jalan.

Nama kelas/anggota di Frida hanya berlaku untuk build 1.60.2.
