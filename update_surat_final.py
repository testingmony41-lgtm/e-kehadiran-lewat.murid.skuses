import sys
import io
import os
from datetime import date
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH

with open('app.py', 'r') as f:
    lines = f.readlines()

new_function = [
    "@app.route('/generate-surat/<int:murid_id>')\n",
    "@login_required\n",
    "def generate_surat(murid_id):\n",
    "    level = request.args.get('level', type=int)\n",
    "    month = request.args.get('month', date.today().month, type=int)\n",
    "    year = request.args.get('year', date.today().year, type=int)\n",
    "\n",
    "    murid = Murid.query.get_or_404(murid_id)\n",
    "    kehadiran = KehadiranLewat.query.filter(\n",
    "        KehadiranLewat.murid_id == murid_id,\n",
    "        extract('month', KehadiranLewat.tarikh) == month,\n",
    "        extract('year', KehadiranLewat.tarikh) == year\n",
    "    ).order_by(KehadiranLewat.tarikh).all()\n",
    "\n",
    "    if level is None:\n",
    "        count = len(kehadiran)\n",
    "        if count >= 9: level = 3\n",
    "        elif count >= 6: level = 2\n",
    "        else: level = 1\n",
    "\n",
    "    template_map = {\n",
    "        1: 'attached_assets/Format_Surat_Amaran_Datang_Lewat_-_Pertama_1767922464291.docx',\n",
    "        2: 'attached_assets/Format_Surat_Amaran_Datang_Lewat_-_Kedua_1767922464278.docx',\n",
    "        3: 'attached_assets/Format_Surat_Amaran_Datang_Lewat_-_Ketiga_1767922464269.docx'\n",
    "    }\n",
    "\n",
    "    template_path = template_map.get(level, template_map[1])\n",
    "    doc = Document(template_path)\n",
    "\n",
    "    formatted_date = date.today().strftime('%d %B %Y')\n",
    "    nama_murid = murid.nama_penuh\n",
    "    tingkatan = murid.kelas.nama_kelas\n",
    "\n",
    "    def replace_placeholder(doc, placeholder, replacement):\n",
    "        for p in doc.paragraphs:\n",
    "            if placeholder in p.text:\n",
    "                p.text = p.text.replace(placeholder, str(replacement))\n",
    "        for table in doc.tables:\n",
    "            for row in table.rows:\n",
    "                for cell in row.cells:\n",
    "                    for p in cell.paragraphs:\n",
    "                        if placeholder in p.text:\n",
    "                            p.text = p.text.replace(placeholder, str(replacement))\n",
    "\n",
    "    for p in doc.paragraphs:\n",
    "        if 'Tarikh :' in p.text and len(p.text.strip()) == 8:\n",
    "            p.text = f'Tarikh : {formatted_date}'\n",
    "\n",
    "    replace_placeholder(doc, '__________________________________________', nama_murid)\n",
    "    replace_placeholder(doc, '____________', tingkatan)\n",
    "\n",
    "    placeholders = [\n",
    "        ('2.1.	Tarikh :________________', '2.1.	Tarikh :'),\n",
    "        ('2.2.	Tarikh : ________________', '2.2.	Tarikh :'),\n",
    "        ('2.3.	Tarikh : ________________', '2.3.	Tarikh :')\n",
    "    ]\n",
    "\n",
    "    for i, (old, new_prefix) in enumerate(placeholders):\n",
    "        for p in doc.paragraphs:\n",
    "            if old in p.text:\n",
    "                if i < len(kehadiran):\n",
    "                    k = kehadiran[i]\n",
    "                    dt = k.tarikh.strftime('%d/%m/%Y')\n",
    "                    tm = k.masa_sampai.strftime('%H:%M')\n",
    "                    p.text = f\"{new_prefix} {dt} 		Waktu lewat : {tm}\"\n",
    "                else:\n",
    "                    p.text = f\"{new_prefix} - 		Waktu lewat : -\"\n",
    "\n",
    "    f = io.BytesIO()\n",
    "    doc.save(f)\n",
    "    f.seek(0)\n",
    "\n",
    "    surat_record = SuratAmaran(\n",
    "        murid_id=murid_id,\n",
    "        bulan=month,\n",
    "        tahun=year,\n",
    "        printed_by=current_user.id\n",
    "    )\n",
    "    db.session.add(surat_record)\n",
    "    db.session.commit()\n",
    "    log_activity('print_surat', f'Print surat amaran {level} untuk {nama_murid}')\n",
    "\n",
    "    filename = f\"Surat_Amaran_{level}_{nama_murid.replace(' ', '_')}.docx\"\n",
    "    return send_file(f, as_attachment=True, download_name=filename)\n"
]

start_idx = -1
end_idx = -1
for i, line in enumerate(lines):
    if \"@app.route('/generate-surat/<int:murid_id>')\" in line:
        start_idx = i
    if start_idx != -1 and \"return send_file(f, as_attachment=True, download_name=filename)\" in line:
        end_idx = i + 1
        break

if start_idx != -1 and end_idx != -1:
    final_lines = lines[:start_idx] + new_function + lines[end_idx:]
    with open('app.py', 'w') as f:
        f.writelines(final_lines)
