import json
import logging
from datetime import datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from django.conf import settings

from servicio_efirma import efirma as nucleo
from servicio_efirma.efirma import PIN_MINIMO, ErrorEfirma  # noqa: F401 (se reexportan)

from .models import EfirmaUsuario

logger = logging.getLogger(__name__)


# Cliente de la e.firma del sistema (mini proyecto servicio_efirma/; no es la del SAT ni usa datos fiscales).
# Si EFIRMA_URL está configurada, emitir y firmar se hacen en el servicio aparte (por HTTPS, con EFIRMA_TOKEN);
# si no, se usa el mismo núcleo en este proceso («modo local»).

# Llama al servicio de e.firma. Un 422 trae un mensaje para el usuario (por ejemplo, PIN incorrecto); cualquier
# otro error se convierte en un aviso genérico de que el servicio no respondió.
def _servicio(ruta, datos):
    peticion = Request(settings.EFIRMA_URL.rstrip("/") + ruta, data=json.dumps(datos).encode(), method="POST",
                       headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.EFIRMA_TOKEN}"})
    try:
        with urlopen(peticion, timeout=30) as r:
            return json.load(r)
    except HTTPError as e:
        try:
            mensaje = json.load(e).get("error")
        except ValueError:
            mensaje = None
        if e.code == 422 and mensaje:
            raise ErrorEfirma(mensaje) from None
        logger.error("El servicio de e.firma respondió %s", e.code)
        raise ErrorEfirma("El servicio de e.firma no respondió bien. Intenta de nuevo en un momento.") from None
    except (OSError, ValueError):  # URLError, TimeoutError y errores de red son OSError
        logger.exception("No se pudo contactar al servicio de e.firma")
        raise ErrorEfirma("No se pudo contactar al servicio de e.firma. Intenta de nuevo en un momento.") from None


def emitir(usuario, pin):
    """
    Crea (o renueva) la e.firma del usuario con el PIN que eligió. Devuelve el EfirmaUsuario guardado.
    La autoridad certificadora del sistema emite un certificado (solo nombre y correo) y una llave privada cifrada
    con el PIN; los dos se guardan en efirmas_usuarios. El PIN no se guarda.
    """
    nombre = f"{usuario.nombre} {usuario.apellidos}".strip()
    if settings.EFIRMA_URL:
        r = _servicio("/emitir", {"nombre": nombre, "correo": usuario.correo, "pin": pin})
    else:
        r = nucleo.emitir(nombre, usuario.correo, pin, semilla=settings.EFIRMA_SEMILLA)
    efirma, _ = EfirmaUsuario.objects.update_or_create(usuario=usuario, defaults={
        "certificado": r["certificado"], "llave_cifrada": r["llave_cifrada"], "numero": r["numero"],
        "valido_hasta": datetime.fromisoformat(r["valido_hasta"]),
    })
    return efirma


# e.firma del usuario, o None si todavía no la crea.
def de(usuario):
    return EfirmaUsuario.objects.filter(usuario=usuario).first()


def firmar(cadena, efirma, pin):
    """Sella la cadena con la e.firma del usuario. Lanza ErrorEfirma con un mensaje para el usuario si falla."""
    if settings.EFIRMA_URL:
        r = _servicio("/firmar", {"cadena": cadena, "certificado": efirma.certificado,
                                  "llave_cifrada": efirma.llave_cifrada, "pin": pin})
        modo = "servicio"
    else:
        r = nucleo.firmar(cadena, efirma.certificado, efirma.llave_cifrada, pin, semilla=settings.EFIRMA_SEMILLA)
        modo = "local"
    return {**r, "cadena": cadena, "modo": modo}


def verificar(firma):
    """
    True si el sello guardado corresponde a su cadena original y a un certificado de la AC del sistema.
    Siempre es local: solo necesita el certificado guardado y la semilla de la AC (EFIRMA_SEMILLA).
    """
    return bool(firma.sello) and nucleo.verificar(firma.cadena_original or "", firma.sello, firma.certificado or "",
                                                  semilla=settings.EFIRMA_SEMILLA)


# Datos legibles del certificado (nombre, correo, número y vigencia) para mostrarlos en pantalla.
def datos(efirma):
    return nucleo.datos_certificado(nucleo.cargar_certificado(efirma.certificado))
