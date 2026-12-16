LARGE = {
    1: "Rathian", 2: "Fatalis", 6: "Yian Kut-Ku", 7: "Lao-Shan Lung", 8: "Cephadrome",
    11: "Rathalos", 14: "Diablos", 15: "Khezu", 17: "Gravios", 20: "Gypceros",
    21: "Plesioth", 22: "Basarios", 26: "Monoblos", 27: "Velocidrome", 28: "Gendrome",
    31: "Iodrome", 33: "Kirin", 36: "Crimson Fatalis", 37: "Pink Rathian",
    38: "Blue Yian Kut-Ku", 39: "Purple Gypceros", 40: "Yian Garuga", 41: "Silver Rathalos",
    42: "Gold Rathian", 43: "Black Diablos", 44: "White Monoblos", 45: "Red Khezu",
    46: "Green Plesioth", 47: "Black Gravios", 48: "Daimyo Hermitaur", 49: "Azure Rathalos",
    50: "Ashen Lao-Shan Lung", 51: "Blangonga", 52: "Congalala", 53: "Rajang",
    54: "Kushala Daora", 55: "Shen Gaoren", 58: "Yama Tsukami", 59: "Chameleos",
    60: "Rusted Kushala Daora", 64: "Lunastra", 65: "Teostra", 67: "Shogun Ceanataur",
    68: "Bulldrome", 71: "White Fatalis", 72: "Yama Tsukami", 75: "Tigrex", 76: "Akantor",
    77: "Giadrome", 78: "Yian Garuga", 79: "King Shakalaka", 80: "Vespoid Queen",
    81: "Nargacuga", 82: "Hypnocatrice", 83: "Lavasioth", 84: "Copper Blangonga",
    85: "Emerald Congalala", 86: "Plum Daimyo Hermitaur", 87: "Terra Shogun Ceanataur",
    88: "Ukanlos", 89: "Furious Rajang",
}

SMALL = {
    3: "Kelbi", 4: "Mosswine", 5: "Bullfango", 9: "Felyne", 12: "Aptonoth", 13: "Genprey",
    16: "Velociprey", 19: "Vespoid", 23: "Melynx", 24: "Hornetaur", 25: "Apceros",
    30: "Ioprey", 34: "Cephalos", 35: "Giaprey", 56: "Great Thunderbug", 57: "Shakalaka",
    61: "Blango", 62: "Conga", 63: "Remobra", 66: "Hermitaur", 69: "Anteka", 70: "Popo",
    73: "Ceanataur",
}


def species_name(sid: int) -> str:
    return LARGE.get(sid) or SMALL.get(sid) or f"Monster #{sid}"


def is_large(sid: int) -> bool:
    return sid in LARGE
