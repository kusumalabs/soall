"""Soal Simulator - simulasi latihan soal ala CPNS (CAT BKN).

Jalankan:  streamlit run main.py
Upload:    file .json (paket soal) atau .zip (json + folder gambar), boleh banyak sekaligus.
"""
import base64
import io
import json
import time
import zipfile
from pathlib import PurePosixPath

import streamlit as st

st.set_page_config(page_title="Soal Simulator", page_icon="📝", layout="centered")

st.markdown(
    """
<style>
/* grid & baris tombol tetap sejajar di layar HP (Streamlit default menumpuk kolom) */
.st-key-navgrid [data-testid="stHorizontalBlock"],
.st-key-aksi [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: .3rem !important; }
.st-key-navgrid [data-testid="stColumn"],
.st-key-aksi [data-testid="stColumn"] { min-width: 0 !important; flex: 1 1 0 !important; width: auto !important; }
.st-key-navgrid button { padding: .25rem 0 !important; min-height: 2.4rem; }
.st-key-navgrid button p { font-size: .8rem; }
/* pilihan jawaban lebih mudah disentuh */
div[role="radiogroup"] label { padding: .6rem .5rem; border: 1px solid rgba(128,128,128,.3);
  border-radius: .5rem; margin-bottom: .4rem; width: 100%; }
@media (max-width: 640px) { h1 { font-size: 1.8rem !important; } .block-container { padding-top: 3rem !important; } }
</style>
""",
    unsafe_allow_html=True,
)


LETTERS = ["A", "B", "C", "D", "E"]
PASSING_GRADE = {"TWK": 65, "TIU": 80, "TKP": 166}  # standar SKD CPNS
IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")

FORMAT_CONTOH = """{
  "nama_paket": "Try Out SKD 1",
  "durasi_menit": 100,
  "soal": [
    {
      "kategori": "TWK",
      "teks": "Sila ke-3 Pancasila adalah ...",
      "gambar": null,
      "opsi": {
        "A": "Ketuhanan Yang Maha Esa",
        "B": "Kemanusiaan yang adil dan beradab",
        "C": "Persatuan Indonesia",
        "D": "Kerakyatan yang dipimpin oleh hikmat kebijaksanaan",
        "E": "Keadilan sosial bagi seluruh rakyat Indonesia"
      },
      "jawaban": "C",
      "pembahasan": "Sila ke-3 berbunyi Persatuan Indonesia."
    },
    {
      "kategori": "TIU",
      "teks": "Perhatikan pola gambar berikut. Gambar selanjutnya adalah ...",
      "gambar": "images/pola1.png",
      "opsi": {"A": "Segitiga", "B": "Persegi", "C": "Lingkaran", "D": "Bintang", "E": "Jajar genjang"},
      "jawaban": "B",
      "pembahasan": "Pola bertambah satu sisi tiap langkah."
    },
    {
      "kategori": "TKP",
      "teks": "Rekan kerja Anda sering terlambat menyelesaikan tugas tim. Sikap Anda ...",
      "opsi": {"A": "Melaporkan ke atasan", "B": "Menegur dengan baik lalu menawarkan bantuan", "C": "Membiarkan", "D": "Mengerjakan sendiri", "E": "Mengeluh ke rekan lain"},
      "skor": {"A": 3, "B": 5, "C": 1, "D": 4, "E": 2},
      "pembahasan": "B paling konstruktif."
    }
  ]
}"""

PROMPT_AI = """Buatkan soal latihan CPNS (SKD) sebanyak {JUMLAH} soal, kategori {TWK/TIU/TKP}, topik {TOPIK}.
Keluarkan HANYA JSON valid (tanpa teks lain, tanpa markdown), dengan struktur:
{
  "nama_paket": "...",
  "durasi_menit": 100,
  "soal": [
    {
      "kategori": "TWK|TIU|TKP",
      "teks": "pertanyaan",
      "gambar": null,
      "opsi": {"A": "...", "B": "...", "C": "...", "D": "...", "E": "..."},
      "jawaban": "huruf jawaban benar (untuk TWK/TIU)",
      "skor": {"A": 1, "B": 2, "C": 3, "D": 4, "E": 5},
      "pembahasan": "penjelasan singkat mengapa benar/salah"
    }
  ]
}
Aturan: TWK/TIU wajib punya "jawaban" (tanpa "skor"); TKP wajib punya "skor" 1-5 tiap opsi
(tanpa "jawaban"). Opsi selalu A-E. Kalau soal butuh gambar, isi "gambar" dengan nama file
seperti "images/soal12.png" dan jelaskan isi gambar di "teks" agar aku bisa membuatnya;
kalau tidak butuh, isi null."""


# ---------------------------------------------------------------- loading
def _resolve_image(ref, images):
    """Kembalikan sesuatu yang bisa ditampilkan st.image (bytes atau URL), atau None."""
    if not ref:
        return None
    ref = str(ref).strip()
    if ref.startswith(("http://", "https://")):
        return ref
    if ref.startswith("data:image"):
        try:
            return base64.b64decode(ref.split(",", 1)[1])
        except Exception:
            return None
    name = PurePosixPath(ref.replace("\\", "/")).name.lower()
    return images.get(name)


class _Pasted:
    """Meniru objek upload untuk teks yang ditempel."""
    name = "tempel.json"

    def __init__(self, data):
        self._d = data

    def getvalue(self):
        return self._d


def embed_images(pkg, images):
    """Salinan paket dengan semua gambar lokal diubah jadi data-URI (1 file saja)."""
    out = json.loads(json.dumps(pkg))
    for s in out["soal"]:
        for fld in ("gambar", "gambar_pembahasan"):
            ref = s.get(fld)
            if ref and not str(ref).startswith(("http", "data:")):
                data = images.get(PurePosixPath(str(ref).replace("\\", "/")).name.lower())
                if data:
                    ext = PurePosixPath(str(ref)).suffix.lower().lstrip(".") or "png"
                    ext = "jpeg" if ext == "jpg" else ext
                    s[fld] = f"data:image/{ext};base64," + base64.b64encode(data).decode()
    return json.dumps(out, ensure_ascii=False, indent=1)


def _validate(pkg, source):
    errors = []
    if not isinstance(pkg, dict) or not isinstance(pkg.get("soal"), list) or not pkg["soal"]:
        return [f"{source}: harus berisi daftar 'soal' yang tidak kosong"]
    for i, s in enumerate(pkg["soal"], 1):
        opsi = s.get("opsi")
        if not s.get("teks") and not s.get("gambar"):
            errors.append(f"{source} soal {i}: 'teks' kosong")
        if not isinstance(opsi, dict) or len(opsi) < 2:
            errors.append(f"{source} soal {i}: 'opsi' minimal 2 pilihan")
            continue
        has_key = s.get("jawaban") in opsi
        has_skor = isinstance(s.get("skor"), dict)
        if not has_key and not has_skor:
            errors.append(f"{source} soal {i}: perlu 'jawaban' (benar) atau 'skor' (TKP)")
    return errors


def load_uploads(files):
    """Baca semua file upload -> (list paket, dict gambar, list pesan error)."""
    images, json_blobs, errors = {}, [], []
    for f in files:
        name, data = f.name, f.getvalue()
        low = name.lower()
        if low.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for info in z.infolist():
                        if info.is_dir() or "__MACOSX" in info.filename:
                            continue
                        n = info.filename.lower()
                        if n.endswith(IMG_EXT):
                            images[PurePosixPath(n).name] = z.read(info)
                        elif n.endswith(".json"):
                            json_blobs.append((info.filename, z.read(info)))
            except zipfile.BadZipFile:
                errors.append(f"{name}: bukan file ZIP yang valid")
        elif low.endswith(".json"):
            json_blobs.append((name, data))
        elif low.endswith(IMG_EXT):
            images[PurePosixPath(low).name] = data
        else:
            errors.append(f"{name}: format tidak didukung")

    packages = []
    for name, blob in json_blobs:
        try:
            obj = json.loads(blob.decode("utf-8-sig"))
        except Exception as e:
            errors.append(f"{name}: JSON tidak valid ({e})")
            continue
        if isinstance(obj, list):
            items = obj
        elif isinstance(obj, dict) and isinstance(obj.get("paket"), list):
            items = obj["paket"]
        else:
            items = [obj]
        for j, pkg in enumerate(items, 1):
            errs = _validate(pkg, name if len(items) == 1 else f"{name} #{j}")
            if errs:
                errors.extend(errs[:8])
            else:
                pkg.setdefault("nama_paket", PurePosixPath(name).stem)
                packages.append(pkg)
    return packages, images, errors


# ---------------------------------------------------------------- state
def init_state():
    ss = st.session_state
    ss.setdefault("paket", {})        # nama -> dict paket
    ss.setdefault("images", {})       # nama file -> bytes
    ss.setdefault("mode", "home")     # home | ujian | hasil
    ss.setdefault("active", None)
    ss.setdefault("answers", {})
    ss.setdefault("ragu", set())
    ss.setdefault("cur", 0)
    ss.setdefault("start", 0.0)
    ss.setdefault("end", 0.0)
    ss.setdefault("hasil", None)


def start_exam(name):
    ss = st.session_state
    ss.active, ss.mode = name, "ujian"
    ss.answers, ss.ragu, ss.cur = {}, set(), 0
    ss.start = time.time()
    dur = float(ss.paket[name].get("durasi_menit", 100))
    ss.end = ss.start + dur * 60
    for k in [k for k in ss if str(k).startswith("q_")]:
        del ss[k]


def save_answer(idx):
    val = st.session_state.get(f"q_{idx}")
    if val:
        st.session_state.answers[idx] = val[0]  # huruf pertama "A. ..." -> "A"


def goto(i):
    st.session_state.cur = i


def toggle_ragu(i):
    r = st.session_state.ragu
    r.symmetric_difference_update({i})


def finish():
    ss = st.session_state
    pkg = ss.paket[ss.active]
    rows, per_kat = [], {}
    for i, s in enumerate(pkg["soal"]):
        ans = ss.answers.get(i)
        kat = s.get("kategori", "Umum")
        if isinstance(s.get("skor"), dict):
            poin = s["skor"].get(ans, 0) if ans else 0
            maks = max(s["skor"].values())
            benar = poin == maks
        else:
            maks = s.get("poin", 5)
            benar = ans == s.get("jawaban")
            poin = maks if benar else 0
        rows.append(dict(i=i, ans=ans, benar=benar, poin=poin, maks=maks, kat=kat))
        d = per_kat.setdefault(kat, dict(poin=0, maks=0, benar=0, salah=0, kosong=0))
        d["poin"] += poin
        d["maks"] += maks
        if not ans:
            d["kosong"] += 1
        elif benar:
            d["benar"] += 1
        else:
            d["salah"] += 1
    ss.hasil = dict(rows=rows, per_kat=per_kat, durasi=min(time.time(), ss.end) - ss.start)
    ss.mode = "hasil"


# ---------------------------------------------------------------- views
def show_image(ref):
    img = _resolve_image(ref, st.session_state.images)
    if img is not None:
        st.image(img, use_container_width=True)
    elif ref:
        st.warning(f"Gambar tidak ditemukan: {ref}")


def view_home():
    ss = st.session_state
    st.title("📝 Soal Simulator")
    st.caption("Simulasi latihan soal ala CPNS — upload paket soal, kerjakan, lihat nilai & pembahasan.")
    tab1, tab2 = st.tabs(["Paket Soal", "Format & Prompt AI"])

    with tab1:
        files = st.file_uploader(
            "Upload paket soal (.json atau .zip berisi json + gambar). Boleh banyak file.",
            type=["json", "zip", "png", "jpg", "jpeg", "gif", "webp"],
            accept_multiple_files=True,
        )
        if files:
            pk, imgs, errs = load_uploads(files)
            ss.images.update(imgs)
            for p in pk:
                ss.paket[p["nama_paket"]] = p
            for e in errs:
                st.error(e)
        with st.expander("📋 Atau tempel JSON dari AI langsung (tanpa file)"):
            teks = st.text_area("Tempel JSON di sini", height=200, key="paste_json")
            if st.button("Tambahkan paket"):
                raw = teks.strip()
                if raw.startswith("```"):  # buang pagar markdown kalau AI menambahkannya
                    raw = raw.strip("`").removeprefix("json").strip()
                pk, _, errs = load_uploads([_Pasted(raw.encode("utf-8"))])
                for p in pk:
                    ss.paket[p["nama_paket"]] = p
                    st.success(f"Paket '{p['nama_paket']}' ditambahkan")
                for e in errs:
                    st.error(e)
        if not ss.paket:
            st.info("Belum ada paket. Upload file, tempel JSON, atau lihat tab *Format & Prompt AI*.")
        else:
            st.subheader("Pilih paket")
        for name, p in list(ss.paket.items()):
            kats = {}
            for s in p["soal"]:
                kats[s.get("kategori", "Umum")] = kats.get(s.get("kategori", "Umum"), 0) + 1
            c1, c2, c3 = st.columns([4, 3, 1])
            c1.markdown(f"**{name}**  \n{len(p['soal'])} soal · {p.get('durasi_menit', 100)} menit")
            c2.caption(" · ".join(f"{k}: {v}" for k, v in kats.items()))
            c3.button("Mulai", key=f"start_{name}", on_click=start_exam, args=(name,), type="primary")
            c3.download_button(
                "Download 1 file", embed_images(p, ss.images), f"{name}.json",
                "application/json", key=f"dl_{name}",
                help="JSON dengan gambar tertanam, cukup upload file ini lain kali",
            )
            st.divider()

    with tab2:
        st.markdown("**1. Contoh format soal (JSON)**")
        st.code(FORMAT_CONTOH, language="json")
        st.download_button("Download contoh.json", FORMAT_CONTOH, "contoh_soal.json", "application/json")
        st.markdown(
            "**Soal bergambar:** isi field `gambar` dengan nama file (`pola1.png`), URL `https://...`, "
            "atau data-URI base64. Upload `.json` + file gambarnya langsung bersamaan (multi-pilih), "
            "lalu tekan **Download 1 file** di paket itu supaya gambar tertanam dalam satu `.json`. "
            "File `.zip` (json + folder images) juga tetap bisa dibaca."
        )
        st.markdown("**2. Prompt untuk minta AI membuat soal**")
        st.code(PROMPT_AI, language="text")


def view_exam():
    ss = st.session_state
    pkg = ss.paket[ss.active]
    soal = pkg["soal"]
    n = len(soal)
    i = ss.cur
    s = soal[i]

    @st.fragment(run_every=1)
    def timer():
        sisa = int(ss.end - time.time())
        if sisa <= 0:
            finish()
            st.rerun(scope="app")
        m, d = divmod(sisa, 60)
        h, m = divmod(m, 60)
        st.markdown(
            f"**⏱ {h:02d}:{m:02d}:{d:02d}** &nbsp;·&nbsp; {len(ss.answers)}/{n} terjawab"
            f" &nbsp;·&nbsp; {len(ss.ragu)} ragu"
        )

    timer()

    with st.expander("📋 Daftar nomor soal"):
        with st.container(key="navgrid"):
            for row in range(0, n, 6):
                cols = st.columns(6)
                for c, k in zip(cols, range(row, min(row + 6, n))):
                    mark = "🟧" if k in ss.ragu else ("🟩" if k in ss.answers else "⬜")
                    c.button(
                        f"{mark}{k + 1}", key=f"nav_{k}", on_click=goto, args=(k,),
                        type="primary" if k == i else "secondary", use_container_width=True,
                    )
        st.caption("🟩 terjawab · 🟧 ragu-ragu · ⬜ belum")

    st.markdown(f"**{pkg['nama_paket']}** · Soal **{i + 1}**/{n} · `{s.get('kategori', 'Umum')}`")
    if s.get("teks"):
        st.markdown(s["teks"])
    show_image(s.get("gambar"))

    keys = list(s["opsi"].keys())
    opts = [f"{k}. {s['opsi'][k]}" for k in keys]
    cur = ss.answers.get(i)
    st.radio(
        "Pilih jawaban", opts, key=f"q_{i}", on_change=save_answer, args=(i,),
        index=keys.index(cur) if cur in keys else None, label_visibility="collapsed",
    )

    with st.container(key="aksi"):
        c1, c2, c3, c4 = st.columns(4)
        c1.button("⬅", on_click=goto, args=(i - 1,), disabled=i == 0, use_container_width=True,
                  help="Soal sebelumnya")
        c2.button("Hapus", use_container_width=True, help="Hapus pilihan",
                  on_click=lambda: (ss.answers.pop(i, None), ss.pop(f"q_{i}", None)))
        c3.button("🟧 Ragu" if i not in ss.ragu else "✖ Ragu", on_click=toggle_ragu, args=(i,),
                  use_container_width=True, help="Tandai ragu-ragu")
        c4.button("➡", on_click=goto, args=(i + 1,), disabled=i == n - 1, type="primary",
                  use_container_width=True, help="Soal berikutnya")

    st.divider()
    if st.button("✅ Selesai & Submit", use_container_width=True):
        ss.confirm = True
    if ss.get("confirm"):
        st.warning(f"{n - len(ss.answers)} soal belum dijawab. Yakin submit?")
        y, t = st.columns(2)
        y.button("Ya, submit", on_click=finish, key="yes", type="primary", use_container_width=True)
        if t.button("Batal", key="no", use_container_width=True):
            ss.confirm = False
            st.rerun()


def view_result():
    ss = st.session_state
    pkg = ss.paket[ss.active]
    h = ss.hasil
    total = sum(d["poin"] for d in h["per_kat"].values())
    maks = sum(d["maks"] for d in h["per_kat"].values())
    st.title("📊 Hasil: " + pkg["nama_paket"])
    m, d = divmod(int(h["durasi"]), 60)
    c1, c2, c3 = st.columns(3)
    c1.metric("Total nilai", f"{total} / {maks}")
    c2.metric("Benar", sum(x["benar"] for x in h["per_kat"].values()))
    c3.metric("Waktu dipakai", f"{m} mnt {d} dtk")

    st.subheader("Per kategori")
    for kat, v in h["per_kat"].items():
        pg = PASSING_GRADE.get(kat)
        extra = ""
        if pg and v["maks"] >= 1:
            extra = f" · passing grade {pg}: " + ("✅ lulus" if v["poin"] >= pg else "❌ belum")
        st.write(
            f"**{kat}** — nilai {v['poin']}/{v['maks']} · benar {v['benar']} · "
            f"salah {v['salah']} · kosong {v['kosong']}{extra}"
        )
    st.caption("Passing grade resmi (TWK 65, TIU 80, TKP 166) berlaku untuk paket SKD lengkap 110 soal.")

    st.subheader("Review jawaban & pembahasan")
    filt = st.radio("Tampilkan", ["Semua", "Salah", "Kosong", "Benar"], horizontal=True)
    for r in h["rows"]:
        status = "Benar" if r["benar"] else ("Kosong" if not r["ans"] else "Salah")
        if filt != "Semua" and filt != status:
            continue
        s = pkg["soal"][r["i"]]
        icon = {"Benar": "✅", "Salah": "❌", "Kosong": "⚪"}[status]
        with st.expander(f"{icon} Soal {r['i'] + 1} · {s.get('kategori', '')} · {r['poin']}/{r['maks']} poin"):
            st.markdown(s.get("teks", ""))
            show_image(s.get("gambar"))
            for k, v in s["opsi"].items():
                tag = ""
                if isinstance(s.get("skor"), dict):
                    tag = f"  _(skor {s['skor'].get(k)})_"
                if k == s.get("jawaban"):
                    st.success(f"{k}. {v}  ← kunci jawaban")
                elif k == r["ans"]:
                    st.error(f"{k}. {v}  ← jawabanmu{tag}")
                else:
                    st.write(f"{k}. {v}{tag}")
            st.info(f"**Pembahasan:** {s.get('pembahasan', '_belum ada pembahasan_')}")
            show_image(s.get("gambar_pembahasan"))

    c1, c2 = st.columns(2)
    c1.button("🔁 Ulangi paket ini", on_click=start_exam, args=(ss.active,))
    c2.button("🏠 Kembali ke daftar paket", on_click=lambda: ss.update(mode="home"))


init_state()
{"home": view_home, "ujian": view_exam, "hasil": view_result}[st.session_state.mode]()
