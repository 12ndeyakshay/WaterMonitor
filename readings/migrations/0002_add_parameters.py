from django.db import migrations

# (column in the Reading table, display name, unit)
PARAMETERS = [
    ("ph", "pH", "pH"),
    ("bod", "BOD", "mg/L"),
    ("cod", "COD", "mg/L"),
    ("tss", "TSS", "mg/L"),
    ("nh4n", "NH4-N", "mg/L"),
    ("no3n", "NO3-N", "mg/L"),
    ("temperature", "Temperature", "°C"),
    ("flow", "Flow", "MLD"),
    ("totalizer", "Totalizer", "m³"),  # Can be changed in /admin/
]


def add_parameters(apps, schema_editor):
    Parameter = apps.get_model("readings", "Parameter")
    for position, (code, name, unit) in enumerate(PARAMETERS, start=1):
        Parameter.objects.get_or_create(
            code=code, defaults={"name": name, "unit": unit, "sort_order": position}
        )


class Migration(migrations.Migration):
    dependencies = [("readings", "0001_initial")]

    operations = [migrations.RunPython(add_parameters, migrations.RunPython.noop)]
