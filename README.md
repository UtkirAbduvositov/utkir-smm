# Telegram shop bot (skelet)

Aiogram 3 asosidagi bot skeleti: majburiy obuna tekshiruvi, asosiy menyu (reply klaviatura), buyurtmalar ro'yxati, hisob ma'lumoti va oddiy admin statistikasi.

## Ishga tushirish

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # so'ng .env ichini to'ldiring
python main.py
```

## Sozlash

1. @BotFather orqali bot yarating va tokenini `BOT_TOKEN` ga yozing.
2. Majburiy obuna ishlashi uchun botni har bir kanalga **admin** qilib qo'shing. Aks holda obuna tekshiruvi ishlamaydi.
3. `REQUIRED_CHANNELS` formati: `Nomi|@username|https://t.me/username`.
4. `ADMIN_IDS` ga o'z Telegram ID ingizni yozing, so'ng botda `/admin` buyrug'ini yuboring.

## Keyingi qadamlar (hali qilinmagan)

- Katalog va xizmatlar ro'yxatini bazaga ko'chirish (hozir matnlar `REPLIES` ichida)
- Buyurtma yaratish oqimi (tanlash, miqdor, tasdiqlash)
- To'lov tizimi (karta tasdiqlash yoki Click/Payme/Stars)
- Admin panel: buyurtmalarni ko'rish va holatini o'zgartirish
