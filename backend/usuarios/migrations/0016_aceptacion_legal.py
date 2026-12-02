from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("usuarios", "0015_dispositivo")]

    operations = [
        migrations.CreateModel(
            name="AceptacionLegal",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("version", models.CharField(max_length=80)),
                ("huella", models.CharField(max_length=64)),
                ("documento", models.JSONField()),
                ("acepta_terminos", models.BooleanField(default=False)),
                ("autoriza_datos", models.BooleanField(default=False)),
                ("aceptado_en", models.DateTimeField(auto_now_add=True)),
                ("usuario", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name="aceptaciones_legales", to="usuarios.usuario")),
            ],
            options={"db_table": "aceptaciones_legales",
                     "constraints": [models.UniqueConstraint(fields=("usuario", "version"),
                                                              name="legal_usuario_version_unica")]},
        ),
    ]
