"""
Made-up plants and values, shared by the two demo commands:

- load_demo_data:    fills an empty database with past readings
- simulate_readings: keeps adding new readings, like a live plant
"""

# Every demo plant's code starts with this, so commands can tell them from real ones.
CODE_PREFIX = "DEMO-"

# Name, city, state, capacity (MLD), category, status, and the share of
# pollution left in the outlet water. Above 1 means the water got worse.
PLANTS = [
    ("Riverside STP", "Lucknow", "Uttar Pradesh", 45, "ngp", "operational", 0.08),
    ("Lakeview STP", "Bhopal", "Madhya Pradesh", 30, "ngp", "operational", 0.12),
    ("Green Valley STP", "Pune", "Maharashtra", 60, "non_ngp", "operational", 0.10),
    ("Harbour STP", "Surat", "Gujarat", 80, "non_ngp", "operational", 0.17),
    ("Old Mill STP", "Patna", "Bihar", 25, "ngp", "maintenance", 1.05),
    ("Hillside STP", "Kanpur", "Uttar Pradesh", 15, "ngp", "operational", 0.14),
]

# This site has stopped sending data, to show what an offline site looks like.
SILENT_SITE_CODE = f"{CODE_PREFIX}04-OUT"

# Three faulty sensors for the Sensor health page: (site code, parameter).
# The stuck value is inside the example limits, so no alert ever notices it.
STUCK_SENSOR = (f"{CODE_PREFIX}02-OUT", "ph")
STUCK_VALUE = 7.2
DEAD_SENSOR = (f"{CODE_PREFIX}01-OUT", "temperature")
JUMPY_SENSOR = (f"{CODE_PREFIX}03-IN", "ph")

FIRST_TOTALIZER = 100_000


def plant_code(number):
    return f"{CODE_PREFIX}{number:02}"


# {"DEMO-01": 0.08, ...}
SHARE_LEFT = {
    plant_code(number): plant[-1] for number, plant in enumerate(PLANTS, start=1)
}


def vary(random, middle, spread):
    """A random number near "middle". Most are within "spread" of it."""
    number = random.gauss(middle, middle * spread)
    return max(number, middle * 0.3)  # Never negative


def make_values(random, site, minutes, last_totalizer):
    """
    Return made-up measurements for one reading of a demo site.

    "minutes" is the time since the previous reading. The totalizer, a running
    counter, grows by the water that flowed through in that time.
    """
    is_outlet = site.site_type == site.SiteType.OUTLET
    share = SHARE_LEFT[site.stp.code] if is_outlet else 1
    flow = vary(random, float(site.stp.capacity_mld) * 0.8, 0.1)
    return {
        "ph": round(vary(random, 7.4, 0.05), 2),
        "bod": round(vary(random, 190, 0.12) * share, 1),
        "cod": round(vary(random, 420, 0.12) * share, 1),
        "tss": round(vary(random, 240, 0.12) * share, 1),
        "nh4n": round(vary(random, 32, 0.1) * share, 1),
        "no3n": round(vary(random, 9 if is_outlet else 2, 0.2), 1),
        "temperature": round(vary(random, 25, 0.06), 1),
        "flow": round(flow, 3),
        # MLD is million litres per day, and one million litres is 1000 m³.
        "totalizer": round(float(last_totalizer) + flow * 1000 * minutes / (24 * 60)),
    }


def add_faults(random, site, values):
    """Change "values" the way the faulty sensors would."""
    for (site_code, parameter), fault in [
        (STUCK_SENSOR, lambda value: STUCK_VALUE),
        (DEAD_SENSOR, lambda value: None),
        # Now and then a value far too high, but still possible (pH ends at 14).
        (JUMPY_SENSOR, lambda value: 12.5 if random.random() < 0.05 else value),
    ]:
        if site.code == site_code:
            values[parameter] = fault(values[parameter])
