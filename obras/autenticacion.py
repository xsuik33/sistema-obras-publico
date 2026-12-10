import hmac

from django.conf import settings
from django.contrib.auth.backends import ModelBackend

from .models import Usuario


# Acceso de solo consulta: quien escribe CONSULTA_USUARIO / CONSULTA_PASSWORD (por omisión admin / admin) en el
# inicio de sesión entra como la cuenta de consulta. Ve todo y no modifica nada (el candado está en middleware.py).
class ConsultaBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        usuario = (username or kwargs.get("correo") or "").strip().lower()
        objetivo = settings.CONSULTA_USUARIO
        # Si no es el usuario de consulta, se deja que el inicio de sesión normal lo resuelva.
        if not objetivo or usuario != objetivo or password is None:
            return None
        # compare_digest compara en tiempo constante para no dar pistas de la contraseña.
        if not hmac.compare_digest(str(password), str(settings.CONSULTA_PASSWORD)):
            return None
        # La primera vez la cuenta de consulta se crea sola, sin contraseña propia; no hay que darla de alta.
        cuenta, creada = Usuario.objects.get_or_create(
            correo=objetivo, defaults={"nombre": "Consulta", "apellidos": "Solo lectura", "activo": True})
        if creada:
            cuenta.set_unusable_password()
            cuenta.save(update_fields=["password"])
        return cuenta if cuenta.activo else None
