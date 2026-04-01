# app_mysql.py
import os
from pathlib import Path
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, jsonify
)
import pymysql
import pandas as pd
import joblib
import json
import numpy as np
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import datetime
from dotenv import load_dotenv
from flask import has_request_context  # ✅ FIX: untuk audit log aman

load_dotenv()
BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY') or os.urandom(32)  # ✅ FIX: jangan None

# ========== KONEKSI MYSQL ==========
def get_db_connection():
    return pymysql.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_NAME'),
        charset='utf8mb4',
        cursorclass=pymysql.cursors.DictCursor
    )

# ========== DECORATORS ==========
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            flash('Harus login terlebih dahulu', 'danger')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            flash('Harus login terlebih dahulu', 'danger')
            return redirect(url_for('login'))
        if session.get('role') != 'admin':
            flash('Akses ditolak. Hanya untuk admin.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return wrapper

# ========== INISIALISASI DATABASE ==========
def init_database():
    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ FIX: users ditambah is_active & updated_at (karena dipakai di admin_users_edit)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INT AUTO_INCREMENT PRIMARY KEY,
        username VARCHAR(50) UNIQUE NOT NULL,
        password_hash VARCHAR(255) NOT NULL,
        role ENUM('admin', 'user') DEFAULT 'user',
        nama_lengkap VARCHAR(100),
        email VARCHAR(100),
        is_active BOOLEAN DEFAULT TRUE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NULL DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP
    )
    ''')

    # Tabel faktor penyebab dengan bobot
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS faktor_penyebab (
        id INT AUTO_INCREMENT PRIMARY KEY,
        nama_faktor VARCHAR(100) NOT NULL,
        deskripsi TEXT,
        tipe ENUM('numerik', 'kategorikal') NOT NULL,
        bobot FLOAT DEFAULT 1.0,
        is_active BOOLEAN DEFAULT TRUE,
        min_value FLOAT,
        max_value FLOAT,
        kategori_values TEXT,
        created_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        FOREIGN KEY (created_by) REFERENCES users(id)
    )
    ''')

    # ✅ FIX: proyek ditambah kolom tipe_proyek (karena dipakai di insert/query/export)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS proyek (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        nama_proyek VARCHAR(255) NOT NULL,
        nilai_kontrak DECIMAL(15,2),
        durasi_rencana INT,
        durasi_realisasi INT,
        jumlah_tenaga_kerja INT,
        tipe_proyek VARCHAR(100),
        status ENUM('tepat_waktu', 'terlambat', 'dalam_proses'),
        tingkat_kompleksitas ENUM('rendah', 'sedang', 'tinggi'),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )
    ''')

    # Tabel nilai faktor per proyek
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS proyek_faktor (
        id INT AUTO_INCREMENT PRIMARY KEY,
        proyek_id INT NOT NULL,
        faktor_id INT NOT NULL,
        nilai VARCHAR(255),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (proyek_id) REFERENCES proyek(id),
        FOREIGN KEY (faktor_id) REFERENCES faktor_penyebab(id),
        UNIQUE KEY unique_proyek_faktor (proyek_id, faktor_id)
    )
    ''')

    # Tabel log prediksi
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS log_prediksi (
        id INT AUTO_INCREMENT PRIMARY KEY,
        proyek_id INT,
        hasil_prediksi VARCHAR(50),
        probabilitas FLOAT,
        faktor_yang_mempengaruhi TEXT,
        dibuat_oleh INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (proyek_id) REFERENCES proyek(id),
        FOREIGN KEY (dibuat_oleh) REFERENCES users(id)
    )
    ''')

    # Tabel audit trail
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS audit_trail (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT,
        action VARCHAR(100),
        table_name VARCHAR(50),
        record_id INT,
        old_values TEXT,
        new_values TEXT,
        ip_address VARCHAR(45),
        user_agent TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )
    ''')

    # Buat admin default jika belum ada
    cursor.execute("SELECT COUNT(*) as count FROM users WHERE role = 'admin'")
    if cursor.fetchone()['count'] == 0:
        password_hash = generate_password_hash('admin123')
        cursor.execute(
            "INSERT INTO users (username, password_hash, role, nama_lengkap) VALUES (%s, %s, %s, %s)",
            ('admin', password_hash, 'admin', 'Administrator Sistem')
        )
        print("✅ Admin default dibuat: username=admin, password=admin123")

    # Buat faktor default jika belum ada
    cursor.execute("SELECT COUNT(*) as count FROM faktor_penyebab")
    if cursor.fetchone()['count'] == 0:
        faktor_default = [
            ('Nilai Kontrak', 'Besaran nilai kontrak proyek', 'numerik', 1.0, 100000000, 10000000000),
            ('Durasi Rencana', 'Durasi yang direncanakan (hari)', 'numerik', 1.0, 30, 365),
            ('Jumlah Tenaga Kerja', 'Total tenaga kerja yang dialokasikan', 'numerik', 1.0, 5, 100),
            ('Tipe Proyek', 'Jenis proyek konstruksi', 'kategorikal', 1.0, None, None),
            ('Tingkat Kompleksitas', 'Tingkat kesulitan proyek', 'kategorikal', 1.0, None, None),
            ('Perubahan Desain', 'Frekuensi perubahan desain', 'numerik', 1.0, 0, 20)
        ]

        for nama, deskripsi, tipe, bobot, min_val, max_val in faktor_default:
            cursor.execute('''
                INSERT INTO faktor_penyebab
                (nama_faktor, deskripsi, tipe, bobot, min_value, max_value, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, 1)
            ''', (nama, deskripsi, tipe, bobot, min_val, max_val))

        cursor.execute("UPDATE faktor_penyebab SET kategori_values = %s WHERE nama_faktor = %s",
                       ('["gedung", "jalan", "jembatan", "instalasi"]', 'Tipe Proyek'))
        cursor.execute("UPDATE faktor_penyebab SET kategori_values = %s WHERE nama_faktor = %s",
                       ('["rendah", "sedang", "tinggi"]', 'Tingkat Kompleksitas'))

        print("✅ Faktor default telah ditambahkan")

    conn.commit()
    cursor.close()
    conn.close()

# ========== LOAD MODEL ==========
def load_ml_model():
    try:
        model = joblib.load(BASE_DIR / 'model' / 'model_rf.pkl')
        encoder = joblib.load(BASE_DIR / 'model' / 'encoder.pkl')
        with open(BASE_DIR / 'model' / 'metrics.json') as f:
            metrics = json.load(f)
        return model, encoder, metrics
    except Exception as e:
        print(f"⚠️ Model tidak ditemukan: {e}")
        return None, None, None

model, encoder, metrics = load_ml_model()

# ========== HELPER FUNCTIONS ==========
def log_audit(user_id, action, table_name, record_id=None, old_values=None, new_values=None):
    """Mencatat semua aktivitas penting ke audit trail"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ FIX: aman di luar request context
    ip = request.remote_addr if has_request_context() else None
    ua = request.user_agent.string if has_request_context() else None

    cursor.execute('''
        INSERT INTO audit_trail
        (user_id, action, table_name, record_id, old_values, new_values, ip_address, user_agent)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    ''', (
        user_id, action, table_name, record_id,
        json.dumps(old_values, default=str) if old_values else None,
        json.dumps(new_values, default=str) if new_values else None,
        ip, ua
    ))

    conn.commit()
    cursor.close()
    conn.close()

def get_faktor_aktif():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM faktor_penyebab WHERE is_active = TRUE ORDER BY id")
    faktor = cursor.fetchall()
    cursor.close()
    conn.close()
    return faktor

# ========== ROUTES: AUTHENTICATION ==========
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password'].strip()

        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
        user = cursor.fetchone()
        conn.close()

        # ✅ FIX: cek is_active juga
        if user and user.get('is_active', 1) and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            session['nama_lengkap'] = user['nama_lengkap']

            log_audit(user['id'], 'LOGIN', 'users', user['id'])
            flash('Login berhasil!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Username/password salah atau akun nonaktif', 'danger')

    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password'].strip()
        nama_lengkap = request.form['nama_lengkap'].strip()

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
        if cursor.fetchone():
            flash('Username sudah digunakan', 'danger')
            conn.close()
            return render_template('register.html')

        password_hash = generate_password_hash(password)
        cursor.execute(
            "INSERT INTO users (username, password_hash, nama_lengkap, role) VALUES (%s, %s, %s, 'user')",
            (username, password_hash, nama_lengkap)
        )

        conn.commit()
        user_id = cursor.lastrowid
        conn.close()

        log_audit(user_id, 'REGISTER', 'users', user_id)
        flash('Registrasi berhasil! Silakan login.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')

@app.route('/logout')
def logout():
    if 'user_id' in session:
        log_audit(session['user_id'], 'LOGOUT', 'users', session['user_id'])
    session.clear()
    flash('Anda telah logout', 'info')
    return redirect(url_for('login'))

# ========== ROUTES: DASHBOARD ==========
@app.route('/')
@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db_connection()
    cursor = conn.cursor()

    user_id = session['user_id']
    role = session['role']

    total_proyek = 0
    total_terlambat = 0
    total_tepat = 0
    avg_rencana = 0
    avg_realisasi = 0
    per_tipe_labels = []
    per_tipe_values = []

    if role == 'admin':
        cursor.execute("SELECT COUNT(*) as total FROM proyek")
        total_proyek = (cursor.fetchone() or {}).get('total', 0)

        cursor.execute("SELECT COUNT(*) as total FROM proyek WHERE status = 'terlambat'")
        total_terlambat = (cursor.fetchone() or {}).get('total', 0)

        cursor.execute("SELECT COUNT(*) as total FROM proyek WHERE status = 'tepat_waktu'")
        total_tepat = (cursor.fetchone() or {}).get('total', 0)

        if total_proyek > 0:
            cursor.execute("SELECT AVG(durasi_rencana) as avg FROM proyek WHERE durasi_rencana IS NOT NULL")
            avg_rencana = float((cursor.fetchone() or {}).get('avg') or 0)

            cursor.execute("SELECT AVG(durasi_realisasi) as avg FROM proyek WHERE durasi_realisasi IS NOT NULL")
            avg_realisasi = float((cursor.fetchone() or {}).get('avg') or 0)
    else:
        cursor.execute("SELECT COUNT(*) as total FROM proyek WHERE user_id = %s", (user_id,))
        total_proyek = (cursor.fetchone() or {}).get('total', 0)

        cursor.execute("SELECT COUNT(*) as total FROM proyek WHERE user_id = %s AND status = 'terlambat'", (user_id,))
        total_terlambat = (cursor.fetchone() or {}).get('total', 0)

        cursor.execute("SELECT COUNT(*) as total FROM proyek WHERE user_id = %s AND status = 'tepat_waktu'", (user_id,))
        total_tepat = (cursor.fetchone() or {}).get('total', 0)

        if total_proyek > 0:
            cursor.execute("SELECT AVG(durasi_rencana) as avg FROM proyek WHERE user_id = %s AND durasi_rencana IS NOT NULL", (user_id,))
            avg_rencana = float((cursor.fetchone() or {}).get('avg') or 0)

    pct_terlambat = round((total_terlambat / total_proyek * 100), 2) if total_proyek > 0 else 0
    pct_tepat = round((total_tepat / total_proyek * 100), 2) if total_proyek > 0 else 0

    conn.close()

    return render_template('dashboard.html',
                           role=role,
                           total_proyek=total_proyek,
                           total_terlambat=total_terlambat,
                           total_tepat=total_tepat,
                           pct_terlambat=pct_terlambat,
                           pct_tepat=pct_tepat,
                           avg_rencana=avg_rencana,
                           avg_realisasi=avg_realisasi,
                           per_tipe_labels=per_tipe_labels,
                           per_tipe_values=per_tipe_values)

# ========== ROUTES: MANAJEMEN FAKTOR (ADMIN ONLY) ==========
@app.route('/admin/faktor')
@admin_required
def admin_faktor():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM faktor_penyebab ORDER BY is_active DESC, id")
    faktor_list = cursor.fetchall()
    conn.close()
    return render_template('admin/faktor.html', faktor_list=faktor_list)

@app.route('/admin/faktor/tambah', methods=['GET', 'POST'])
@admin_required
def admin_faktor_tambah():
    if request.method == 'POST':
        nama = request.form['nama_faktor']
        deskripsi = request.form['deskripsi']
        tipe = request.form['tipe']
        bobot = float(request.form['bobot'])

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute('''
            INSERT INTO faktor_penyebab
            (nama_faktor, deskripsi, tipe, bobot, created_by)
            VALUES (%s, %s, %s, %s, %s)
        ''', (nama, deskripsi, tipe, bobot, session['user_id']))

        faktor_id = cursor.lastrowid

        log_audit(session['user_id'], 'CREATE', 'faktor_penyebab', faktor_id,
                  None, {'nama_faktor': nama, 'tipe': tipe, 'bobot': bobot})

        conn.commit()
        conn.close()

        flash('Faktor berhasil ditambahkan', 'success')
        return redirect(url_for('admin_faktor'))

    return render_template('admin/faktor_form.html', faktor=None)

@app.route('/admin/faktor/edit/<int:faktor_id>', methods=['GET', 'POST'])
@admin_required
def admin_faktor_edit(faktor_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        cursor.execute("SELECT * FROM faktor_penyebab WHERE id = %s", (faktor_id,))
        old_data = cursor.fetchone()

        nama = request.form['nama_faktor']
        deskripsi = request.form['deskripsi']
        tipe = request.form['tipe']
        bobot = float(request.form['bobot'])
        is_active = 1 if 'is_active' in request.form else 0

        cursor.execute('''
            UPDATE faktor_penyebab
            SET nama_faktor = %s, deskripsi = %s, tipe = %s,
                bobot = %s, is_active = %s, updated_at = NOW()
            WHERE id = %s
        ''', (nama, deskripsi, tipe, bobot, is_active, faktor_id))

        new_data = {
            'nama_faktor': nama,
            'tipe': tipe,
            'bobot': bobot,
            'is_active': bool(is_active)
        }

        log_audit(session['user_id'], 'UPDATE', 'faktor_penyebab', faktor_id, old_data, new_data)

        conn.commit()
        conn.close()

        flash('Faktor berhasil diperbarui', 'success')
        return redirect(url_for('admin_faktor'))

    cursor.execute("SELECT * FROM faktor_penyebab WHERE id = %s", (faktor_id,))
    faktor = cursor.fetchone()
    conn.close()

    if not faktor:
        flash('Faktor tidak ditemukan', 'danger')
        return redirect(url_for('admin_faktor'))

    return render_template('admin/faktor_form.html', faktor=faktor)

@app.route('/admin/faktor/hapus/<int:faktor_id>')
@admin_required
def admin_faktor_hapus(faktor_id):
    # ✅ FIX: soft delete biar aman dari FK kalau faktor sudah dipakai di proyek_faktor
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM faktor_penyebab WHERE id = %s", (faktor_id,))
    old_data = cursor.fetchone()

    cursor.execute("UPDATE faktor_penyebab SET is_active = 0 WHERE id = %s", (faktor_id,))

    log_audit(session['user_id'], 'DEACTIVATE', 'faktor_penyebab', faktor_id, old_data, {'is_active': False})

    conn.commit()
    conn.close()

    flash('Faktor berhasil dinonaktifkan', 'success')
    return redirect(url_for('admin_faktor'))

# ========== ROUTES: PREDIKSI ==========
@app.route('/prediksi', methods=['GET', 'POST'])
@login_required
def prediksi():
    faktor_list = get_faktor_aktif()

    if request.method == 'POST':
        try:
            nama_proyek = request.form['nama_proyek']

            faktor_values = {}
            for faktor in faktor_list:
                field_name = f"faktor_{faktor['id']}"
                if field_name in request.form:
                    faktor_values[faktor['id']] = request.form[field_name]

            total_skor = 0
            total_bobot = 0
            faktor_pengaruh = []

            for faktor in faktor_list:
                fid = faktor['id']
                if fid in faktor_values:
                    try:
                        nilai = float(faktor_values[fid])
                        if faktor['min_value'] is not None and faktor['max_value'] is not None:
                            denom = (faktor['max_value'] - faktor['min_value']) or 1
                            normalized = (nilai - faktor['min_value']) / denom
                            skor = normalized * faktor['bobot']
                            total_skor += skor
                            total_bobot += faktor['bobot']

                            faktor_pengaruh.append({
                                'nama': faktor['nama_faktor'],
                                'nilai': nilai,
                                'bobot': faktor['bobot'],
                                'kontribusi': skor
                            })
                    except ValueError:
                        pass

            probabilitas = (total_skor / total_bobot) * 100 if total_bobot > 0 else 0
            hasil_prediksi = 'berisiko_tinggi' if probabilitas > 60 else 'berisiko_rendah'

            conn = get_db_connection()
            cursor = conn.cursor()

            cursor.execute('''
                INSERT INTO proyek
                (user_id, nama_proyek, status)
                VALUES (%s, %s, 'dalam_proses')
            ''', (session['user_id'], nama_proyek))

            proyek_id = cursor.lastrowid

            for fid, nilai in faktor_values.items():
                cursor.execute('''
                    INSERT INTO proyek_faktor (proyek_id, faktor_id, nilai)
                    VALUES (%s, %s, %s)
                ''', (proyek_id, fid, str(nilai)))

            cursor.execute('''
                INSERT INTO log_prediksi
                (proyek_id, hasil_prediksi, probabilitas, faktor_yang_mempengaruhi, dibuat_oleh)
                VALUES (%s, %s, %s, %s, %s)
            ''', (
                proyek_id,
                hasil_prediksi,
                probabilitas,
                json.dumps(faktor_pengaruh, default=str),
                session['user_id']
            ))

            log_id = cursor.lastrowid

            status_proyek = 'terlambat' if hasil_prediksi == 'berisiko_tinggi' else 'tepat_waktu'
            cursor.execute("UPDATE proyek SET status = %s WHERE id = %s", (status_proyek, proyek_id))

            conn.commit()
            conn.close()

            log_audit(session['user_id'], 'CREATE_PREDICTION', 'log_prediksi', log_id, None,
                      {'proyek_id': proyek_id, 'hasil': hasil_prediksi, 'probabilitas': probabilitas})

            result = {
                'success': True,
                'nama_proyek': nama_proyek,
                'hasil_prediksi': hasil_prediksi,
                'probabilitas': round(probabilitas, 2),
                'faktor_pengaruh': faktor_pengaruh,
                'proyek_id': proyek_id
            }

            return render_template('prediksi.html', faktor_list=faktor_list, result=result)

        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')

    return render_template('prediksi.html', faktor_list=faktor_list, result=None)

# ========== ROUTES: MANAJEMEN PROYEK ==========
@app.route('/proyek')
@login_required
def daftar_proyek():
    conn = get_db_connection()
    cursor = conn.cursor()

    user_id = session['user_id']
    role = session['role']
    search_query = request.args.get('q', '').strip()

    if role == 'admin':
        if search_query:
            cursor.execute('''
                SELECT p.*, u.username, u.nama_lengkap
                FROM proyek p
                JOIN users u ON p.user_id = u.id
                WHERE p.nama_proyek LIKE %s
                   OR p.tipe_proyek LIKE %s
                   OR u.nama_lengkap LIKE %s
                ORDER BY p.created_at DESC
            ''', (f'%{search_query}%', f'%{search_query}%', f'%{search_query}%'))
        else:
            cursor.execute('''
                SELECT p.*, u.username, u.nama_lengkap
                FROM proyek p
                JOIN users u ON p.user_id = u.id
                ORDER BY p.created_at DESC
            ''')
    else:
        if search_query:
            cursor.execute('''
                SELECT p.*, u.username, u.nama_lengkap
                FROM proyek p
                JOIN users u ON p.user_id = u.id
                WHERE p.user_id = %s
                  AND (p.nama_proyek LIKE %s OR p.tipe_proyek LIKE %s)
                ORDER BY p.created_at DESC
            ''', (user_id, f'%{search_query}%', f'%{search_query}%'))
        else:
            cursor.execute('''
                SELECT p.*, u.username, u.nama_lengkap
                FROM proyek p
                JOIN users u ON p.user_id = u.id
                WHERE p.user_id = %s
                ORDER BY p.created_at DESC
            ''', (user_id,))

    proyek_list = cursor.fetchall()
    conn.close()

    return render_template('proyek/list.html', proyek_list=proyek_list, search_query=search_query)

@app.route('/proyek/<int:proyek_id>')
@login_required
def detail_proyek(proyek_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM proyek WHERE id = %s", (proyek_id,))
    proyek = cursor.fetchone()

    if not proyek:
        flash('Proyek tidak ditemukan', 'danger')
        return redirect(url_for('daftar_proyek'))

    if session['role'] != 'admin' and proyek['user_id'] != session['user_id']:
        flash('Akses ditolak', 'danger')
        return redirect(url_for('daftar_proyek'))

    cursor.execute('''
        SELECT pf.*, fp.nama_faktor, fp.deskripsi, fp.bobot
        FROM proyek_faktor pf
        JOIN faktor_penyebab fp ON pf.faktor_id = fp.id
        WHERE pf.proyek_id = %s
    ''', (proyek_id,))
    faktor_proyek = cursor.fetchall()

    cursor.execute('''
        SELECT * FROM log_prediksi
        WHERE proyek_id = %s
        ORDER BY created_at DESC
    ''', (proyek_id,))
    riwayat_prediksi = cursor.fetchall()

    conn.close()

    return render_template('proyek/detail.html',
                           proyek=proyek,
                           faktor_proyek=faktor_proyek,
                           riwayat_prediksi=riwayat_prediksi)

# ========== ROUTES: LAPORAN & ANALITIK ==========
@app.route('/laporan')
@login_required
def laporan():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) as total FROM proyek")
    total_proyek = cursor.fetchone()['total']

    cursor.execute("SELECT COUNT(*) as total FROM proyek WHERE status = 'terlambat'")
    terlambat = cursor.fetchone()['total']

    cursor.execute("SELECT COUNT(*) as total FROM proyek WHERE status = 'tepat_waktu'")
    tepat_waktu = cursor.fetchone()['total']

    cursor.execute('''
        SELECT
            DATE_FORMAT(created_at, '%Y-%m') as bulan,
            COUNT(*) as total,
            SUM(CASE WHEN status = 'terlambat' THEN 1 ELSE 0 END) as terlambat
        FROM proyek
        GROUP BY DATE_FORMAT(created_at, '%Y-%m')
        ORDER BY bulan DESC
        LIMIT 6
    ''')
    tren_bulanan = cursor.fetchall()

    # Catatan: AVG(pf.nilai) bisa aneh kalau nilai bukan numerik (karena VARCHAR).
    # Dibiarkan sama seperti punyamu, tapi kalau mau aman: filter fp.tipe='numerik' + CAST.
    cursor.execute('''
        SELECT
            fp.nama_faktor,
            COUNT(DISTINCT p.id) as jumlah_proyek,
            AVG(pf.nilai) as rata_nilai
        FROM proyek_faktor pf
        JOIN faktor_penyebab fp ON pf.faktor_id = fp.id
        JOIN proyek p ON pf.proyek_id = p.id
        WHERE p.status = 'terlambat'
        GROUP BY fp.id
        ORDER BY jumlah_proyek DESC
        LIMIT 5
    ''')
    faktor_berpengaruh = cursor.fetchall()

    conn.close()

    return render_template('laporan/index.html',
                           total_proyek=total_proyek,
                           terlambat=terlambat,
                           tepat_waktu=tepat_waktu,
                           tren_bulanan=tren_bulanan,
                           faktor_berpengaruh=faktor_berpengaruh)

# ========== PROYEK: TAMBAH MANUAL ==========
@app.route('/proyek/tambah', methods=['GET', 'POST'])
@login_required
def proyek_tambah():
    if request.method == 'POST':
        try:
            conn = get_db_connection()
            cursor = conn.cursor()

            data = {
                'user_id': session['user_id'],
                'nama_proyek': request.form['nama_proyek'],
                'nilai_kontrak': float(request.form.get('nilai_kontrak') or 0),
                'durasi_rencana': int(request.form.get('durasi_rencana') or 0),
                'durasi_realisasi': int(request.form.get('durasi_realisasi') or 0),
                'jumlah_tenaga_kerja': int(request.form.get('jumlah_tenaga_kerja') or 0),
                'tipe_proyek': request.form.get('tipe_proyek') or 'lainnya',
                'tingkat_kompleksitas': request.form.get('tingkat_kompleksitas') or 'sedang',
                'status': request.form.get('status') or 'dalam_proses'
            }

            if data['tipe_proyek'] == 'lainnya':
                data['tipe_proyek'] = request.form.get('tipe_proyek_lainnya', 'lainnya')

            cursor.execute('''
                INSERT INTO proyek
                (user_id, nama_proyek, nilai_kontrak, durasi_rencana,
                 durasi_realisasi, jumlah_tenaga_kerja, tipe_proyek,
                 tingkat_kompleksitas, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''', tuple(data.values()))

            conn.commit()
            proyek_id = cursor.lastrowid
            conn.close()

            log_audit(session['user_id'], 'CREATE', 'proyek', proyek_id, None, data)

            flash('Proyek berhasil ditambahkan!', 'success')
            return redirect(url_for('detail_proyek', proyek_id=proyek_id))

        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')

    return render_template('proyek/tambah.html')

# ========== PROYEK: IMPORT CSV ==========
@app.route('/proyek/import', methods=['POST'])
@login_required
def proyek_import():
    if 'file' not in request.files:
        flash('Pilih file CSV terlebih dahulu', 'danger')
        return redirect(url_for('daftar_proyek'))

    file = request.files['file']
    if file.filename == '':
        flash('File tidak dipilih', 'danger')
        return redirect(url_for('daftar_proyek'))

    if not file.filename.endswith('.csv'):
        flash('Hanya file CSV yang diperbolehkan', 'danger')
        return redirect(url_for('daftar_proyek'))

    try:
        import csv
        from io import TextIOWrapper

        csv_file = TextIOWrapper(file.stream, encoding='utf-8')
        reader = csv.DictReader(csv_file)

        required_fields = ['nama_proyek', 'nilai_kontrak', 'durasi_rencana']
        for field in required_fields:
            if field not in reader.fieldnames:
                flash(f'Kolom "{field}" harus ada di CSV', 'danger')
                return redirect(url_for('daftar_proyek'))

        conn = get_db_connection()
        cursor = conn.cursor()

        success_count = 0
        error_count = 0

        for row in reader:
            try:
                cursor.execute('''
                    INSERT INTO proyek
                    (user_id, nama_proyek, nilai_kontrak, durasi_rencana,
                     durasi_realisasi, jumlah_tenaga_kerja, tipe_proyek,
                     tingkat_kompleksitas, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ''', (
                    session['user_id'],
                    row.get('nama_proyek', ''),
                    float(row.get('nilai_kontrak', 0)),
                    int(row.get('durasi_rencana', 0)),
                    int(row.get('durasi_realisasi', 0)),
                    int(row.get('jumlah_tenaga_kerja', 0)),
                    row.get('tipe_proyek', 'lainnya'),
                    row.get('tingkat_kompleksitas', 'sedang'),
                    row.get('status', 'dalam_proses')
                ))
                success_count += 1
            except Exception as e:
                error_count += 1
                print(f"Error importing row: {e}")

        conn.commit()
        conn.close()

        flash(f'Import selesai: {success_count} berhasil, {error_count} gagal', 'success')
        log_audit(session['user_id'], 'IMPORT_CSV', 'proyek', None, None, {'count': success_count})

    except Exception as e:
        flash(f'Error import: {str(e)}', 'danger')

    return redirect(url_for('daftar_proyek'))

# ========== PROYEK: EXPORT CSV ==========
@app.route('/proyek/export')
@login_required
def proyek_export():
    import csv
    from io import StringIO
    from flask import make_response

    conn = get_db_connection()
    cursor = conn.cursor()

    user_id = session['user_id']
    role = session['role']

    if role == 'admin':
        cursor.execute('''
            SELECT p.*, u.username, u.nama_lengkap
            FROM proyek p
            JOIN users u ON p.user_id = u.id
            ORDER BY p.created_at DESC
        ''')
    else:
        cursor.execute('''
            SELECT p.*, u.username, u.nama_lengkap
            FROM proyek p
            JOIN users u ON p.user_id = u.id
            WHERE p.user_id = %s
            ORDER BY p.created_at DESC
        ''', (user_id,))

    proyek_list = cursor.fetchall()
    conn.close()

    output = StringIO()
    writer = csv.writer(output)

    writer.writerow([
        'ID', 'Nama Proyek', 'Nilai Kontrak', 'Durasi Rencana',
        'Durasi Realisasi', 'Jumlah Tenaga Kerja', 'Tipe Proyek',
        'Tingkat Kompleksitas', 'Status', 'Pemilik', 'Tanggal Dibuat'
    ])

    for proyek in proyek_list:
        writer.writerow([
            proyek['id'],
            proyek.get('nama_proyek'),
            proyek.get('nilai_kontrak'),
            proyek.get('durasi_rencana'),
            proyek.get('durasi_realisasi'),
            proyek.get('jumlah_tenaga_kerja'),
            proyek.get('tipe_proyek'),
            proyek.get('tingkat_kompleksitas'),
            proyek.get('status'),
            proyek.get('nama_lengkap') or proyek.get('username'),
            proyek['created_at'].strftime('%Y-%m-%d %H:%M:%S') if proyek.get('created_at') else ''
        ])

    output.seek(0)
    response = make_response(output.getvalue())
    response.headers['Content-Type'] = 'text/csv'
    response.headers['Content-Disposition'] = f'attachment; filename=proyek_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'

    log_audit(session['user_id'], 'EXPORT_CSV', 'proyek', None, None, {'count': len(proyek_list)})

    return response

# ========== ADMIN: KELOLA USER ==========
@app.route('/admin/users')
@admin_required
def admin_users():
    conn = get_db_connection()
    cursor = conn.cursor()

    search = request.args.get('search', '')

    if search:
        cursor.execute('''
            SELECT * FROM users
            WHERE username LIKE %s OR nama_lengkap LIKE %s OR email LIKE %s
            ORDER BY created_at DESC
        ''', (f'%{search}%', f'%{search}%', f'%{search}%'))
    else:
        cursor.execute('SELECT * FROM users ORDER BY created_at DESC')

    users = cursor.fetchall()
    conn.close()

    return render_template('admin/users.html', users=users, search=search)

@app.route('/admin/users/tambah', methods=['GET', 'POST'])
@admin_required
def admin_users_tambah():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        nama_lengkap = request.form['nama_lengkap']
        email = request.form.get('email', '')
        role = request.form['role']

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
        if cursor.fetchone():
            flash('Username sudah digunakan', 'danger')
            conn.close()
            return redirect(url_for('admin_users_tambah'))

        password_hash = generate_password_hash(password)

        cursor.execute('''
            INSERT INTO users (username, password_hash, nama_lengkap, email, role)
            VALUES (%s, %s, %s, %s, %s)
        ''', (username, password_hash, nama_lengkap, email, role))

        user_id = cursor.lastrowid
        conn.commit()
        conn.close()

        log_audit(session['user_id'], 'CREATE_USER', 'users', user_id, None, {
            'username': username,
            'role': role,
            'nama_lengkap': nama_lengkap
        })

        flash('User berhasil ditambahkan', 'success')
        return redirect(url_for('admin_users'))

    return render_template('admin/users_form.html', user=None)

@app.route('/admin/users/edit/<int:user_id>', methods=['GET', 'POST'])
@admin_required
def admin_users_edit(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        nama_lengkap = request.form['nama_lengkap']
        email = request.form.get('email', '')
        role = request.form['role']
        is_active = 1 if request.form.get('is_active') else 0
        new_password = request.form.get('new_password')

        if new_password:
            password_hash = generate_password_hash(new_password)
            cursor.execute('''
                UPDATE users
                SET nama_lengkap = %s, email = %s, role = %s,
                    is_active = %s, password_hash = %s, updated_at = NOW()
                WHERE id = %s
            ''', (nama_lengkap, email, role, is_active, password_hash, user_id))
        else:
            cursor.execute('''
                UPDATE users
                SET nama_lengkap = %s, email = %s, role = %s,
                    is_active = %s, updated_at = NOW()
                WHERE id = %s
            ''', (nama_lengkap, email, role, is_active, user_id))

        conn.commit()
        conn.close()

        log_audit(session['user_id'], 'UPDATE_USER', 'users', user_id, None, {
            'nama_lengkap': nama_lengkap,
            'role': role,
            'is_active': bool(is_active)
        })

        flash('User berhasil diperbarui', 'success')
        return redirect(url_for('admin_users'))

    cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()
    conn.close()

    if not user:
        flash('User tidak ditemukan', 'danger')
        return redirect(url_for('admin_users'))

    return render_template('admin/users_form.html', user=user)

@app.route('/admin/users/hapus/<int:user_id>')
@admin_required
def admin_users_hapus(user_id):
    # Lebih aman soft delete, tapi biar tetap sama seperti punyamu:
    if user_id == session['user_id']:
        flash('Tidak dapat menghapus akun sendiri', 'danger')
        return redirect(url_for('admin_users'))

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()

    cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))
    conn.commit()
    conn.close()

    if user:
        log_audit(session['user_id'], 'DELETE_USER', 'users', user_id, user, None)

    flash('User berhasil dihapus', 'success')
    return redirect(url_for('admin_users'))

# ========== API ENDPOINTS ==========
@app.route('/api/faktor')
@login_required
def api_faktor():
    faktor_list = get_faktor_aktif()
    return jsonify(faktor_list)

@app.route('/api/prediksi/history')
@login_required
def api_prediksi_history():
    conn = get_db_connection()
    cursor = conn.cursor()

    if session['role'] == 'admin':
        cursor.execute('''
            SELECT lp.*, p.nama_proyek, u.username
            FROM log_prediksi lp
            JOIN proyek p ON lp.proyek_id = p.id
            JOIN users u ON lp.dibuat_oleh = u.id
            ORDER BY lp.created_at DESC
            LIMIT 50
        ''')
    else:
        cursor.execute('''
            SELECT lp.*, p.nama_proyek, u.username
            FROM log_prediksi lp
            JOIN proyek p ON lp.proyek_id = p.id
            JOIN users u ON lp.dibuat_oleh = u.id
            WHERE lp.dibuat_oleh = %s
            ORDER BY lp.created_at DESC
            LIMIT 50
        ''', (session['user_id'],))

    history = cursor.fetchall()
    conn.close()

    for item in history:
        if item.get('faktor_yang_mempengaruhi'):
            item['faktor_yang_mempengaruhi'] = json.loads(item['faktor_yang_mempengaruhi'])

    return jsonify(history)

# ========== RUN APPLICATION ==========
if __name__ == '__main__':
    print("🚀 Inisialisasi database...")
    init_database()
    print("✅ Database siap!")
    print("📊 Admin default: username=admin, password=admin123")
    print("🌐 Server berjalan di http://localhost:5000")
    app.run(debug=True, port=5000)
