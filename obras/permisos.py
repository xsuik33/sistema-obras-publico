from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from .models import Obra, UsuarioProyectoRol

# Permisos que se revisan en las vistas. Para cambiar lo que puede hacer cada rol, edita PERMISOS_POR_ROL.
VER = "ver"
GESTIONAR_USUARIOS = "gestionar_usuarios"
GESTIONAR_CONTRATO = "gestionar_contrato"
GESTIONAR_CATALOGO = "gestionar_catalogo"
CREAR_ESTIMACION = "crear_estimacion"
VALIDAR_ESTIMACION = "validar_estimacion"
CREAR_REPORTE = "crear_reporte"
VALIDAR_REPORTE = "validar_reporte"
GESTIONAR_PROGRAMA = "gestionar_programa"
CREAR_NOTA = "crear_nota"
FIRMAR_NOTA = "firmar_nota"
SUBIR_DOCUMENTO = "subir_documento"

TODOS = {VER, GESTIONAR_USUARIOS, GESTIONAR_CONTRATO, GESTIONAR_CATALOGO, CREAR_ESTIMACION, VALIDAR_ESTIMACION,
         CREAR_REPORTE, VALIDAR_REPORTE, GESTIONAR_PROGRAMA, CREAR_NOTA, FIRMAR_NOTA, SUBIR_DOCUMENTO}

# Permisos que da solo el rol, nunca la administración: los reportes los elabora el Supervisor
# y las notas de bitácora las redactan y firman solo los roles de campo (CU-09 y CU-10): la firma es personal.
SOLO_POR_ROL = {CREAR_REPORTE, CREAR_NOTA, FIRMAR_NOTA, CREAR_ESTIMACION}

# Lo que puede hacer cada rol dentro de una obra. Un usuario tiene a lo más un rol en cada obra (índice único
# usuario+obra en usuarios_proyectos_roles). No hay rol «Administrador» por obra: los correos de ADMIN_EMAILS son
# administradores de todas las obras y del panel /admin/.
PERMISOS_POR_ROL = {
    "Residente": {VER, VALIDAR_ESTIMACION, VALIDAR_REPORTE, CREAR_NOTA, FIRMAR_NOTA, SUBIR_DOCUMENTO},
    "Supervisor": {VER, CREAR_REPORTE, GESTIONAR_PROGRAMA, VALIDAR_ESTIMACION, CREAR_NOTA, FIRMAR_NOTA, SUBIR_DOCUMENTO},
    "Superintendente Contratista": {VER, GESTIONAR_CATALOGO, CREAR_ESTIMACION, CREAR_NOTA, FIRMAR_NOTA,
                                    SUBIR_DOCUMENTO},
    "Directivo": {VER},
}


def roles_en(usuario, obra):
    """Nombres de los roles que tiene el usuario en la obra."""
    return set(
        UsuarioProyectoRol.objects.filter(usuario=usuario, obra=obra).values_list("rol__nombre", flat=True)
    )


# ¿Puede el usuario hacer esta acción en esta obra? Revisa cuenta activa, cuenta de consulta, administrador y rol.
def puede(usuario, obra, permiso):
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if usuario.es_consulta:
        return permiso == VER  # solo consulta: ve todas las obras, no hace nada más
    # El administrador puede todo, menos lo que es personal del rol (SOLO_POR_ROL).
    if usuario.es_admin_panel and permiso not in SOLO_POR_ROL:
        return True
    return any(permiso in PERMISOS_POR_ROL.get(rol, ()) for rol in roles_en(usuario, obra))


def es_administrador(usuario, obra):
    """Administrador del sistema (ADMIN_EMAILS). Ya no hay rol Administrador dentro de cada obra."""
    return bool(usuario.is_authenticated and usuario.is_active and usuario.es_admin_panel)


def obras_de(usuario):
    """Obras a las que el usuario tiene acceso."""
    if usuario.es_admin_panel or usuario.es_consulta:
        return Obra.objects.all()
    return Obra.objects.filter(usuarioproyectorol__usuario=usuario).distinct()


def requiere_permiso(permiso):
    """Decorador: la vista recibe (request, obra) y exige sesión y el permiso en esa obra."""
    def decorador(vista):
        @wraps(vista)
        def envoltura(request, obra_id, *args, **kwargs):
            obra = get_object_or_404(Obra, pk=obra_id)
            if not puede(request.user, obra, permiso):
                raise PermissionDenied
            return vista(request, obra, *args, **kwargs)
        return login_required(envoltura)
    return decorador
