"""One-shot script: write individual_sheet_id into staff_registry.json."""
from __future__ import annotations
import json
from pathlib import Path

SHEET_IDS = {
    "Rachel Heiden":          "1eupYxD6r5ZkBOf0Ryw17rI4QVYsa_u0vgfbu4pfGnKg",
    "Chanrou Carey Yath":     "1rc4p6fGdog2XmJBtSffSnc72rNqCU_npVYZrZPa-t9Q",
    "Abigail Lira":           "197PZubzFJUjIj3aJvE8YGgxQeK65gqiB_Yr-ibHMRzI",
    "Tiffany Stevens":        "1VjaCOMH1xd6_OC7rC3PTKGzk8jH6MggH-x0lnRdzWHk",
    "Jeffrey Robbins":        "1PXNaejx7O6AhoU_vjfs2ur4FkJv_sifRuA64w5DJ22E",
    "Cassie Hill":            "1ySI8sxvmTotpLaUUo4TfSFlN5aCCFihA5p3WPG77Le0",
    "Amber McGinley":         "14PjT8TXH6-mz2Xu1oTlRnwUf-VAwGySlCUogyG9DsZE",
    "Ricky Pascual Albillar": "1ixbRIVOiiH0YnMY_G-2AxoPdg8BFR28XkffAKdV290Y",
    "Marcus Harper":          "1rGSYQO6hUd8wt_1Qw_cChk6H2mejrvPEj10Vo5x83F0",
    "Tyler Jackson":          "1IgLvFPKsMZcUjt3U51bHJchfYEISHDA5zzzVlwKpK7E",
    "Jon Bueno":              "1NELyF1wmEZ4kWWO9uO826CyZkCo75PdLycDIat2ivKg",
    "Rebecca Bates":          "1zI49bhGPN1vErl9tnLuC6EYj_SjoF7bDjS65w8Q4-js",
    "Jonathan Bacak":         "1HqbRbX_2ta_SfTwSnP8ayIcBvLtB3lXRLIInZN1COjQ",
    "Ryan Nariman":           "13K5-g_VuV0qmuJUbt07YpniiMe_3F0ONtumV5auVEVA",
    "Devon Kimble":           "1_Owae4iDcFHvI-1b99piu1j57BEu1FOQkP_abEqEXEE",
    "Holly Bailey":           "1JKq1ckLITA-t5jSgY4P8FAQOLOQmTZ4hOO-3zeQ5Qkw",
    "Matthew Fleming":        "1weNBMbesGc9SYO3I69LsU1OYP07nZoSLjbhnDQTLJnA",
    "Alec Freeman":           "1dmvZhYCmf0i7BePotzBn3BKPA2KEFz3nPHDo5yzR8fA",
    "Allie Duprel":           "1Efa2X1r-A8Q3W_HpvdOJv191vU_4jhtcRdbXGr2melA",
    "Anthony Defrancisci":    "1g5puqabeZrQJFtRhsAIIEaiOjB-jM-7pxlH-z-TbmQ0",
    "Ashley Benoit":          "12kghiK73x_JhAg_YubkzRqdpVESrtlaSPoMkGvyjEwk",
    "Casey Coats":            "1WagYUXodCFGL31LTN1RxfT2DT70oCMV2TVVX_LY6AvI",
    "Cherokee Marsh":         "1TZgaCm1xXI1nWpsyVaOuYeURONfrESm83L-IBLyNbO8",
    "Christian Bruttell":     "13imIMD2vAEq501n0L4s9sUuBNszDqFuKMoVanfEJLAU",
    "Danielle Switch":        "1dAp1Vrs989Rshpg8cjUj5elfYfJ2LkXqsNvuWIPYxoI",
    "Darren Williams":        "1S1xAD5AgeyaWu88VLxdbIsfSqAKBObSzNQFr2NbO7Wo",
    "David Chaparro":         "1jgQ7cltyfdMRycmsKEytHNWOldPVO5_Fa22zCC0zyfY",
    "Dennis Burke":           "1TL1oDbRHcSu5lQ-8XQRt1iwBed42KdyWzuY6TpRNDqo",
    "Dylan Ingram":           "107tRiYneaaPTlpHiOvz3uU_N0WITkT-d2TvA32oyZso",
    "Elise Main":             "1IyOtvz8ngc-8jUpXWZYB8OZmIwR5CHGQx3-h3x6T_lM",
    "Heather Bailey":         "13nZtY85rntc5OWz0Cwoosx3T-Meiq0BThreos9eK1kg",
    "James Krier":            "15c75sqBVzj7xI4Fkq9jTxKChQMt_h1ZZYsSMITwOrGQ",
    "Jared Swartz":           "1UUkVhXpV1Rfgt41zZX-_2SxOzQBurvjmD3ryVOHrVXE",
    "Jayla Pierce":           "1JhEnIHj60HJgMwVFWFYhjYGDJCiCCBmZmxmL7KHsTwg",
    "Jenny Barry":            "13I8szv9aPMgPyvUCRr2oF3dqWrz9HkFQUmXGjC4t2ag",
    "Joey Alberici":          "17c1uqIiZ8264dMRpLaBYQLAmxTSU5aGYQj1Yrh0D0Yk",
    "Justin Ewing":           "1Jhr8Siw8_WL-onfH0c_j3qejD2h55PzyMj5sc-e527Y",
    "Kayla Ferrigno":         "1sblftgOuvjqhmmYGXzEM3gYtsvPp6_WB3WJSbvBCBxs",
    "Kellianne Walker":       "1EZug8F6b786xyauYiiBawfQIQsYEE0FNB4rHZzdrk84",
    "Manny Espinoza":         "1bF28LHJnphUQpXEAVnmvi8rCwJ4yvOsWTEADcsF93RY",
    "Mario Navarro":          "1ED0J2O5cFfQCQb2399jFx63AfkEWI-L7La4C1r2aaAA",
    "Nathan Magana":          "1qmyxsov2hmMYyXCNBBN6ODEh2PZ2eIW0iPwHU826vTc",
    "Nick Trolley":           "1gmeohIC18A4M6_pU9cpMuMbxuErZ4gAWpjNPMPXRh1Q",
    "Peter Lieu":             "1w_9ul-Xqic_w_-Idr5nZPOTieagaC4XFADAV894tumU",
    "Rachel":                 "1TkNUwUHngtUHfhoIlA8URj_sikGQ7_OBwZUHOgubXbw",
    "Rami Rodriguez":         "1TKmedNwD4zBZx4cryN_jWoRWAMhxjRGpwmWH8YMUTjY",
    "Reese Morgan":           "1tDe6VHPOhcHigsnIkjyvSnRx3LwyrYL6Z4r5_N-Hzf4",
    "Richie Mintz":           "1AqRxsioODGa5X3dG16I3QVS-tqs7xFi7yiTB8mkeidg",
    "Samantha Quirke":        "1v4vSs0pGeElszZlwEC7lYQSwNksiVpbjMAGpgO_pQc4",
    "Siobhan Evans":          "1l8Dpq2p13nYbShk8YUs_q9BAjCawxGFUakT3tg_rNvU",
    "Taylor Berry":           "1i6X4Q6TjDbx8rmEKxxFFhpa2HyEk1PIP8Z23AmhG2zA",
    "TJ Harrison":            "1UmYiGrilL4iudXLeBEqF7EFnqIjp6mXNuorh4YYJGyA",
    "Trinity Harry":          "1DhGXT7oDng8er9rCd5fxI8n09UdqO-BNdvhBPXDHL9s",
    "Tyler Newberg":          "1IQOpK7CEgC_mzv-a6qmlaugRQiGhr1dHSUsaTTRq-nU",
    "William Dunbar":         "1uv9N5xq0AeB4tbCq4gc6Cjt_MNitjA1yJKiWojHoZMI",
}

REGISTRY_PATH = Path(__file__).parent.parent / "config" / "staff_registry.json"
BASE_URL = "https://docs.google.com/spreadsheets/d/"

raw = json.loads(REGISTRY_PATH.read_text())
updated = 0
skipped_no_match = []

for key, sheet_id in SHEET_IDS.items():
    words = key.lower().split()
    matched = None
    for entry in raw:
        name_lower = entry["name"].lower()
        if all(w in name_lower for w in words):
            if matched is not None:
                print(f"  WARNING: '{key}' matched multiple entries — skipping")
                matched = None
                break
            matched = entry
    if matched is None:
        skipped_no_match.append(key)
        continue
    matched["individual_sheet_id"] = sheet_id
    matched["individual_sheet_url"] = f"{BASE_URL}{sheet_id}/edit"
    updated += 1

REGISTRY_PATH.write_text(json.dumps(raw, indent=2))

total_with_sheet = sum(1 for e in raw if e.get("individual_sheet_id"))
total_with_phone = sum(1 for e in raw if e.get("phone_numbers"))
total_both = sum(1 for e in raw if e.get("individual_sheet_id") and e.get("phone_numbers"))

print(f"Updated:          {updated} entries")
print(f"Total entries:    {len(raw)}")
print(f"With sheet_id:    {total_with_sheet}")
print(f"With phone:       {total_with_phone}")
print(f"With BOTH:        {total_both}")
if skipped_no_match:
    print(f"\nNo registry match for: {skipped_no_match}")
