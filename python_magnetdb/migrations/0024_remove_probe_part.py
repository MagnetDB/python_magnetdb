from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("python_magnetdb", "0023_part_modelaxi_attachment"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="probe",
            name="part",
        ),
    ]
