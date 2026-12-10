import calendar
import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db.models import Max, Sum
from django.urls import reverse
from django.utils import timezone

from . import bitacora, reportes
from .correo import notificar
from .models import Contrato, Estimacion, EstimacionDetalle, ReporteDiario, UsuarioProyectoRol, ValidacionEstimacion
from .permisos import CREAR_ESTIMACION, VALIDAR_ESTIMACION, es_administrador, obras_de, puede, roles_en

logger = logging.getLogger(__name__)

# Estimaciones (CU-02, CU-05, CU-08, CU-16, CU-17), con base en la LOPSRM y su Reglamento.
# Flujo: Borrador → (enviar) → Pendiente → [Supervisor] → En revisión → [Residente] → Aprobado.
BORRADOR, PENDIENTE, EN_REVISION, APROBADO, RECHAZADO = (
    reportes.BORRADOR, reportes.PENDIENTE, reportes.EN_REVISION, reportes.APROBADO, reportes.RECHAZADO)
OBSERVACIONES = "Con observaciones"
ROL_SUPERVISOR, ROL_RESIDENTE, ROL_SUPERINTENDENTE = "Supervisor", reportes.ROL_RESIDENTE, reportes.ROL_SUPERINTENDENTE
ROLES = (ROL_SUPERVISOR, ROL_RESIDENTE)
# Rechazada o con observaciones, el Superintendente la corrige y la reenvía.
EDITABLES = (BORRADOR, RECHAZADO, OBSERVACIONES)
# Mientras está en validación sus volúmenes no se pueden modificar.
EN_VALIDACION = (PENDIENTE, EN_REVISION)
DECISIONES = (APROBADO, RECHAZADO, OBSERVACIONES)
OPCIONES = {ROL_SUPERVISOR: (APROBADO, RECHAZADO), ROL_RESIDENTE: (APROBADO, RECHAZADO)}  # «Con observaciones» ya no se ofrece
# Ley art. 54: se presenta dentro de los 6 días naturales siguientes al corte y la residencia tiene 15 días para
# revisarla. El sistema avisa, pero no la aprueba sola al vencer.
DIAS_PRESENTACION, DIAS_REVISION = 6, 15
CENTAVOS = Decimal("0.01")


# Redondea a centavos.
def _q(valor):
    return Decimal(valor).quantize(CENTAVOS, ROUND_HALF_UP)


# «EST-001».
def folio(numero):
    return f"EST-{numero:03d}"


# Contrato de la obra, o None si todavía no tiene.
def contrato_de(obra):
    return Contrato.objects.filter(obra=obra).first()


def abierta(contrato, excepto=None):
    """
    La estimación no aprobada del contrato, si existe. Solo puede haber una abierta por contrato; así los acumulados
    y las retenciones cuadran.
    """
    consulta = Estimacion.objects.filter(contrato=contrato).exclude(estatus__nombre=APROBADO)
    if excepto is not None:
        consulta = consulta.exclude(pk=excepto.pk)
    return consulta.order_by("numero_estimacion").first()


# Número consecutivo de la siguiente estimación del contrato.
def siguiente_numero(contrato):
    return (Estimacion.objects.filter(contrato=contrato).aggregate(m=Max("numero_estimacion"))["m"] or 0) + 1


TIPOS_SIN_TRASLAPE = ("Normal",)  # las Extraordinarias y Adicionales pueden traslaparse


def periodo_valido(inicio, corte):
    """Ley art. 54: periodicidad no mayor de un mes."""
    if not inicio or not corte:
        return True
    dias_mes = calendar.monthrange(inicio.year, inicio.month)[1]
    return inicio <= corte < inicio + timedelta(days=dias_mes)


# ---------------------------------------------------------------------------
# Decisiones y estatus
# ---------------------------------------------------------------------------

def decisiones(est):
    """{rol: 'Aprobado' | 'Rechazado' | 'Con observaciones' | None} con la última decisión vigente de cada rol."""
    resultado = {rol: None for rol in ROLES}
    filas = ValidacionEstimacion.objects.filter(estimacion=est, rol_validador__in=ROLES).select_related("estatus") \
        .order_by("fecha_validacion", "id")
    for v in filas:
        resultado[v.rol_validador] = v.estatus.nombre if v.estatus.nombre in DECISIONES else None
    return resultado


# Un rechazo de cualquiera la rechaza; las observaciones del Supervisor la regresan sin contar como rechazo; con la
# aprobación del Supervisor espera al Residente (En revisión) y con la de los dos queda Aprobada.
def estatus_calculado(decs):
    sup, res = decs[ROL_SUPERVISOR], decs[ROL_RESIDENTE]
    if RECHAZADO in (sup, res):
        return RECHAZADO
    if sup == OBSERVACIONES:
        return OBSERVACIONES
    if sup == APROBADO:
        return APROBADO if res == APROBADO else EN_REVISION
    return PENDIENTE


# Texto claro del estado: a quién le toca o cómo terminó.
def estado_legible(est, decs=None):
    nombre = est.estatus.nombre
    if nombre == BORRADOR:
        return "Borrador · todavía no se envía a revisión"
    decs = decs if decs is not None else decisiones(est)
    if nombre == PENDIENTE:
        return "Pendiente · espera la revisión del Supervisor"
    if nombre == EN_REVISION:
        return "Aprobada por el Supervisor · espera la validación final del Residente"
    if nombre == APROBADO:
        return "Aprobada por el Supervisor y el Residente"
    if nombre == OBSERVACIONES:
        return "Con observaciones del Supervisor · el Superintendente debe corregirla y reenviarla"
    quien = " y el ".join(r for r in ROLES if decs[r] == RECHAZADO) or "un validador"
    return f"Rechazada por el {quien} · el Superintendente debe corregirla y reenviarla"


def roles_que_decide(usuario, obra, est, es_admin=False):
    """Roles en nombre de los cuales el usuario puede decidir ahora."""
    if est.estatus.nombre == BORRADOR:
        return []
    if es_admin:
        return list(ROLES)
    propios = roles_en(usuario, obra)
    if est.estatus.nombre == PENDIENTE and ROL_SUPERVISOR in propios:
        return [ROL_SUPERVISOR]
    if est.estatus.nombre == EN_REVISION and ROL_RESIDENTE in propios:
        return [ROL_RESIDENTE]
    return []


# Un borrador solo lo ven su autor y los administradores; lo demás lo ve cualquiera con acceso a la obra.
def puede_ver(usuario, obra, est):
    if est.estatus.nombre != BORRADOR:
        return True
    return est.superintendente_id == usuario.pk or es_administrador(usuario, obra)


def puede_editar(usuario, obra, est):
    """La edita su autor (o un administrador de la obra) cuando es borrador, fue rechazada o tiene observaciones."""
    if est.estatus.nombre not in EDITABLES or not puede(usuario, obra, CREAR_ESTIMACION):
        return False
    return est.superintendente_id == usuario.pk or es_administrador(usuario, obra)


# ---------------------------------------------------------------------------
# Renglones, cálculos y avance
# ---------------------------------------------------------------------------

def acumulado_anterior(contrato, numero):
    """{concepto_id: cantidad estimada en estimaciones anteriores del contrato}."""
    filas = EstimacionDetalle.objects.filter(estimacion__contrato=contrato, estimacion__numero_estimacion__lt=numero) \
        .values("concepto_id").annotate(total=Sum("cantidad_ejecutada"))
    return {f["concepto_id"]: f["total"] for f in filas}


def caratula(est):
    """
    Datos de la carátula de la estimación (los que pide el profesor). Los del contrato y la estimación salen de
    consultas; los acumulados y saldos se calculan. Las estimaciones anteriores son las de número menor del mismo
    contrato (solo puede haber una abierta, así que todas las anteriores ya están aprobadas).
    """
    c = est.contrato
    anteriores = Estimacion.objects.filter(contrato=c, numero_estimacion__lt=est.numero_estimacion) \
        .aggregate(importe=Sum("subtotal"), amortizacion=Sum("amortizacion_anticipo"))
    importe_ant = anteriores["importe"] or Decimal("0")
    amort_ant = anteriores["amortizacion"] or Decimal("0")
    importe_act = importe_ant + est.subtotal
    amort_act = amort_ant + est.amortizacion_anticipo
    return {
        "numero_contrato": c.numero_contrato, "razon_social": c.contratista, "rfc": c.contratista_rfc,
        "fianza_anticipo": c.numero_fianza_anticipo,
        "fecha": est.fecha_presentacion or timezone.localdate(),
        "numero": est.numero_estimacion, "folio": est.folio, "tipo": est.tipo,
        "monto_anticipo": c.monto_anticipo, "monto_contrato": c.monto_total_contratado,
        "importe_estimado": est.subtotal,
        "acumulado_anterior": importe_ant, "acumulado_actual": importe_act,
        "saldo_por_estimar": c.monto_total_contratado - importe_act,
        "amortizacion": est.amortizacion_anticipo,
        "amortizacion_anterior": amort_ant, "amortizacion_actual": amort_act,
        "saldo_por_amortizar": c.monto_anticipo - amort_act,
        "iva": est.iva, "retencion_atraso": est.retencion_atraso, "devolucion_retencion": est.devolucion_retencion,
        "retencion_sfp": est.retencion, "porcentaje_sfp": c.porcentaje_retencion,
        "total": est.monto_neto,
    }


def conceptos_caratula(est):
    """Detalle de cada concepto: nombre, acumulado anterior, estimado, acumulado actual, saldo, P.U. e importe."""
    filas = []
    for r in est.estimaciondetalle_set.select_related("concepto").order_by("concepto__clave"):
        contratado = r.concepto.volumen_total_contratado
        filas.append({
            "clave": r.concepto.clave, "nombre": r.concepto.descripcion, "unidad": r.concepto.unidad_medida,
            "contratado": contratado, "acumulado_anterior": r.cantidad_acumulada_anterior,
            "estimado": r.cantidad_ejecutada, "acumulado_actual": r.cantidad_acumulada,
            "saldo": contratado - r.cantidad_acumulada, "precio_unitario": r.precio_unitario, "importe": r.importe,
            "excedente": r.es_excedente,
        })
    return filas


# Notas firmadas de la obra: un renglón excedente (acumulado mayor al volumen contratado) solo se paga con orden
# escrita y debe citar una de ellas (Reglamento art. 118).
def notas_firmadas(obra):
    return obra.notabitacora_set.filter(estado_firma=bitacora.FIRMADA).select_related("tipo").order_by("-folio")


def avance_al_corte(obra, fecha):
    """(programado %, real %) a la fecha de corte; el real es el del último reporte diario aprobado."""
    prog = reportes.programado_en(obra, fecha)
    ultimo = ReporteDiario.objects.filter(obra=obra, estatus__nombre=APROBADO, fecha_reporte__lte=fecha) \
        .order_by("-fecha_reporte").values_list("avance_fisico_real_porcentaje", flat=True).first()
    return prog, (_q(ultimo) if ultimo is not None else None)


def saldo_por_amortizar(contrato, excepto=None):
    """Anticipo que falta por amortizar sin contar la estimación `excepto`."""
    otras = Estimacion.objects.filter(contrato=contrato)
    if excepto is not None:
        otras = otras.exclude(pk=excepto.pk)
    return contrato.monto_anticipo - (otras.aggregate(a=Sum("amortizacion_anticipo"))["a"] or Decimal(0))


def recalcular(est):
    """Amortización y retención/devolución por atraso, a partir del subtotal ya calculado por la BD.
    Los totales finales los hace el trigger fn_calcular_totales_estimacion.

    Amortización del anticipo (Reglamento art. 143) y retención por derechos (art. 128): porcentajes del contrato
    sobre el subtotal. Retención por atraso (Ley art. 46 Bis, Reglamento art. 88): si a la fecha de corte el avance
    real va detrás del programa, se retiene el % del contrato sobre el importe atrasado; si después se regulariza,
    se devuelve en la siguiente estimación. No se aplica si el Superintendente justifica un atraso no imputable.

    La amortización es la que capturó el Superintendente (amortizacion_manual) o, si no capturó nada,
    el porcentaje de anticipo del contrato sobre el importe; nunca pasa del importe ni del saldo por amortizar."""
    est.refresh_from_db(fields=["subtotal"])
    contrato = est.contrato
    obra = contrato.obra
    amort = est.amortizacion_anticipo if est.amortizacion_manual else _q(est.subtotal * contrato.porcentaje_anticipo / 100)
    est.amortizacion_anticipo = max(min(amort, est.subtotal, saldo_por_amortizar(contrato, est)), Decimal(0))
    prog, real = avance_al_corte(obra, est.fecha_corte)
    est.dias_atraso = reportes.dias_atraso(obra, est.fecha_corte, real) if real is not None else None
    requerido = Decimal(0)
    if prog is not None and real is not None and real < prog and not est.atraso_no_imputable:
        atrasado = contrato.monto_total_contratado * (prog - real) / 100
        requerido = _q(atrasado * contrato.porcentaje_retencion_atraso / 100)
    previas = Estimacion.objects.filter(contrato=contrato, numero_estimacion__lt=est.numero_estimacion) \
        .aggregate(r=Sum("retencion_atraso"), d=Sum("devolucion_retencion"))
    retenido = (previas["r"] or Decimal(0)) - (previas["d"] or Decimal(0))
    diferencia = requerido - retenido
    est.retencion_atraso = max(diferencia, Decimal(0))
    est.devolucion_retencion = min(max(-diferencia, Decimal(0)), max(retenido, Decimal(0)))
    est.save(update_fields=["amortizacion_anticipo", "dias_atraso", "retencion_atraso", "devolucion_retencion"])
    est.refresh_from_db()
    return {"programado": prog, "real": real, "requerido": requerido, "retenido_antes": retenido}


def avance(est):
    """Avance físico (programado vs real al corte) y financiero acumulado (lo aprobado + esta estimación)."""
    contrato = est.contrato
    prog, real = avance_al_corte(contrato.obra, est.fecha_corte)
    aprobado_antes = Estimacion.objects.filter(contrato=contrato, estatus__nombre=APROBADO,
                                               numero_estimacion__lt=est.numero_estimacion) \
        .aggregate(s=Sum("subtotal"))["s"] or Decimal(0)
    acumulado = aprobado_antes + est.subtotal
    monto = contrato.monto_total_contratado
    return {
        "programado": prog, "real": real,
        "acumulado": acumulado, "aprobado_antes": aprobado_antes,
        "pct_financiero": _q(acumulado * 100 / monto) if monto else None,
        "dias_atraso": est.dias_atraso, "critico": reportes.atraso_critico(est.dias_atraso),
    }


def faltantes_para_enviar(est):
    """
    Motivos por los que todavía no se puede enviar (lista vacía si se puede): sin cantidades, conceptos de otro
    tipo, excedentes sin nota firmada o falta del soporte de números generadores (Reglamento art. 132).
    """
    motivos = []
    renglones = list(est.estimaciondetalle_set.select_related("concepto", "nota_bitacora"))
    if not any(r.cantidad_ejecutada > 0 for r in renglones):
        motivos.append("Captura al menos un concepto con cantidad ejecutada.")
    for r in renglones:
        if r.concepto.tipo != est.tipo:
            motivos.append(f"El concepto {r.concepto.clave} es {r.concepto.get_tipo_display().lower()}: una estimación "
                           f"{est.tipo.lower()} solo lleva conceptos de su mismo tipo.")
        if r.es_excedente and not (r.nota_bitacora and r.nota_bitacora.estado_firma == bitacora.FIRMADA):
            motivos.append(f"El concepto {r.concepto.clave} rebasa el volumen contratado: cita la nota de bitácora "
                           "firmada que autorizó el excedente.")
    if not est.documentos.filter(categoria="Números generadores").exists():
        motivos.append("Adjunta los números generadores (Reglamento, art. 132).")
    if est.atraso_no_imputable and not (est.justificacion_atraso or "").strip():
        motivos.append("Escribe la justificación del atraso no imputable.")
    return motivos


def plazos(est):
    """Avisos de plazos de la Ley art. 54 (solo informativos)."""
    hoy = timezone.localdate()
    limite_presentacion = est.fecha_corte + timedelta(days=DIAS_PRESENTACION)
    datos = {"limite_presentacion": limite_presentacion, "presentada": None, "dias_tarde": 0,
             "limite_revision": None, "dias_restantes": None, "vencida": False}
    if est.fecha_envio:
        enviada = timezone.localtime(est.fecha_envio).date()
        datos["presentada"] = enviada
        datos["dias_tarde"] = max(0, (enviada - limite_presentacion).days)
        datos["limite_revision"] = enviada + timedelta(days=DIAS_REVISION)
        if est.estatus.nombre in EN_VALIDACION:
            datos["dias_restantes"] = (datos["limite_revision"] - hoy).days
            datos["vencida"] = datos["dias_restantes"] < 0
    else:
        datos["dias_restantes"] = (limite_presentacion - hoy).days
    return datos


# ---------------------------------------------------------------------------
# Operaciones (llamar dentro de transaction.atomic, con la estimación bloqueada)
# ---------------------------------------------------------------------------

# Guarda una decisión (con su sello de e.firma, si lo hay) en el historial de validaciones.
def _validar(est, usuario, rol, nuevo_estatus, comentarios=None, efirma=None):
    efirma = efirma or {}
    return ValidacionEstimacion.objects.create(
        estimacion=est, usuario_validador=usuario, rol_validador=rol, estatus=nuevo_estatus,
        comentarios=comentarios or None, fecha_validacion=timezone.now(),
        cadena_original=efirma.get("cadena"), sello=efirma.get("sello"), certificado=efirma.get("certificado"),
        certificado_numero=efirma.get("numero"), firmante_nombre=efirma.get("nombre"),
    )


def cadena_original(est, rol, usuario):
    """
    Cadena que se sella con la e.firma al aprobar: identifica la estimación, sus importes y cada renglón
    (clave, cantidad, importe). Si cambia cualquier cifra, el sello deja de corresponder.
    """
    renglones = est.estimaciondetalle_set.select_related("concepto").order_by("concepto__clave")
    campos = [
        "ESTIMACION", str(est.contrato.obra_id), est.contrato.obra.nombre, est.contrato.numero_contrato, est.folio,
        est.tipo, est.periodo_inicio.isoformat(), est.fecha_corte.isoformat(),
        f"{est.subtotal:.2f}", f"{est.amortizacion_anticipo:.2f}", f"{est.retencion:.2f}", f"{est.retencion_atraso:.2f}",
        f"{est.iva:.2f}", f"{est.monto_neto:.2f}",
        ";".join(f"{r.concepto.clave}:{r.cantidad_ejecutada:.4f}:{r.importe:.2f}" for r in renglones),
        rol, usuario.correo,
    ]
    return "||" + "|".join(" ".join(str(c).split()) for c in campos) + "||"


def enviar_a_revision(est, autor):
    """Pasa a Pendiente reiniciando decisiones previas y avisa al Supervisor."""
    for rol, decision in decisiones(est).items():
        if decision:
            _validar(est, autor, rol, reportes.estatus(PENDIENTE), "Reenviada a revisión tras una corrección.")
    est.estatus = reportes.estatus(PENDIENTE)
    est.fecha_envio = timezone.now()
    est.fecha_presentacion = timezone.localdate()
    est.save(update_fields=["estatus", "fecha_envio", "fecha_presentacion"])
    p = plazos(est)
    texto = (f"{autor} envió la estimación {est.folio} ({est.periodo_inicio:%d/%m/%Y} – {est.fecha_corte:%d/%m/%Y}) "
             f"de la obra «{est.contrato.obra.nombre}» por $ {est.subtotal:,.2f} antes de IVA.\n"
             f"Estado: {estado_legible(est)}.")
    if p["dias_tarde"]:
        texto += f"\n\nSe presentó {p['dias_tarde']} día(s) después del plazo de 6 días naturales tras el corte."
    notificar(_correos(est, (ROL_SUPERVISOR,)), f"Estimación por revisar · {est.contrato.obra.nombre} · {est.folio}",
              texto + f"\n\nTienes hasta el {p['limite_revision']:%d/%m/%Y} para revisarla (Pendientes).{_enlace(est)}")


# Guarda la decisión de un rol y recalcula el estatus. Con por_admin es un cambio del Administrador (CU-16 o CU-17),
# que siempre trae motivo y se avisa a todos los involucrados.
def registrar_decision(est, usuario, rol, nuevo_estatus, comentarios, por_admin=False, efirma=None):
    _validar(est, usuario, rol, nuevo_estatus, comentarios, efirma)
    est.estatus = reportes.estatus(estatus_calculado(decisiones(est)))
    est.save(update_fields=["estatus"])
    if por_admin:
        _avisar_correccion(est, usuario, rol, nuevo_estatus, comentarios)
    else:
        _avisar_decision(est, usuario, rol, nuevo_estatus.nombre, comentarios)
    return est


# Liga a la estimación para el final de los correos.
def _enlace(est):
    if not settings.SITE_URL:
        return ""
    return "\n\n" + settings.SITE_URL + reverse("estimacion_detalle", args=[est.contrato.obra_id, est.pk])


# Correos de las personas activas con esos roles en la obra.
def _correos(est, roles):
    return [a.usuario.correo for a in UsuarioProyectoRol.objects.filter(
        obra=est.contrato.obra, rol__nombre__in=roles, usuario__activo=True).select_related("usuario")]


# Correo del Superintendente que la elaboró, si su cuenta está activa.
def _autor(est):
    return [est.superintendente.correo] if est.superintendente.activo else []


# Avisa la decisión del Supervisor o del Residente al Superintendente y a quien le toque después.
def _avisar_decision(est, quien, rol, decision, comentarios):
    obra = est.contrato.obra.nombre
    palabra = {APROBADO: "aprobada", RECHAZADO: "rechazada", OBSERVACIONES: "regresada con observaciones"}[decision]
    texto = f"La estimación {est.folio} de la obra «{obra}» fue {palabra} por el {rol} ({quien}).\n" \
            f"Estado: {estado_legible(est)}."
    if comentarios:
        texto += f"\n\n{'Motivo' if decision == RECHAZADO else 'Comentarios'}:\n{comentarios}"
    if decision in (RECHAZADO, OBSERVACIONES):
        texto += "\n\nCorrígela en el sistema y reenvíala a revisión."
    destinatarios = set(_autor(est))
    if rol == ROL_SUPERVISOR and decision == APROBADO:
        destinatarios |= set(_correos(est, (ROL_RESIDENTE,)))
        texto += "\n\nPasa al Residente para su validación final."
    if rol == ROL_RESIDENTE:
        destinatarios |= set(_correos(est, (ROL_SUPERVISOR,)))
    asunto = {APROBADO: "aprobada", RECHAZADO: "rechazada", OBSERVACIONES: "con observaciones"}[decision]
    notificar(sorted(destinatarios), f"Estimación {asunto} · {obra} · {est.folio}", texto + _enlace(est))


# Avisa el cambio del Administrador al Superintendente, al Supervisor y al Residente.
def _avisar_correccion(est, admin, rol, nuevo_estatus, motivo):
    destinatarios = set(_autor(est)) | set(_correos(est, ROLES))
    destinatarios.discard(admin.correo)
    notificar(
        sorted(destinatarios),
        f"Cambio de estatus en estimación · {est.contrato.obra.nombre} · {est.folio}",
        f"{admin} (administrador) cambió la decisión del {rol} a «{nuevo_estatus.nombre}» en la estimación "
        f"{est.folio} de la obra «{est.contrato.obra.nombre}».\nEstado: {estado_legible(est)}.\n\n"
        f"Motivo:\n{motivo}{_enlace(est)}",
    )


# ---------------------------------------------------------------------------
# Bandeja «Pendientes»
# ---------------------------------------------------------------------------

def pendientes_de(usuario):
    """Estimaciones que requieren acción del usuario: (revisar, corregir)."""
    revisar, corregir = [], []
    for obra in obras_de(usuario).order_by("nombre"):
        propios = roles_en(usuario, obra)
        if puede(usuario, obra, VALIDAR_ESTIMACION):
            estados = [e for rol, e in ((ROL_SUPERVISOR, PENDIENTE), (ROL_RESIDENTE, EN_REVISION)) if rol in propios]
            for est in Estimacion.objects.filter(contrato__obra=obra, estatus__nombre__in=estados) \
                    .select_related("contrato__obra", "estatus", "superintendente").order_by("numero_estimacion"):
                revisar.append((est, estado_legible(est)))
        if ROL_SUPERINTENDENTE in propios:
            for est in Estimacion.objects.filter(contrato__obra=obra, superintendente=usuario,
                                                 estatus__nombre__in=EDITABLES) \
                    .select_related("contrato__obra", "estatus").order_by("numero_estimacion"):
                corregir.append((est, estado_legible(est)))
    return revisar, corregir
