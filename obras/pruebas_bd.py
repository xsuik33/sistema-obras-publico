from pathlib import Path

from django.conf import settings
from django.db import connections
from django.db.models.signals import pre_migrate
from django.test.runner import DiscoverRunner

# Carpeta con el esquema y los scripts incrementales de la base de datos.
DIR_SQL = Path(settings.BASE_DIR) / "db"


# Los modelos son `managed = False`, así que Django no crea las tablas en la base de prueba: antes de sus
# migraciones se carga db/esquema_obras.sql y después los scripts db/cu*.sql en orden (con eso también se
# comprueba que se puedan correr varias veces).
def _cargar_esquema(sender, using="default", **kwargs):
    conexion = connections[using]
    with conexion.cursor() as cursor:
        cursor.execute("SELECT to_regclass('public.usuarios') IS NOT NULL")
        # Si la tabla usuarios ya existe, el esquema ya se cargó (por ejemplo, al reutilizar la base de prueba).
        if cursor.fetchone()[0]:
            return
        for archivo in [DIR_SQL / "esquema_obras.sql", *sorted(DIR_SQL.glob("cu*.sql"))]:
            cursor.execute(archivo.read_text(encoding="utf-8"))


# Runner de pruebas para PostgreSQL (necesita un usuario con permiso CREATEDB):
#     DB_NAME=obra_db DB_USER=... DB_HOST=... python manage.py test obras
class RunnerPostgres(DiscoverRunner):
    def setup_databases(self, **kwargs):
        pre_migrate.connect(_cargar_esquema, dispatch_uid="obras_cargar_esquema")
        try:
            return super().setup_databases(**kwargs)
        finally:
            pre_migrate.disconnect(dispatch_uid="obras_cargar_esquema")
