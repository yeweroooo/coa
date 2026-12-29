import json, collections
ops = json.load(open('/home/claude/work/gen/opcodes_raw.json'))

HINTS = {
 ('b','f16577a'): 'HELLO / login handshake (lihat bagian 5)',
 ('b','f16578b'): 'LOGIN_OK + seed ISAAC (lihat bagian 6)',
 ('b','f16588l'): 'MESSAGE_OR_REDIRECT: string pesan; jika ada byte bernilai 1 lalu i16 world id, klien menyambung ulang ke world itu (host/port dari config); selain itu pesan ditampilkan di menu utama',
 ('b','f16584h'): 'CLAIM_DAILY_REWARD (tanpa payload; klien juga mengirim event analytics claim_daily_reward)',
 ('g','f16656f'): 'MOVE_DIRECTION (1 byte = MoveDirection.id: NORTH=0, EAST=1, SOUTH=2, WEST=3)',
 ('g','f16651a'): 'POSITION (float x, float y; hanya dikirim jika bergeser melebihi ambang di net.g)',
 ('g','f16655e'): 'dua byte (nilai di net.g.D0(int,int))',
 ('h','f16664f'): 'CHAT_MESSAGE (string, dipotong 100 karakter di klien)',
 ('k','f16738u'): 'CLEAR_PROJECTILE_TARGET (byte 0 + int -1; klien juga mereset variabel PROJECTILE_TARGET_ID/TYPE)',
}
GROUP_ORDER = ['a','b','c','d','e','f','g','h','i','j','k']

def ty(l): return ', '.join(l) if l else '(kosong)'

def sender_rows(o):
    seen, rows = set(), []
    for s in o.get('senders', []):
        key = tuple(s['writes'])
        if key in seen: continue
        seen.add(key)
        rows.append(s)
    return rows

# ---- compact json for the tool ----
tool = {}
for o in ops:
    tool[str(o['id'])] = dict(
        id=o['id'], group=o['group'], field=o['field'],
        dir='C2S' if o['to_server'] else 'S2C',
        handler=o['handler'], quiet=o['quiet'],
        fields=o['fields'], notes=o['handler_notes'],
        hint=HINTS.get((o['group'], o['field'])),
        senders=[dict(method=s['method'], file=s['file'], line=s['line'], writes=s['writes']) for s in sender_rows(o)])
json.dump(tool, open('/home/claude/work/aros_proto/opcodes.json', 'w'), indent=1)

by_g = collections.defaultdict(list)
for o in ops: by_g[o['group']].append(o)

L = []
A = L.append
A('# Curse of Aros — peta lapisan jaringan (APK 1.60.2)')
A('')
A('Dibuat dari dekompilasi statis `curse_of_aros.apk` (paket `com.bitgate.curseofaros`, versionName `1.60.2` di manifest). '
  'Tidak ada yang dijalankan di perangkat atau server. Semua yang tertulis di sini berasal dari kode hasil dekompilasi, '
  'kecuali bagian yang ditandai **belum diverifikasi** atau **tidak diketahui**.')
A('')
A('## 1. Status: apa yang pasti, apa yang belum')
A('')
A('| Hal | Status | Dasar |')
A('|---|---|---|')
A('| Mesin game | Pasti | libGDX (Kotlin/Java), satu-satunya `.so` adalah `libgdx.so` |')
A('| Transport | Pasti (dari kode) | TCP biasa lewat Netty `NioSocketChannel` (`net/g.java`, `g(String host, int port, int world)`) |')
A('| TLS pada koneksi game | **Tidak ada di kode klien** | Pipeline hanya berisi `LengthFieldBasedFrameDecoder`, `LengthFieldPrepender`, `net.j`, `net.a`; tidak ada `SslHandler`/`SslContext` di paket game. Perlu konfirmasi runtime dengan `fetch_worlds.py --probe` |')
A('| Host dan port server | **Tidak ada di APK** | Diambil saat runtime: (1) `GET https://cdn.curseofaros.com/game/config` (dengan header `X-Client-Version: 1.60.2`) mengembalikan file Java `.properties`; (2) properti `worldlist` berisi URL; (3) URL itu mengembalikan array JSON world dengan `id`, `name`, `region`, `host`, `port`, `is_default`, `include_in_randomization`, `players`, `members_only`, `country_code`, `closest_for`, `is_boosted`, `is_hot`. Saya tidak bisa mengakses domain itu dari sandbox ini, jadi nilainya belum saya lihat |')
A('| Port default saat override | `21539` | `b0.f15570d`, dipakai hanya jika `b0.f15571e` (host override) terisi; di build rilis nilainya `null` |')
A('| Port ping | `port + 2000` | `utils/b.java` membuka koneksi ke `port + 2000` hanya untuk mengukur latensi |')
A('| Nama opcode | Tidak tersedia | R8 menghapus nama; tabel di bawah memakai grup dan nomor, ditambah arti yang bisa dibaca dari kode |')
A('| Tata letak payload | Otomatis, perlu verifikasi | Diekstrak dari urutan pemanggilan `read*`/`write*` di kode; loop, kondisi, dan delegasi ditandai di kolom catatan |')
A('')
A('## 2. Cara mendapatkan host dan port')
A('')
A('1. Jalankan `python fetch_worlds.py` dari PC/HP-mu (butuh internet). Skrip mengunduh file config (properties), membaca `worldlist`, mengunduh daftar world, dan mencetak `host`/`port` tiap world. Header `X-Client-Version` default `1.60.2` (`--client-version` untuk mengganti).')
A('2. Untuk memastikan TLS: `python fetch_worlds.py --probe` mencoba koneksi TCP dan handshake TLS ke tiap `host:port`. Kode statis mengatakan koneksi game polos tanpa TLS; probe inilah yang mengonfirmasi di sisi server.')
A('3. Alternatif tanpa internet-ke-CDN: pasang `frida/aros_hooks.js`; hook `net.g.g(String,int,int)` mencetak host dan port persis yang dipakai klien.')
A('')
A('## 3. Framing (byte demi byte)')
A('')
A('Semua integer big-endian (default Netty).')
A('')
A('```')
A('frame      = u32 length | body                      ; length = jumlah byte body (tidak termasuk 4 byte length)')
A('body       = u16 opcode_wire | payload')
A('```')
A('')
A('- Decoder: `LengthFieldBasedFrameDecoder(maxFrameLength=65535, lengthFieldOffset=0, lengthFieldLength=4, lengthAdjustment=0, initialBytesToStrip=4)`.')
A('- Encoder: `LengthFieldPrepender(4, false)`.')
A('- Ukuran frame maksimum yang diterima: 65535 byte.')
A('')
A('### Server ke klien (`net/j.java` decode)')
A('')
A('1. Baca `u16 raw`.')
A('2. Jika cipher aktif: `raw = (raw - isaac_in.next()) & 0xFFFF`.')
A('3. `opcode = raw & 0x7FFF`; jika bit `0x8000` menyala, sisa body adalah **raw deflate** (java `Inflater(nowrap=true)`, tanpa header zlib) dan harus di-inflate.')
A('4. Opcode `2` (LOGIN_OK) ditangani langsung di thread Netty, lalu diteruskan ke thread game; opcode lain diteruskan ke handler lewat `net/a.channelRead`.')
A('5. Opcode yang tidak dikenal hanya dicetak `Missing type for: N`.')
A('6. Paket yang bertanda `quiet` (kolom "bg") diabaikan klien saat aplikasi berstatus PAUSED.')
A('')
A('### Klien ke server (`net/j.java` encode)')
A('')
A('`wire = (opcode + isaac_out.next())` ditulis sebagai `u16` (dipotong 16 bit), lalu payload. Klien **tidak** mengompresi paket keluar.')
A('Jika cipher aktif tetapi belum ada objek cipher, klien menutup channel.')
A('')
A('## 4. Penyamaran opcode: ISAAC')
A('')
A('- Kelas `m1.b` adalah ISAAC standar: 256 word, seed 4 int sisanya nol, mix konstanta `0x9E3779B9`, dua putaran inisialisasi, lalu satu `step`.')
A('- `next()` mengambil dari **ujung** array hasil (`rsl[--count]`, isi ulang saat `count == 0`).')
A('- Hanya **nomor opcode** yang disamarkan; payload tidak dienkripsi.')
A('- Cipher aktif setelah klien menerima LOGIN_OK (opcode 2). Paket sebelum itu (hello dari klien, LOGIN_OK dari server) memakai opcode apa adanya.')
A('- Dua generator dibuat dari 4 int seed `s[0..3]` pada LOGIN_OK:')
A('  - arah server ke klien: `ISAAC(s)`')
A('  - arah klien ke server: `ISAAC(s[0]+1559, s[1]+3643, s[2]+5821, s[3]+7919)` (penjumlahan 32-bit)')
A('- Port Python ada di `aros_proto/isaac.py`. Kata pertama blok kedua dengan seed nol bernilai `0xf650e4c8`, sama dengan nilai referensi ISAAC yang saya ketahui. Itu memeriksa algoritmanya, bukan kecocokan dengan server asli.')
A('- Cipher direset (`null`, flag mati) setiap kali channel baru aktif (`net/a.channelActive`).')
A('')
A('## 5. Paket pertama klien ke server: HELLO (opcode 1, grup b)')
A('')
A('Dikirim di `net/a.channelActive`, sebelum cipher aktif. Urutan field persis seperti kode; arti kolom ketiga diambil dari implementasi Android (`t.java`, `AndroidLauncher.java`).')
A('')
A('| # | Tipe | Isi | Arti |')
A('|---|---|---|---|')
A('| 1 | string | `net.g.f16759l` | Hasil login Firebase dari menu utama. Sangat mungkin Firebase ID token (`getIdToken(true)`), **belum diverifikasi** |')
A('| 2 | i32 | `24` | Konstanta; kemungkinan versi protokol |')
A('| 3 | string | `f15576j.t()` | Token FCM (`FirebaseMessaging.getToken()`), string kosong jika belum ada |')
A('| 4 | string | `data.a.h()` | SHA-256 hex dari `assets.zip` (`"0"` jika tidak ada) |')
A('| 5 | i8 | `0` | Konstanta |')
A('| 6 | string | `f15576j.m()` | Nama perangkat (`Settings.Secure device_name`) atau `<unknown>` |')
A('| 7 | string | `f15576j.u()` | `Build.MODEL` |')
A('| 8 | string | `f15576j.a()` | `android_id` |')
A('| 9 | i8 | `gdx.getType().ordinal()` | Tipe aplikasi libGDX (Android) |')
A('| 10 | i8 | `0` | Konstanta |')
A('| 11 | string | `"Android"` | Nama platform |')
A('| 12 | i8 | `10` | Konstanta |')
A('| 13 | i32 | `maxMemory / 1 MiB` | Memori maksimum JVM dalam MB |')
A('| 14 | i32 | `f15576j.q()` | Selalu `0` di Android |')
A('| 15 | i8 | `x().ordinal()` | ABI CPU: 0=ARMV7A, 1=ARM64, 2=X86, 3=X86_64 (urutan enum `util.i.a`) |')
A('| 16 | i8 | `availableProcessors` | Jumlah core |')
A('| 17 | i32 | `b0.f15574h` | `GL_MAX_TEXTURE_SIZE` (3379) |')
A('| 18 | 2 byte | kode negara | 2 huruf UTF-8, default `US` |')
A('| 19 | u16 | `min(65535, b0.f15575i)` | `GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS` (35661) |')
A('| 20 | string | `f15576j.m()` | Nama perangkat lagi |')
A('| 21 | bool | `true` | Konstanta |')
A('| 22 | string | `f15576j.n()` | Versi klien: `"1.60.2"` |')
A('| 23 | i8 | `f15576j.h()` | 1 jika terdeteksi emulator |')
A('| 24 | i8 | `0` | Konstanta |')
A('| 25 | string | `f15576j.a()` | `android_id` lagi |')
A('')
A('String = `u16 panjang` + byte UTF-8 (`net/c.d` menulis, `net/c.a` membaca).')
A('')
A('## 6. LOGIN_OK dari server (opcode 2, grup b, handler `e0`)')
A('')
A('| # | Tipe | Nama di kode | Pemakaian |')
A('|---|---|---|---|')
A('| 1 | i32 | `f16882a` | `lVar.T1(...)`: id pemain lokal |')
A('| 2 | string | `f16883b` | `lVar.R1(...)`: nama pemain lokal |')
A('| 3 | f32,f32 | `f16884c` | posisi awal pemain (`setPosition`) |')
A('| 4 | i32 | `f16885d` | warna (`Color.y(color, value)`) |')
A('| 5 | i32 | `net.g.f16761n` | disimpan di statis `net.g` (arti belum dipastikan) |')
A('| 6-9 | 4 x i32 | seed | seed ISAAC `s[0..3]` (bagian 4) |')
A('| 10 | bool (opsional) | `f16886f` | hanya dibaca jika masih ada byte |')
A('| 11 | string (opsional) | `f16887i` | dipangkas (`trim`), hanya jika masih ada byte |')
A('')
A('Setelah membaca, klien memanggil `net.g.L0(id, nama, flag)` dan menyalakan flag cipher.')
A('')
A('## 7. Ringkasan grup opcode')
A('')
A('| Grup | Jumlah | C2S | S2C | Rentang id |')
A('|---|---|---|---|---|')
for g in GROUP_ORDER:
    lst = by_g.get(g, [])
    if not lst: continue
    ids = [o['id'] for o in lst]
    A(f"| {g} | {len(lst)} | {sum(1 for o in lst if o['to_server'])} | {sum(1 for o in lst if not o['to_server'])} | {min(ids)}-{max(ids)} |")
A('')
A(f'Total: {len(ops)} opcode ({sum(1 for o in ops if o["to_server"])} klien ke server, {sum(1 for o in ops if not o["to_server"])} server ke klien).')
A('')
A('Arah ditentukan dari registri `net/d.java`: argumen kedua `true` berarti dikirim klien (tanpa handler), `false` berarti diterima klien (ada kelas handler di `net/messages`).')
A('')
A('## 8. Tabel opcode per grup')
A('')
A('Singkatan tipe: `i8/i16/i32/i64` integer bertanda, `u8/u16` tak bertanda, `f32/f64` float, `str` = u16 panjang + UTF-8, `vec2` = 2 x f32. Kolom Catatan: `loop`, `cond`, `switch`, `delegasi` berarti layout nyata bisa lebih kompleks dari daftar berurutan; buka file handler untuk memastikan.')
A('')
for g in GROUP_ORDER:
    lst = by_g.get(g, [])
    if not lst: continue
    A(f'### Grup {g}')
    A('')
    A('| id | arah | bg | handler / pengirim | payload | catatan |')
    A('|---|---|---|---|---|---|')
    for o in sorted(lst, key=lambda x: x['id']):
        hint = HINTS.get((o['group'], o['field']))
        if o['to_server']:
            rows = sender_rows(o)
            if rows:
                pl = ' ; '.join(ty(r['writes']) + f" (`{r['method']}`)" for r in rows[:3])
                where = ', '.join(sorted({r['file'].replace('com/bitgate/curseofaros/', '') for r in rows}))[:80]
            else:
                pl, where = 'pengirim tidak ditemukan', '-'
            note = hint or ''
            A(f"| {o['id']} | C2S | | `{where}` | {pl} | {note} |")
        else:
            notes = []
            for n in o['handler_notes']:
                notes.append({'contains loop': 'loop', 'contains conditional': 'cond', 'contains switch': 'switch',
                              'delegates parsing to another method': 'delegasi'}.get(n, n))
            if hint: notes.insert(0, hint)
            touch = o.get('touches') or []
            if touch: notes.append('menyentuh: ' + ', '.join(f'`{t}`' for t in touch[:3]))
            A(f"| {o['id']} | S2C | {'ya' if o['quiet'] else ''} | `messages/{o['handler']}.java` | {ty(o['fields'])} | {'; '.join(notes)} |")
    A('')
A('## 9. Yang belum diketahui')
A('')
no_sender = [o['id'] for o in ops if o['to_server'] and not o.get('senders')]
A(f"- Opcode klien ke server tanpa pengirim yang ketemu oleh ekstraktor (mungkin dikirim lewat jalur lain, mis. kelas pesan sendiri): {', '.join(map(str, no_sender)) or 'tidak ada'}.")
A('- Arti sebagian besar opcode. Nama asli dihapus R8; hanya yang ada di `HINTS` (bagian tabel) yang saya baca langsung dari kode.')
A('- Isi sebenarnya token login (ID token Firebase atau UID) dan apakah server memeriksa `assets.zip` hash, versi, atau emulator flag.')
A('- Apakah server otoritatif atas HP, inventaris, dan posisi. Struktur klien menunjukkan begitu, tetapi itu kesimpulan dari arsitektur, bukan hasil uji.')
A('- Host, port, dan status TLS runtime (bagian 2). Properti lain di file config: `assets_url`, `assets_checksum`, `audio_url_android`, `audio_checksum_android`; `assets.zip` yang diunduh berisi `config/engine.json` (kelas `data/assets/g`, termasuk array `servers` dan flag seperti `randomize_world`), jadi daftar server ada di dua tempat dan saya belum memastikan mana yang menang di build rilis (kode `utils/b.c()` memilih berdasarkan flag).')
A('')
A('## 10. Cara membuat ulang dokumen ini')
A('')
A('```')
A('jadx --no-res --no-imports --no-replace-consts -d jout classes.dex classes2.dex')
A('python extract.py        # membaca jout/sources, menulis opcodes_raw.json')
A('python build_doc.py      # menulis NET_PROTOCOL.md dan aros_proto/opcodes.json')
A('```')
open('/home/claude/work/out/NET_PROTOCOL.md', 'w').write('\n'.join(L) + '\n')
print('lines', len(L))
