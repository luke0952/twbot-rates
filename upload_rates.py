import csv
import json
import os
import re
from decimal import Decimal
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import firebase_admin
from firebase_admin import credentials, firestore

project = "twbot-ec200"
today = datetime.now(ZoneInfo("Asia/Taipei")).date()
month = today.strftime("%Y-%m")

raw = Path("rates.csv").read_bytes()

for encoding in ("utf-8-sig", "cp950"):
    try:
        text = raw.decode(encoding)
        break
    except UnicodeDecodeError:
        continue
else:
    raise RuntimeError("CSV 編碼異常")

rows = list(csv.reader(text.splitlines()))

if not rows or rows[0][:5] != [
    "資料日期", "幣別", "匯率", "現金", "即期"
]:
    raise RuntimeError("CSV 欄位不符，停止寫入")

records = {}

for row in rows[1:]:
    if not any(row):
        continue

    if len(row) < 15:
        raise RuntimeError("CSV 資料欄位不足")

    if row[1] != "USD" or row[2] != "本行買入":
        raise RuntimeError("幣別或買入欄位異常")

    if row[12] != "本行賣出":
        raise RuntimeError("賣出欄位異常")

    date = datetime.strptime(row[0], "%Y%m%d").date()
    date_str = date.isoformat()

    if not date_str.startswith(month + "-") or date > today:
        raise RuntimeError("匯率日期異常")

    rate = row[4].strip()

    if not re.fullmatch(r"\d+(\.\d{1,5})?", rate):
        raise RuntimeError("匯率格式異常")

    value = Decimal(rate)

    if not Decimal("0") < value < Decimal("100"):
        raise RuntimeError("匯率數值異常")

    rate = format(value, ".5f")

    if date_str in records and records[date_str] != rate:
        raise RuntimeError("同日匯率不一致")

    records[date_str] = rate

if not records:
    raise RuntimeError("沒有有效匯率，停止寫入")

key = json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"])

if key["project_id"] != project:
    raise RuntimeError("Firebase 專案不符")

firebase_admin.initialize_app(
    credentials.Certificate(key),
    {"projectId": project}
)

db = firestore.client()
batch = db.batch()

for date, rate in records.items():
    ref = db.collection("exchangeRates").document("USD_" + date)

    batch.set(ref, {
        "date": date,
        "month": month,
        "currency": "USD",
        "spotBuying": rate,
        "source": "Bank of Taiwan",
        "updatedAt": firestore.SERVER_TIMESTAMP
    })

batch.commit()

for date, rate in records.items():
    saved = db.collection("exchangeRates").document(
        "USD_" + date
    ).get().to_dict()

    if not saved or saved["spotBuying"] != rate:
        raise RuntimeError("寫入後驗證失敗：" + date)

print("成功寫入並驗證", len(records), "筆匯率")
