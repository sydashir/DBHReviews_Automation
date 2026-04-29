import json, os

ALL_PHONE_UPDATES = {
    "Rachel Heiden":          "2067151527",
    "Chanrou Carey Yath":     "5622303879",
    "Abigail Lira":           "5593020601",
    "Tiffany Stevens":        "7605048303",
    "Jeffrey Robbins":        "4255917841",
    "Cassie Hill":            "7724861799",
    "Amber McGinley":         "9514980255",
    "Ricky Pascual Albillar": "7147352919",
    "Marcus Harper":          "5599084834",
    "Tyler Jackson":          "6572809227",
    "Jon Bueno":              "9519727711",
    "Rebecca Bates":          "7143907020",
    "Jonathan Bacak":         "5624195263",
    "Ryan Nariman":           "9492930143",
    "Devon Kimble":           "2138582156",
    "Holly Bailey":           "9496162153",  # DR HB
    "Matthew Fleming":        "9512052349",
    "Anthony Defrancisci":    "9544796045",
    "Ashley Benoit":          "2695695586",
    "Casey Coats":            "6576680771",
    "Cherokee Marsh":         "5627426206",
    "Christian Bruttell":     "5615171470",
    "Danielle Switch":        "3105696132",
    "Darren Williams":        "7148019338",
    "David Chaparro":         "6268208053",
    "Dylan Ingram":           "7079537103",
    "Heather Bailey":         "8156301831",  # RR FL
    "James Krier":            "5623130128",
    "Jared Swartz":           "7148443150",
    "Jayla Pierce":           "9492823388",
    "Joey Alberici":          "9496290429",
    "Kellianne Walker":       "5617014947",
    "Manny Espinoza":         "5622677032",
    "Mario Navarro":          "5625357375",
    "Nick Trolley":           "7146554881",
    "Rachel":                 "7148568701",  # RR FV — differentiated by number
    "Rami Rodriguez":         "7149053202",
    "Reese Morgan":           "9497420172",
    "Richie Mintz":           "9545628311",
    "Samantha Quirke":        "7815618242",
    "Siobhan Evans":          "6572667106",
    "Taylor Berry":           "9098096051",
    "TJ Harrison":            "6577244674",
    "Trinity Harry":          "5628507022",
    "Tyler Newberg":          "3032635590",
    "William Dunbar":         "7046548279",
    "Matt D'Urso":            "7748236144",
    "Alec Freeman":           "7702865600",
    "Allie Duprel":           "3342074549",
    "Elise Main":             "3103670584",
    "Jenny Barry":            "3109407057",
    "Justin Ewing":           "2092565004",
    "Kayla Ferrigno":         "3039185387",
    "Nathan Magana":          "9496379635",
    "Peter Lieu":             "9495290702",
    # Dennis Burke — no direct number, sends through Matt D'Urso
}

registry_path = "config/staff_registry.json"
with open(registry_path) as f:
    registry = json.load(f)

updated, added = [], []

for update_name, phone in ALL_PHONE_UPDATES.items():
    parts = update_name.lower().split()
    matched = False
    formatted_phone = f"+1{phone}" if not phone.startswith("+1") else phone
    for staff in registry:
        name = staff.get("name", "").lower()
        if all(p in name for p in parts):
            old = staff.get("phone_numbers", [])
            staff["phone_numbers"] = [formatted_phone]
            updated.append(f"  ✅ {staff['name']}: {old} → {[formatted_phone]}")
            matched = True
            break
    if not matched:
        registry.append({"name": update_name, "phone_numbers": [formatted_phone], "facility": "unknown", "status": "active"})
        added.append(f"  ➕ {update_name}: {[formatted_phone]}")

with open(registry_path, "w") as f:
    json.dump(registry, f, indent=2)

print(f"Updated {len(updated)} existing staff:")
for u in updated: print(u)
print(f"\nAdded {len(added)} new entries:")
for a in added: print(a)
print(f"\n⚠️  Dennis Burke has no direct number — sends through Matt D'Urso (774-823-6144). Add manually if needed.")