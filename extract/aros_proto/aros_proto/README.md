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

Urutan pakai:
1. `python fetch_worlds.py --probe`  -> catat host:port dan status TLS
2. `python proxy.py --listen 0.0.0.0:21539 --upstream HOST:PORT --log s.jsonl`
3. Di `frida/aros_hooks.js` isi `PROXY_HOST` (IP PC) lalu `frida -U -f com.bitgate.curseofaros -l aros_hooks.js`
4. Mainkan; baca `s.jsonl`

Nama kelas/anggota di Frida hanya berlaku untuk build 1.60.2.
