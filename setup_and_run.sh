#!/bin/bash
echo "=== SETUP APLIKASI SKRIPSI ==="
echo

# 1. Install dependencies
echo "1. Menginstall dependencies..."
python -m pip install --upgrade pip
pip install flask pymysql pandas numpy scikit-learn joblib matplotlib python-dotenv

# 2. Cek install
echo -e "\n2. Mengecek library..."
python -c "
import sys
print(f'Python: {sys.version}')
libs = ['flask', 'pymysql', 'pandas', 'numpy', 'sklearn', 'joblib']
all_ok = True
for lib in libs:
    try:
        __import__(lib)
        print(f'  {lib}: ✅')
    except:
        print(f'  {lib}: ❌')
        all_ok = False

if all_ok:
    print('\n✅ Semua library siap!')
else:
    print('\n❌ Ada library yang missing')
"

# 3. Run aplikasi
echo -e "\n3. Menjalankan aplikasi..."
echo "   Buka: http://localhost:5000"
echo "   Login: admin / admin123"
echo
python app_mysql.py
