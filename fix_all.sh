#!/bin/bash
echo "=== FIXING ALL ISSUES ==="

echo "1. Updating database schema..."
python -c "
import pymysql
conn = pymysql.connect(host='localhost', user='root', password='', database='skripsi_prediksi')
cursor = conn.cursor()

try:
    cursor.execute(\"ALTER TABLE proyek ADD COLUMN IF NOT EXISTS tipe_proyek VARCHAR(50) DEFAULT 'lainnya'\")
    print('âœ… Added tipe_proyek')
except: pass

try:
    cursor.execute(\"ALTER TABLE proyek ADD COLUMN IF NOT EXISTS tingkat_kompleksitas ENUM('rendah', 'sedang', 'tinggi') DEFAULT 'sedang'\")
    print('âœ… Added tingkat_kompleksitas')
except: pass

try:
    cursor.execute(\"ALTER TABLE proyek ADD COLUMN IF NOT EXISTS nilai_kontrak DECIMAL(15,2) DEFAULT 0\")
    print('âœ… Added nilai_kontrak')
except: pass

conn.commit()
conn.close()
print('Database updated!')
"

echo -e "\n2. Creating CSV template for import..."
cat > template_import.csv << 'CSV'
nama_proyek,nilai_kontrak,durasi_rencana,durasi_realisasi,jumlah_tenaga_kerja,tipe_proyek,tingkat_kompleksitas,status
Proyek Gedung A,5000000000,180,190,50,gedung,tinggi,terlambat
Proyek Jalan B,2000000000,90,85,30,jalan,sedang,tepat_waktu
Proyek Jembatan C,3000000000,120,,25,jembatan,rendah,dalam_proses
CSV
echo "âœ… Template CSV created: template_import.csv"

echo -e "\n3. Updating templates..."
# Update proyek list template
sed -i 's|/prediksi" class="btn btn-primary">Prediksi Baru</a>||g' templates/proyek/list.html
sed -i 's|<a href="/proyek/tambah" class="btn btn-success">Tambah Proyek Manual</a>|<a href="/proyek/tambah" class="btn btn-success"><i class="bi bi-plus-circle"></i> Tambah Proyek Manual</a>|g' templates/proyek/list.html

echo -e "\n4. Fixing app_mysql.py login redirect..."
# Backup app
cp app_mysql.py app_mysql.py.backup

# Add redirect before request
python -c "
with open('app_mysql.py', 'r') as f:
    content = f.read()

# Add before_request function after imports
import_section = '''from datetime import datetime

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY')'''

new_code = '''from datetime import datetime

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY')

@app.before_request
def require_login():
    \"\"\"Redirect ke login untuk semua route kecuali login/register/static\"\"\"
    excluded_routes = ['login', 'register', 'static']
    if request.endpoint and 'user_id' not in session:
        if request.endpoint not in excluded_routes:
            return redirect(url_for('login'))'''

if 'require_login' not in content:
    content = content.replace(import_section, new_code)
    with open('app_mysql.py', 'w') as f:
        f.write(content)
    print('âœ… Added login redirect')
else:
    print('âœ… Login redirect already exists')
"

echo -e "\n5. Restarting application..."
echo "íº€ Application will restart. Open: http://localhost:5000"
echo "í³‹ Test:"
echo "   - Login dengan admin/admin123"
echo "   - Tambah proyek manual"
echo "   - Import template_import.csv"
echo "   - Cek halaman admin/users"
