from django.db import migrations

# Starting values only: (parameter, same value for hours, zero may repeat, sudden
# change in %). They are not a standard. Change them on the website.
RULES = [
    ("ph", 7, False, 25),
    ("bod", 7, False, 80),
    ("cod", 7, False, 80),
    ("tss", 7, False, 80),
    ("nh4n", 7, False, 80),
    ("no3n", 7, False, 80),
    ("temperature", 7, False, 40),
    ("flow", 7, True, 150),
    # A running counter: it rightly stands still while no water flows.
    ("totalizer", None, True, None),
]


def add_rules(apps, schema_editor):
    Parameter = apps.get_model("readings", "Parameter")
    SensorRule = apps.get_model("trust", "SensorRule")
    for code, hours, zero_is_normal, percent in RULES:
        SensorRule.objects.get_or_create(
            parameter=Parameter.objects.get(code=code),
            defaults={
                "stuck_hours": hours,
                "zero_is_normal": zero_is_normal,
                "jump_percent": percent,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("trust", "0001_initial"),
        ("readings", "0002_add_parameters"),
    ]

    operations = [migrations.RunPython(add_rules, migrations.RunPython.noop)]
