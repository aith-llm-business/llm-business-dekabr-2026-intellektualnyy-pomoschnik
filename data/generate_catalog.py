import json
import random
from pathlib import Path

random.seed(42)

CATEGORIES = {
    "ноутбук": {
        "names": ["Lenovo IdeaPad 3", "ASUS Vivobook 15", "HP Pavilion 14", "Acer Aspire 5", "MSI Modern 15"],
        "price_range": (32000, 95000),
        "descriptions": [
            "15.6 дюйма, 8 ГБ RAM, 512 ГБ SSD, для учёбы и офиса",
            "14 дюймов, 16 ГБ RAM, 512 ГБ SSD, лёгкий корпус",
            "15.6 дюйма, 16 ГБ RAM, 1 ТБ SSD, для работы и игр",
        ],
        "features": [["ssd", "8gb"], ["ssd", "16gb"], ["ips", "backlit"]],
    },
    "смартфон": {
        "names": ["Samsung Galaxy A54", "Xiaomi Redmi Note 13", "Realme 11 Pro", "Honor X9b", "Poco X6"],
        "price_range": (15000, 60000),
        "descriptions": [
            "Камера 50 МП, 6.4 дюйма, 128 ГБ",
            "Камера 108 МП, 6.7 дюйма, 256 ГБ, 5G",
            "Камера 64 МП, 6.5 дюйма, 128 ГБ, быстрая зарядка",
        ],
        "features": [["camera", "5g"], ["camera", "128gb"], ["amoled", "fastcharge"]],
    },
    "наушники": {
        "names": ["TWS Xiaomi", "Sony WH-CH520", "JBL Tune 510BT", "Apple AirPods 2", "Huawei FreeBuds"],
        "price_range": (1500, 25000),
        "descriptions": [
            "Беспроводные наушники, Bluetooth 5.3, до 20 часов",
            "Накладные наушники, Bluetooth 5.0, до 40 часов",
            "TWS наушники, шумоподавление, до 30 часов",
        ],
        "features": [["bluetooth", "tws"], ["wireless", "20h"], ["anc", "30h"]],
    },
    "монитор": {
        "names": ["Dell 27", "LG 24MP", "Samsung Odyssey G5", "AOC 27G2", "Philips 24E"],
        "price_range": (12000, 45000),
        "descriptions": [
            "27 дюймов, IPS, 75 Гц",
            "24 дюйма, IPS, 100 Гц, тонкие рамки",
            "27 дюймов, VA, 144 Гц, для игр",
        ],
        "features": [["27", "ips"], ["24", "ips"], ["27", "144hz"]],
    },
    "клавиатура": {
        "names": ["Redragon K552", "Logitech K380", "Keychron K2", "Dark Project KD87A", "A4Tech KV-300H"],
        "price_range": (1500, 15000),
        "descriptions": [
            "Механические переключатели, подсветка",
            "Компактная беспроводная клавиатура, Bluetooth",
            "Механическая клавиатура, RGB-подсветка, hot-swap",
        ],
        "features": [["mechanical", "rgb"], ["wireless", "bluetooth"], ["mechanical", "hotswap"]],
    },
    "мышь": {
        "names": ["Logitech M185", "Razer DeathAdder", "Xiaomi Mi Mouse", "Bloody A70", "A4Tech OP-330"],
        "price_range": (800, 8000),
        "descriptions": [
            "Беспроводная мышь, 1000 DPI",
            "Игровая мышь, 6400 DPI, подсветка",
            "Беспроводная мышь, 1600 DPI, тихие клики",
        ],
        "features": [["wireless"], ["gaming", "rgb"], ["wireless", "silent"]],
    },
}

items = []
counter = 1000
for category, cfg in CATEGORIES.items():
    for i in range(25):  # 25 позиций на категорию → 150 всего
        name = f"{cfg['names'][i % len(cfg['names'])]} #{i+1}"
        price = random.randint(*cfg["price_range"])
        desc = random.choice(cfg["descriptions"])
        feats = random.choice(cfg["features"])
        in_stock = random.random() > 0.15  # ~85% в наличии
        items.append({
            "id": f"SKU-{category[:1].upper()}{counter}",
            "name": name,
            "category": category,
            "price": price,
            "in_stock": in_stock,
            "description": desc,
            "features": feats,
        })
        counter += 1

Path("data/catalog.json").write_text(
    json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(f"Сгенерировано {len(items)} товаров → data/catalog.json")