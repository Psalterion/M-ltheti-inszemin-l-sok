import io
import re
import pandas as pd
import streamlit as st
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth

st.set_page_config(page_title="Anyakártya PDF Szerkesztő", layout="wide")


def natural_sort_key(text: str):
    """Számokat számszerűen, szöveget betűrendben rendez (pl. 4923 < 10340)."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text.strip())]


def parse_sow_card(text: str):
    """Cloudfarms anyakártya oldalról kiolvassa a koca nevét és a paritást."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    sow_name = lines[0] if lines else ""

    in_table = False
    farrowed_cycles = set()
    for line in lines:
        if line.startswith("# Termékenyített"):
            in_table = True
            continue
        if in_table:
            if "Átlag" in line:
                break
            m = re.match(r"^(\d+)\s+(.*)$", line)
            if m:
                cyc = int(m.group(1))
                rest = m.group(2)
                dates = re.findall(r"(?:\[\s*\]\s*)?\d{4}-\d{2}-\d{2}", rest)
                # Legalább 2 dátum (Termékenyítés + Fialás), és a fialás nem [ ] várható dátum
                if len(dates) >= 2 and not dates[1].startswith("["):
                    farrowed_cycles.add(cyc)

    return sow_name, len(farrowed_cycles)


def create_outlined_d_overlay(
    page_width: float,
    page_height: float,
    gray: float = 0.55,
    line_width: float = 4.0,
) -> PdfReader:
    """Tintatakarékos, szürkés, keretes (csak körvonalas) nagy 'D' az oldal alsó 30%-ába."""
    packet = io.BytesIO()
    c = canvas.Canvas(packet, pagesize=(page_width, page_height))

    bottom_zone_h = page_height * 0.30
    font_name = "Helvetica-Bold"
    font_size = (bottom_zone_h * 0.82) / 0.72
    cap_height = font_size * 0.72

    char = "D"
    char_w = stringWidth(char, font_name, font_size)
    x = (page_width - char_w) / 2.0
    y = (bottom_zone_h - cap_height) / 2.0 + 12.0

    c.setStrokeColorRGB(gray, gray, gray)
    c.setLineWidth(line_width)

    text_obj = c.beginText(x, y)
    text_obj.setFont(font_name, font_size)
    text_obj.setTextRenderMode(1)  # 1 = csak körvonal (üres belsejű)
    text_obj.textOut(char)
    c.drawText(text_obj)

    c.save()
    packet.seek(0)
    return PdfReader(packet)


@st.cache_data(show_spinner="PDF elemzése...")
def analyze_pdf(file_bytes: bytes):
    reader = PdfReader(io.BytesIO(file_bytes))
    records = []
    for idx, page in enumerate(reader.pages):
        txt = page.extract_text() or ""
        sow_name, parity = parse_sow_card(txt)
        records.append({
            "eredeti_oldal": idx + 1,
            "page_idx": idx,
            "koca_neve": sow_name,
            "paritas": parity,
        })
    return records


def build_multheti_pdf(file_bytes: bytes, records: list, gray: float, line_width: float) -> bytes:
    reader = PdfReader(io.BytesIO(file_bytes))
    writer = PdfWriter()
    overlay_cache = {}

    for rec in records:
        added_page = writer.add_page(reader.pages[rec["page_idx"]])
        if rec["jeloles_d"]:
            w = float(added_page.mediabox.width)
            h = float(added_page.mediabox.height)
            key = (round(w, 1), round(h, 1))
            if key not in overlay_cache:
                overlay_cache[key] = create_outlined_d_overlay(w, h, gray=gray, line_width=line_width)
            added_page.merge_page(overlay_cache[key].pages[0])

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# --- OLDALSÁV: PROGRAMVÁLASZTÓ ---
st.sidebar.title("Programok")
program = st.sidebar.radio(
    "Válassz válogatót:",
    ["Múltheti inszeminálások"],
)

st.title(f"Anyakártya PDF – {program}")

uploaded_file = st.file_uploader("Töltsd fel a Cloudfarms anyakártya PDF-et", type=["pdf"])

if uploaded_file:
    pdf_bytes = uploaded_file.getvalue()
    raw_records = analyze_pdf(pdf_bytes)

    if program == "Múltheti inszeminálások":
        col1, col2 = st.columns(2)
        with col1:
            gray_val = st.slider(
                "D betű szürkesége (0 = fekete, 0.8 = világosszürke)",
                min_value=0.1,
                max_value=0.85,
                value=0.55,
                step=0.05,
            )
        with col2:
            line_w = st.slider(
                "D betű körvonal vastagsága (pt)",
                min_value=1.5,
                max_value=8.0,
                value=4.0,
                step=0.5,
            )

        # Rendezés és D-jelölés meghatározása
        sorted_records = []
        for r in raw_records:
            item = dict(r)
            item["csoport"] = 0 if item["paritas"] == 0 else 1
            item["jeloles_d"] = item["paritas"] in (1, 2)
            sorted_records.append(item)

        sorted_records.sort(key=lambda r: (r["csoport"], natural_sort_key(r["koca_neve"])))

        cnt_0 = sum(1 for r in sorted_records if r["paritas"] == 0)
        cnt_d = sum(1 for r in sorted_records if r["jeloles_d"])
        cnt_3p = sum(1 for r in sorted_records if r["paritas"] >= 3)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Összes kártya", len(sorted_records))
        m2.metric("0 paritás (elején)", cnt_0)
        m3.metric("1–2 paritás (D jelölt)", cnt_d)
        m4.metric("3+ paritás", cnt_3p)

        with st.expander("Új nyomtatási sorrend előnézete"):
            df_preview = pd.DataFrame([
                {
                    "Új oldal": i + 1,
                    "Koca neve": r["koca_neve"],
                    "Paritás": r["paritas"],
                    "D jelölés": "D" if r["jeloles_d"] else "",
                    "Eredeti oldal": r["eredeti_oldal"],
                }
                for i, r in enumerate(sorted_records)
            ])
            st.dataframe(df_preview, use_container_width=True, hide_index=True)

        if st.button("Kész PDF generálása", type="primary"):
            with st.spinner("PDF összeállítása és D jelölések ráhelyezése..."):
                result_pdf = build_multheti_pdf(pdf_bytes, sorted_records, gray=gray_val, line_width=line_w)

            base_name = uploaded_file.name.rsplit(".", 1)[0]
            st.success("A nyomtatásra kész PDF elkészült.")
            st.download_button(
                label="Rendezett PDF letöltése",
                data=result_pdf,
                file_name=f"{base_name}_multheti_rendezett.pdf",
                mime="application/pdf",
            )
