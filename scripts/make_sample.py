"""Regenerate the bundled sample statement. Every transaction is invented.

python scripts/make_sample.py
"""

import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).parents[1] / "src/expense_tracker/static/sample-statement.csv"
START, END = date(2026, 3, 1), date(2026, 11, 30)

MONTHLY = [  # (day, description, low, high) in whole lira; negative is money out
    (1, "MAAŞ ÖDEMESİ - PART TIME", 31000, 34000),
    (2, "KİRA ÖDEMESİ", -9500, -9500),
    (5, "KYK BURS", 4000, 4000),
    (8, "TURKCELL FATURA", -420, -470),
    (12, "SPOTIFY P1A2B3", -99, -99),
    (15, "ELEKTRİK FATURA TAHSİLAT", -380, -760),
    (18, "HAVALE - BİRİKİM HESABI", -3000, -3000),
    (21, "NETFLIX.COM", -230, -230),
]
FREQUENT = [  # (chance per day, description, low, high)
    (0.30, "MİGROS TİC. A.Ş. KADIKÖY", -180, -1150),
    (0.18, "BİM A.Ş. 4417", -90, -520),
    (0.28, "KAHVE DURAĞI MODA", -95, -240),
    (0.15, "YEMEKSEPETI", -260, -620),
    (0.22, "İSTANBULKART DOLUM", -100, -300),
    (0.06, "TRENDYOL", -300, -2400),
    (0.03, "GÜNEŞ ECZANESİ", -120, -680),
    (0.03, "UDEMY ONLINE COURSE", -250, -450),
    (0.04, "BILETIX", -450, -1400),
    (0.04, "ATM NAKİT ÇEKİM", -500, -1500),
    (0.05, "POS 88213 ÖZKAN LTD", -150, -900),
]


def tr(value: float) -> str:
    return f"{value:,.2f}".translate(str.maketrans(",.", ".,"))


def main() -> None:
    rng = random.Random(8)
    lines = ["Hesap Hareketleri;;;", "Hesap Sahibi;ÖRNEK KULLANICI;;", ";;;"]
    lines.append("İşlem Tarihi;Açıklama;Tutar (TL);Bakiye")
    balance, day = 12500.0, START
    while day <= END:
        entries = [(d, lo, hi) for on, d, lo, hi in MONTHLY if on == day.day]
        entries += [(d, lo, hi) for chance, d, lo, hi in FREQUENT if rng.random() < chance]
        if day == date(2026, 11, 14):
            entries.append(("TRENDYOL İADE", 640, 640))
        for description, low, high in entries:
            amount = round(rng.uniform(low, high), 2) if low != high else float(low)
            balance += amount
            lines.append(f"{day:%d.%m.%Y};{description};{tr(amount)};{tr(balance)}")
        day += timedelta(days=1)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
