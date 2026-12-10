from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.contenttypes.models import ContentType

from .models import Obra

# Tipos de movimiento del historial de la obra (postcondición de CU-11 y RF-25).
ALTA, CAMBIO, BAJA = ADDITION, CHANGE, DELETION


# Guarda un movimiento en django_admin_log (también visible en /admin/), ligado a la obra y con un mensaje legible.
# Se usa para el alta y los cambios de la obra, del contrato y de los anticipos, y para la carga o el borrado de
# documentos.
def registrar(actor, obra, bandera, mensaje):
    LogEntry.objects.log_actions(actor.pk, Obra.objects.filter(pk=obra.pk), bandera, change_message=mensaje,
                                 single_object=True)


# Historial de una obra, del más reciente al más antiguo; con límite, solo los últimos movimientos.
def de_obra(obra, limite=None):
    consulta = LogEntry.objects.filter(content_type=ContentType.objects.get_for_model(Obra), object_id=str(obra.pk)) \
        .select_related("user").order_by("-action_time")
    return consulta[:limite] if limite else consulta


def cambios(form):
    """Lista legible de los campos que cambió un ModelForm."""
    return ", ".join(str(form.fields[c].label).lower() for c in form.changed_data if c in form.fields)
