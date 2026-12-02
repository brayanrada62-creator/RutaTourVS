"""Conserva el registro más reciente de cada token en el almacén usado por Android y chat."""
from django.db import migrations


def unificar(apps, schema_editor):
    antiguo = apps.get_model("notificaciones", "DispositivoFCM")
    comun = apps.get_model("usuarios", "Dispositivo")
    alias = schema_editor.connection.alias
    for origen in antiguo.objects.using(alias).all().iterator():
        actual = comun.objects.using(alias).filter(token=origen.token).first()
        # Si dos cuentas usaron el mismo teléfono, prevalece el último registro.
        if actual is not None and actual.actualizado >= origen.fecha_actualizacion:
            continue
        destino, _ = comun.objects.using(alias).update_or_create(
            token=origen.token,
            defaults={"usuario_id": origen.usuario_id, "plataforma": origen.plataforma},
        )
        comun.objects.using(alias).filter(pk=destino.pk).update(actualizado=origen.fecha_actualizacion)


def restaurar(apps, schema_editor):
    antiguo = apps.get_model("notificaciones", "DispositivoFCM")
    comun = apps.get_model("usuarios", "Dispositivo")
    alias = schema_editor.connection.alias
    for origen in comun.objects.using(alias).all().iterator():
        destino, _ = antiguo.objects.using(alias).update_or_create(
            token=origen.token,
            defaults={"usuario_id": origen.usuario_id, "plataforma": origen.plataforma},
        )
        antiguo.objects.using(alias).filter(pk=destino.pk).update(fecha_actualizacion=origen.actualizado)


class Migration(migrations.Migration):
    dependencies = [
        ("notificaciones", "0003_comprobante_plan"),
        ("usuarios", "0015_dispositivo"),
    ]
    operations = [
        migrations.RunPython(unificar, restaurar),
        # Se conserva la tabla anterior durante el despliegue para las instancias aún activas.
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[migrations.DeleteModel(name="DispositivoFCM")],
        ),
    ]
