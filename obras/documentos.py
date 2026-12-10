import logging
import uuid
from pathlib import PurePath

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import transaction

from .models import Documento
from .permisos import es_administrador

logger = logging.getLogger(__name__)

# Documentos de la obra (CU-11) y documentos de soporte de una estimación (Reglamento LOPSRM art. 132).
# Formatos permitidos y el tipo MIME con que se sirven al descargarlos.
TIPOS = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "jpg": "image/jpeg", "png": "image/png", "webp": "image/webp",
    "dwg": "image/vnd.dwg",
}
# Lo que el selector de archivos del navegador ofrece y cómo se nombran los formatos en los mensajes de error.
ACEPTA = ".pdf,.docx,.xlsx,.jpg,.jpeg,.png,.webp,.dwg"
FORMATOS_LEGIBLES = "PDF, Word (.docx), Excel (.xlsx), JPG, PNG, WEBP o DWG"


# Tamaño máximo por documento (settings.DOCUMENTO_MAX_MB).
def max_mb():
    return getattr(settings, "DOCUMENTO_MAX_MB", 20)


# Reconoce el formato por los primeros bytes del archivo (su firma), no por la extensión; la extensión solo
# distingue entre formatos que comparten firma (docx y xlsx son ambos zip). Devuelve None si no es permitido.
def _formato(cabecera, nombre):
    extension = PurePath(nombre).suffix.lower().lstrip(".")
    if cabecera.startswith(b"%PDF-"):
        return "pdf"
    if cabecera.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if cabecera.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if cabecera[:4] == b"RIFF" and cabecera[8:12] == b"WEBP":
        return "webp"
    if cabecera.startswith(b"AC10"):
        return "dwg"
    if cabecera.startswith(b"PK\x03\x04") and extension in ("docx", "xlsx"):  # documentos de Office (zip)
        return extension
    return None


def validar(archivo):
    """Devuelve la extensión real del archivo o lanza ValidationError con un motivo claro (flujo 3a de CU-11)."""
    if archivo.size == 0:
        raise ValidationError(f"«{archivo.name}» está vacío.")
    if archivo.size > max_mb() * 1024 * 1024:
        raise ValidationError(f"«{archivo.name}» pesa más de {max_mb()} MB.")
    archivo.seek(0)
    formato = _formato(archivo.read(16), archivo.name)
    archivo.seek(0)
    if not formato:
        raise ValidationError(f"«{archivo.name}» no es un formato permitido ({FORMATOS_LEGIBLES}).")
    return formato


def guardar(obra, archivo, usuario, categoria, descripcion="", estimacion=None, nombre=None):
    """
    Valida, sube el archivo y registra el documento. Llamar dentro de transaction.atomic.
    Cada documento tiene una categoría (Documento.CATEGORIAS) y queda asociado a la obra; si es soporte de una
    estimación, también a ella. Se guarda en obras/<obra>/documentos/<uuid>.<ext>.
    """
    formato = validar(archivo)
    if categoria not in dict(Documento.CATEGORIAS):
        raise ValidationError("Elige una categoría válida.")
    archivo.content_type = TIPOS[formato]
    ruta = default_storage.save(f"obras/{obra.pk}/documentos/{uuid.uuid4().hex}.{formato}", archivo)
    try:
        return Documento.objects.create(
            obra=obra, usuario_subida=usuario, ruta_almacenamiento=ruta, tipo_archivo=formato.upper(),
            nombre_archivo=((nombre or "").strip() or PurePath(archivo.name).name)[:255],
            descripcion=(descripcion or "").strip() or None, categoria=categoria, estimacion=estimacion,
        )
    except Exception:
        _borrar_archivo(ruta)  # la transacción se revierte: no dejar el archivo sin registro
        raise


# Lo puede borrar quien lo subió o un administrador (si es de una estimación, la vista exige además que esta
# todavía se pueda editar).
def puede_borrar(usuario, documento):
    return documento.usuario_subida_id == usuario.pk or es_administrador(usuario, documento.obra)


# Borra el archivo del almacenamiento; si falla solo se registra, para no romper la acción del usuario.
def _borrar_archivo(ruta):
    try:
        default_storage.delete(ruta)
    except Exception:
        logger.exception("No se pudo borrar el archivo %s", ruta)


# Borra el registro y, solo cuando la transacción se confirma, el archivo (si se revierte, el archivo se queda).
def borrar(documento):
    ruta = documento.ruta_almacenamiento
    documento.delete()
    transaction.on_commit(lambda: _borrar_archivo(ruta))


# Nombre con que se descarga el archivo: el nombre capturado más la extensión real.
def nombre_descarga(documento):
    nombre = PurePath(documento.nombre_archivo).stem or "documento"
    return f"{nombre}.{(documento.tipo_archivo or 'bin').lower()}"


# Tipo MIME con que se sirve el documento.
def tipo_contenido(documento):
    return TIPOS.get((documento.tipo_archivo or "").lower(), "application/octet-stream")
