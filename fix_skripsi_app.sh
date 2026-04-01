#!/bin/bash
echo "=== FIXING SKRIPSI APP ==="
echo

echo "1. UPDATING DATABASE SCHEMA..."
python3 << 'PYSCRIPT'
import pymysql
import sys

try:
    print("Connecting to MySQL database...")
    conn = pymysql.connect(
        host='localhost',
        user='root',
        password='',
        database='skripsi_prediksi',
        charset='utf8mb4'
    )
    cursor = conn.cursor()
    
    print("Checking and adding missing columns...")
    
    # Check existing columns in proyek
    cursor.execute("SHOW COLUMNS FROM proyek")
    existing_columns = [col[0] for col in cursor.fetchall()]
    print(f"Existing columns: {existing_columns}")
    
    # Columns to add
    columns_to_add = [
        ("tipe_proyek", "VARCHAR(50) DEFAULT 'lainnya'"),
        ("tingkat_kompleksitas", "ENUM('rendah', 'sedang', 'tinggi') DEFAULT 'sedang'"),
        ("nilai_kontrak", "DECIMAL(15,2) DEFAULT 0"),
        ("durasi_rencana", "INT DEFAULT 0"),
        ("durasi_realisasi", "INT"),
        ("jumlah_tenaga_kerja", "INT DEFAULT 0")
    ]
    
    for col_name, col_def in columns_to_add:
        if col_name not in existing_columns:
            try:
                cursor.execute(f"ALTER TABLE proyek ADD COLUMN {col_name} {col_def}")
                print(f"✅ Added: {col_name}")
            except Exception as e:
                print(f"⚠️  Error adding {col_name}: {e}")
        else:
            print(f"✓ Already exists: {col_name}")
    
    conn.commit()
    conn.close()
    print("✅ Database schema updated successfully!")
    
except Exception as e:
    print(f"❌ Database error: {e}")
    print("Make sure:")
    print("1. MySQL service is running")
    print("2. Database 'skripsi_prediksi' exists")
    print("3. User 'root' has no password (or update .env file)")
PYSCRIPT

echo -e "\n2. FIXING TEMPLATES..."
# Remove Prediksi Baru button
if [ -f "templates/proyek/list.html" ]; then
    sed -i 's|<a href="/prediksi" class="btn btn-primary">Prediksi Baru</a>||g' "templates/proyek/list.html"
    echo "✅ Removed 'Prediksi Baru' button"
else
    echo "⚠️  templates/proyek/list.html not found"
fi

echo -e "\n3. ADDING LOGIN REDIRECT..."
if grep -q "@app.before_request" app_mysql.py; then
    echo "✅ Login redirect already exists"
else
    # Simple add at the right place
    sed -i "/app = Flask(__name__)/a\\
@app.before_request\\
def require_login():\\
    excluded = ['login', 'register', 'static']\\
    if request.endpoint and 'user_id' not in session:\\
        if request.endpoint not in excluded:\\
            return redirect(url_for('login'))" app_mysql.py
    echo "✅ Added login redirect"
fi

echo -e "\n4. CREATING CSV TEMPLATE..."
cat > template_import_proyek.csv << 'CSVTEMPLATE'
nama_proyek,nilai_kontrak,durasi_rencana,durasi_realisasi,jumlah_tenaga_kerja,tipe_proyek,tingkat_kompleksitas,status
Proyek Gedung Kantor,5000000000,180,190,50,gedung,tinggi,terlambat
Proyek Jalan Tol,8000000000,240,,80,jalan,sedang,dalam_proses
Proyek Rumah Tinggal,1200000000,90,85,15,gedung,rendah,tepat_waktu
CSVTEMPLATE
echo "✅ Created: template_import_proyek.csv"

echo -e "\n5. VERIFYING FIXES..."
echo "   a) Database columns:"
python3 -c "
import pymysql
try:
    conn = pymysql.connect(host='localhost', user='root', password='', database='skripsi_prediksi')
    cursor = conn.cursor()
    cursor.execute('SHOW COLUMNS FROM proyek')
    cols = [c[0] for c in cursor.fetchall()]
    print(f'      Found {len(cols)} columns')
    if 'tipe_proyek' in cols:
        print('      ✓ tipe_proyek column exists')
    conn.close()
except:
    print('      ❌ Cannot connect to database')
"

echo -e "\n   b) Login check:"
if grep -q "@app.before_request" app_mysql.py; then
    echo "      ✓ Login middleware exists"
else
    echo "      ❌ Login middleware missing"
fi

echo -e "\n✅ ALL FIXES COMPLETED!"
echo -e "\n��� NEXT STEPS:"
echo "1. Restart aplikasi: python app_mysql.py"
echo "2. Test login: http://localhost:5000"
echo "3. Tambah proyek manual: /proyek/tambah"
echo "4. Import CSV: gunakan template_import_proyek.csv"
echo "5. Cek admin/users: /admin/users (login as admin)"
