# train_model.py
import sqlite3
from pathlib import Path
import pandas as pd
import joblib
import json
import numpy as np
import matplotlib.pyplot as plt

from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import OneHotEncoder
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
)

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "proyek.db"
MODEL_DIR = BASE_DIR / "model"
STATIC_IMG_DIR = BASE_DIR / "static" / "img"

MODEL_DIR.mkdir(exist_ok=True)
STATIC_IMG_DIR.mkdir(parents=True, exist_ok=True)


def load_data_from_db():
    conn = sqlite3.connect(DB_PATH)
    query = """
    SELECT
        nama_proyek,
        nilai_kontrak,
        durasi_rencana,
        durasi_realisasi,
        jumlah_tenaga_kerja,
        tipe_proyek,
        jumlah_perubahan_desain,
        tingkat_kompleksitas,
        status
    FROM proyek_histori
    WHERE status IS NOT NULL
    """
    df = pd.read_sql_query(query, conn)
    conn.close()
    return df


def main():
    df = load_data_from_db()
    if df.empty:
        print("Data di proyek_histori kosong atau belum ada status. Isi dulu lewat aplikasi.")
        return

    # Feature & label
    feature_cols_num = [
        "nilai_kontrak",
        "durasi_rencana",
        "jumlah_tenaga_kerja",
        "jumlah_perubahan_desain",
    ]
    feature_cols_cat = [
        "tipe_proyek",
        "tingkat_kompleksitas",
    ]

    X_num = df[feature_cols_num].fillna(0)
    X_cat = df[feature_cols_cat].fillna("tidak_diketahui")
    y = df["status"]  # 'tepat_waktu' / 'terlambat'

    encoder = OneHotEncoder(handle_unknown="ignore", sparse_output=False)
    X_cat_enc = encoder.fit_transform(X_cat)

    X_final = np.hstack([X_num.values, X_cat_enc])

    X_train, X_test, y_train, y_test = train_test_split(
        X_final, y, test_size=0.2, random_state=42, stratify=y
    )

    rf = RandomForestClassifier(
        n_estimators=300,
        max_depth=None,
        random_state=42,
        n_jobs=-1,
    )
    rf.fit(X_train, y_train)

    y_pred = rf.predict(X_test)

    acc = accuracy_score(y_test, y_pred)
    prec = precision_score(y_test, y_pred, pos_label="terlambat")
    rec = recall_score(y_test, y_pred, pos_label="terlambat")
    f1 = f1_score(y_test, y_pred, pos_label="terlambat")
    cm = confusion_matrix(y_test, y_pred, labels=["tepat_waktu", "terlambat"])

    # Simpan metrics ke JSON
    metrics = {
        "accuracy": acc,
        "precision_terlambat": prec,
        "recall_terlambat": rec,
        "f1_terlambat": f1,
        "confusion_matrix": {
            "labels": ["tepat_waktu", "terlambat"],
            "matrix": cm.tolist(),
        },
    }

    joblib.dump(rf, MODEL_DIR / "model_rf.pkl")
    joblib.dump(encoder, MODEL_DIR / "encoder.pkl")

    with open(MODEL_DIR / "metrics.json", "w") as f:
        json.dump(metrics, f, indent=2)

    # Feature importance
    num_names = feature_cols_num
    cat_names = encoder.get_feature_names_out(feature_cols_cat).tolist()
    all_feature_names = num_names + cat_names
    importances = rf.feature_importances_

    feature_importances = list(zip(all_feature_names, importances))
    feature_importances.sort(key=lambda x: x[1], reverse=True)

    # Plot feature importance
    top_feat = feature_importances[:10]
    labels = [f[0] for f in top_feat]
    vals = [f[1] for f in top_feat]

    plt.figure(figsize=(8, 4))
    plt.barh(labels, vals)
    plt.gca().invert_yaxis()
    plt.title("Top Feature Importance")
    plt.tight_layout()
    plt.savefig(STATIC_IMG_DIR / "feature_importance.png")
    plt.close()

    # Plot confusion matrix
    fig, ax = plt.subplots(figsize=(4, 4))
    im = ax.imshow(cm)
    ax.set_xticks([0, 1])
    ax.set_yticks([0, 1])
    ax.set_xticklabels(["tepat_waktu", "terlambat"], rotation=45, ha="right")
    ax.set_yticklabels(["tepat_waktu", "terlambat"])
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(j, i, cm[i, j], ha="center", va="center")
    ax.set_xlabel("Prediksi")
    ax.set_ylabel("Aktual")
    ax.set_title("Confusion Matrix")
    plt.tight_layout()
    plt.savefig(STATIC_IMG_DIR / "confusion_matrix.png")
    plt.close()

    print("Training selesai. Model & grafik tersimpan.")


if __name__ == "__main__":
    main()
