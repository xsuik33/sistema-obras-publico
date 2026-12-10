from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


# PDF de los reportes diario y mensual, las notas de bitácora, las estimaciones y el expediente (reportlab).

# Párrafo con el texto escapado; los saltos de línea se conservan.
def _p(texto, estilo):
    return Paragraph(escape(str(texto)).replace("\n", "<br/>"), estilo)


def _local(momento):
    """Fecha y hora en la zona horaria del sistema (en la BD se guardan en UTC)."""
    return timezone.localtime(momento) if momento and timezone.is_aware(momento) else momento


# «$ 1,234.56».
def _dinero(valor):
    return f"$ {valor:,.2f}"


# Reporte diario: datos del día, avance contra programa, personal y maquinaria, y validaciones.
def reporte_diario_pdf(reporte, estado, desviacion, financiero, validaciones):
    base = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=base["Normal"], fontSize=9.5, leading=13)
    suave = ParagraphStyle("s", parent=normal, textColor=colors.HexColor("#667085"))
    h1 = ParagraphStyle("h1", parent=base["Title"], fontSize=17, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=11.5, spaceBefore=10, spaceAfter=3)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=f"Reporte diario {reporte.fecha_reporte:%d/%m/%Y}", author="Sistema de Obras",
    )
    historia = [
        _p(f"Reporte diario · {reporte.fecha_reporte:%d/%m/%Y}", h1),
        _p(f"{reporte.obra.nombre}", normal),
        _p(f"Supervisor: {reporte.supervisor} · Estado: {estado}", suave),
        Spacer(1, 8),
    ]

    jornada = "—"
    if reporte.jornada_inicio:
        fin = reporte.jornada_fin.strftime("%H:%M") if reporte.jornada_fin else "?"
        jornada = f"{reporte.jornada_inicio:%H:%M} – {fin}"
    clima = reporte.clima or "—"
    if reporte.temperatura_c is not None:
        clima += f" · {reporte.temperatura_c} °C"
    datos = [
        ["Avance físico real", f"{reporte.avance_fisico_real_porcentaje:.2f} %", "Jornada", jornada],
        ["Clima", clima, "Fecha de registro", f"{_local(reporte.fecha_registro):%d/%m/%Y %H:%M}"],
    ]
    if desviacion:
        datos.append(["Avance programado", f"{desviacion['programado']} %", "Desviación", desviacion["texto"]])
    tabla = Table(datos, colWidths=[3.4 * cm, 5 * cm, 3.4 * cm, 5 * cm])
    tabla.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9.5), ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#667085")),
        ("TEXTCOLOR", (2, 0), (2, -1), colors.HexColor("#667085")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9dde4")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    historia.append(tabla)

    for titulo, texto in (
        ("Actividades realizadas", reporte.actividades_realizadas), ("Incidencias", reporte.incidencias),
        ("Incidentes de seguridad", reporte.incidentes_seguridad),
        ("Observaciones y acciones correctivas", reporte.observaciones),
    ):
        if texto:
            historia += [_p(titulo, h2), _p(texto, normal)]

    personal = [f"{p.nombre} ({p.categoria})" for p in reporte.personal.order_by("categoria", "nombre")]
    maquinaria = [str(m) for m in reporte.maquinaria.order_by("descripcion")]
    historia.append(_p("Personal y maquinaria", h2))
    historia.append(_p(f"Personal ({len(personal)}): " + (", ".join(personal) or "sin registro"), normal))
    historia.append(_p(f"Maquinaria ({len(maquinaria)}): " + (", ".join(maquinaria) or "sin registro"), normal))

    if desviacion and desviacion.get("critico"):
        dias = desviacion["dias_atraso"]
        historia.append(_p(f"Atraso crítico · {dias} día{'s' if dias != 1 else ''} detrás del programa", h2))
        if reporte.atraso_solicitud:
            historia.append(_p(f"Solicitud: {reporte.atraso_solicitud}", normal))
        historia.append(_p(reporte.atraso_causa or "Sin causa documentada.", normal if reporte.atraso_causa else suave))

    notas = list(reporte.notas.select_related("tipo").order_by("folio"))
    if notas:
        historia.append(_p("Notas de bitácora vinculadas", h2))
        for n in notas:
            historia.append(_p(f"Nota {n.folio} · {n.tipo.nombre} · {n.estado_firma}: {n.descripcion[:160]}", normal))

    if financiero:
        historia.append(_p("Resumen financiero", h2))
        filas = [
            ["Monto del contrato", _dinero(financiero["monto"])],
            ["Avance físico × monto del contrato", _dinero(financiero["fisico"])],
            ["Aprobado en estimaciones", _dinero(financiero["estimado"])],
            ["Diferencia por estimar", _dinero(financiero["por_estimar"])],
        ]
        t = Table(filas, colWidths=[9 * cm, 6.8 * cm])
        t.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 9.5), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9dde4")),
        ]))
        historia.append(t)

    historia.append(_p("Revisión", h2))
    if validaciones:
        for v in validaciones:
            rol = {"Superintendente Contratista": "Superintendente"}.get(v.rol_validador, v.rol_validador or "")
            linea = f"{v.estatus.nombre} · {rol + ' · ' if rol else ''}{v.usuario_validador} · {_local(v.fecha_validacion):%d/%m/%Y %H:%M}"
            if v.comentarios:
                linea += f"\n{v.comentarios}"
            historia.append(_p(linea, normal))
            historia.append(Spacer(1, 3))
    else:
        historia.append(_p("Todavía no ha sido revisado.", suave))

    doc.build(historia)
    return buffer.getvalue()


# Tabla con el estilo del sistema; «derecha» son las columnas numéricas que se alinean a la derecha.
def _tabla(filas, anchos, encabezado=False, derecha=()):
    t = Table(filas, colWidths=anchos, repeatRows=1 if encabezado else 0)
    estilo = [
        ("FONTSIZE", (0, 0), (-1, -1), 9), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9dde4")),
    ]
    if encabezado:
        estilo += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f5f6f8")),
                   ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#667085"))]
    estilo += [("ALIGN", (c, 0), (c, -1), "RIGHT") for c in derecha]
    t.setStyle(TableStyle(estilo))
    return t


# Reporte mensual con su consolidado (congelado si ya está aprobado) y sus validaciones.
def reporte_mensual_pdf(reporte, mes, estado, c, congelado, validaciones):
    """PDF del reporte mensual (CU-04). `c` es el consolidado de obras.mensuales.consolidar."""
    base = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=base["Normal"], fontSize=9.5, leading=13)
    suave = ParagraphStyle("s", parent=normal, textColor=colors.HexColor("#667085"))
    h1 = ParagraphStyle("h1", parent=base["Title"], fontSize=17, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=11.5, spaceBefore=10, spaceAfter=3)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=f"Reporte mensual {mes}", author="Sistema de Obras",
    )
    av, di = c["avance"], c["diarios"]
    historia = [
        _p(f"Reporte mensual · {mes}", h1),
        _p(reporte.obra.nombre, normal),
        _p(f"Supervisor: {reporte.supervisor} · Periodo: {c['periodo']['inicio']} – {c['periodo']['corte']} · "
           f"Estado: {estado}", suave),
        _p(("Cifras congeladas al aprobarse" if congelado else "Cifras calculadas") + f" el {c['generado']}.", suave),
        Spacer(1, 8),
    ]
    pct = lambda v: f"{v} %" if v else "—"  # noqa: E731
    historia.append(_tabla([
        ["Avance real al corte", pct(av["corte"]), "Avance en el mes", pct(av["mes"])],
        ["Programado al corte", pct(av["programado"]), "Desviación", av["texto"] or "—"],
        ["Reportes diarios", f"{di['total']} de {c['periodo']['dias']} días", "Aprobados", str(di["aprobados"])],
    ], [3.6 * cm, 4.9 * cm, 3.6 * cm, 4.9 * cm]))

    if c["advertencias"]:
        historia += [_p("Advertencias", h2)] + [_p(f"• {a}", normal) for a in c["advertencias"]]

    historia += [_p("Resumen del mes", h2), _p(reporte.resumen or "—", normal)]
    if reporte.observaciones:
        historia += [_p("Observaciones", h2), _p(reporte.observaciones, normal)]

    if di["filas"]:
        historia.append(_p("Reportes diarios del periodo", h2))
        filas = [["Fecha", "Avance", "Estatus"]] + [[d["fecha"], f"{d['avance']} %", d["estatus"]] for d in di["filas"]]
        historia.append(_tabla(filas, [5 * cm, 4 * cm, 8 * cm], encabezado=True, derecha=(1,)))
        if di["fechas_sin_reporte"]:
            historia.append(_p("Días sin reporte: " + ", ".join(di["fechas_sin_reporte"]), suave))
    if c["clima"]:
        historia.append(_p("Clima: " + ", ".join(f"{n} ({k})" for n, k in c["clima"]), suave))

    for titulo, clave in (("Incidencias", "incidencias"), ("Incidentes de seguridad", "seguridad")):
        if c[clave]:
            historia.append(_p(titulo, h2))
            historia += [_p(f"{i['fecha']} · {i['texto']}", normal) for i in c[clave]]

    est = c["estimaciones"]
    historia.append(_p("Estimaciones", h2))
    if est:
        if est["filas"]:
            filas = [["Folio", "Corte", "Subtotal", "Estatus"]] + [
                [e["folio"], e["corte"], e["subtotal"], e["estatus"]] for e in est["filas"]]
            historia.append(_tabla(filas, [4.5 * cm, 3.5 * cm, 4.5 * cm, 4.5 * cm], encabezado=True, derecha=(2,)))
            historia.append(Spacer(1, 4))
        resumen = [["Aprobado en el mes", est["aprobado_mes"]], ["Acumulado aprobado al corte", est["acumulado"]],
                   ["Monto del contrato", est["monto"]]]
        if est["avance_financiero"]:
            resumen.append(["Avance financiero", f"{est['avance_financiero']} %"])
        historia.append(_tabla(resumen, [10 * cm, 7 * cm], derecha=(1,)))
    else:
        historia.append(_p("La obra no tiene contrato registrado.", suave))

    bt = c["bitacora"]
    historia.append(_p("Bitácora del periodo", h2))
    if bt["filas"]:
        filas = [["Folio", "Tipo", "Nota", "Firma"]] + [
            [str(n["folio"]), n["tipo"], _p(n["texto"], normal), n["estado"]] for n in bt["filas"]]
        historia.append(_tabla(filas, [1.5 * cm, 2.8 * cm, 10.2 * cm, 2.5 * cm], encabezado=True))
    else:
        historia.append(_p("Sin notas de bitácora en el periodo.", suave))

    historia.append(_p("Revisión", h2))
    for v in validaciones:
        rol = {"Superintendente Contratista": "Superintendente"}.get(v.rol_validador, v.rol_validador)
        linea = f"{v.estatus.nombre} · {rol} · {v.usuario_validador} · {_local(v.fecha_validacion):%d/%m/%Y %H:%M}"
        historia.append(_p(linea + (f"\n{v.comentarios}" if v.comentarios else ""), normal))
    if not validaciones:
        historia.append(_p("Todavía no ha sido revisado.", suave))

    doc.build(historia)
    return buffer.getvalue()


# Nota de bitácora con sus firmas y los sellos de e.firma.
def nota_bitacora_pdf(nota, estado, firmas):
    """
    PDF de una nota de bitácora (CU-09/CU-10). `firmas` es una lista de (FirmaNotaBitacora, sello_valido),
    donde sello_valido es True/False si la firma se hizo con e.firma y None si no tiene sello.
    """
    base = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=base["Normal"], fontSize=9.5, leading=13)
    suave = ParagraphStyle("s", parent=normal, textColor=colors.HexColor("#667085"))
    mono = ParagraphStyle("m", parent=normal, fontName="Courier", fontSize=6.6, leading=8.2, wordWrap="CJK")
    h1 = ParagraphStyle("h1", parent=base["Title"], fontSize=17, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=11.5, spaceBefore=10, spaceAfter=3)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=f"Nota de bitácora {nota.folio:03d}", author="Sistema de Obras",
    )
    historia = [
        _p(f"Bitácora de obra · Nota {nota.folio:03d}", h1),
        _p(nota.obra.nombre, normal),
        _p(f"Tipo: {nota.tipo.nombre} · Autor: {nota.usuario_creador} · {_local(nota.fecha_nota):%d/%m/%Y %H:%M} · "
           f"Estado: {estado}", suave),
        Spacer(1, 8),
        _p("Contenido", h2),
        _p(nota.descripcion, normal),
    ]
    if nota.nota_relacionada:
        historia.append(_p(f"Responde a la nota {nota.nota_relacionada.folio:03d}.", suave))

    historia.append(_p("Firmas", h2))
    if not firmas:
        historia.append(_p("Todavía nadie ha firmado.", suave))
    for firma, valido in firmas:
        renglones = [
            [_p(f"{firma.decision} · {firma.usuario_firmante} · {firma.rol_firmante}", normal),
             _p(f"{_local(firma.fecha_firma):%d/%m/%Y %H:%M}", suave)],
        ]
        if firma.comentarios:
            renglones.append([_p(firma.comentarios, suave), ""])
        if firma.con_efirma:
            sello = "Sello VÁLIDO" if valido else "Sello NO VÁLIDO: la nota o el certificado no coinciden"
            renglones += [
                [_p(f"e.firma de {firma.firmante_nombre or '—'} · Certificado {firma.certificado_numero} · {sello}", suave), ""],
                [_p("Cadena original: " + (firma.cadena_original or ""), mono), ""],
                [_p("Sello digital: " + firma.sello, mono), ""],
            ]
        elif firma.decision == "Firmada":
            renglones.append([_p("Firma registrada en el sistema, sin e.firma (firma del autor al crear la nota).", suave), ""])
        t = Table(renglones, colWidths=[13.2 * cm, 3.8 * cm])
        estilo = [
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D0D5DD")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F4F7")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ]
        estilo += [("SPAN", (0, i), (1, i)) for i in range(1, len(renglones))]
        t.setStyle(TableStyle(estilo))
        historia += [t, Spacer(1, 6)]

    historia += [Spacer(1, 6), _p(
        "Los sellos se generan con la e.firma del Sistema de Obras de cada firmante (Ed25519) sobre la cadena original "
        "de la nota, con certificados emitidos por la autoridad certificadora del sistema. Cualquier cambio en la nota "
        "invalida el sello. El PIN de cada firmante no se guarda.", suave)]
    doc.build(historia)
    return buffer.getvalue()


# Estimación: carátula con importes, deducciones y conceptos, y validaciones.
def estimacion_pdf(est, estado, c, conceptos, validaciones):
    """
    PDF de una estimación (incremento 2): carátula con los datos que pide el profesor, detalle de cada concepto y
    aprobaciones. `c` es estimaciones.caratula(est); `conceptos`, estimaciones.conceptos_caratula(est);
    `validaciones`, una lista de (ValidacionEstimacion, sello_valido) con sello_valido None si no tiene e.firma.
    """
    from reportlab.lib.pagesizes import landscape
    base = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=base["Normal"], fontSize=8.5, leading=11)
    chico = ParagraphStyle("c", parent=normal, fontSize=7.5, leading=9.5)
    suave = ParagraphStyle("s", parent=normal, textColor=colors.HexColor("#667085"))
    mono = ParagraphStyle("m", parent=normal, fontName="Courier", fontSize=6.4, leading=8, wordWrap="CJK")
    h1 = ParagraphStyle("h1", parent=base["Title"], fontSize=16, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=11, spaceBefore=8, spaceAfter=3)

    # Cantidad con hasta 4 decimales, sin ceros de sobra.
    def cant(v):
        return f"{v:,.4f}".rstrip("0").rstrip(".") if v is not None else "—"

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(letter), leftMargin=1.4 * cm, rightMargin=1.4 * cm, topMargin=1.3 * cm,
        bottomMargin=1.3 * cm, title=f"Estimación {est.folio}", author="Sistema de Obras",
    )
    historia = [
        _p(f"Estimación No. {c['numero']} ({c['folio']}) · {c['tipo']}", h1),
        _p(f"{est.contrato.obra.nombre} · Periodo {est.periodo_inicio:%d/%m/%Y} – {est.fecha_corte:%d/%m/%Y} · "
           f"Superintendente: {est.superintendente} · Estado: {estado}", suave),
        Spacer(1, 6),
    ]
    izq = [
        ["No. de contrato", c["numero_contrato"]],
        ["Razón social del contratista", _p(c["razon_social"], normal)],
        ["RFC", c["rfc"] or "—"],
        ["No. de fianza del anticipo", c["fianza_anticipo"] or "—"],
        ["Fecha", f"{c['fecha']:%d/%m/%Y}"],
        ["No. de estimación", f"{c['numero']} ({c['folio']})"],
        ["Tipo de estimación", c["tipo"]],
    ]
    centro = [
        ["Monto del contrato", _dinero(c["monto_contrato"])],
        ["Monto del anticipo", _dinero(c["monto_anticipo"])],
        ["Importe estimado", _dinero(c["importe_estimado"])],
        ["Acumulado anterior", _dinero(c["acumulado_anterior"])],
        ["Acumulado actual", _dinero(c["acumulado_actual"])],
        ["Saldo por estimar", _dinero(c["saldo_por_estimar"])],
    ]
    der = [
        ["Amortización del anticipo", _dinero(c["amortizacion"])],
        ["Amort. acumulada anterior", _dinero(c["amortizacion_anterior"])],
        ["Amort. acumulada actual", _dinero(c["amortizacion_actual"])],
        ["Saldo por amortizar", _dinero(c["saldo_por_amortizar"])],
        ["IVA", _dinero(c["iva"])],
        ["Retención por atraso", _dinero(c["retencion_atraso"])],
        [f"Retención SFP ({c['porcentaje_sfp']:.2f} %)", _dinero(c["retencion_sfp"])],
    ]
    if c["devolucion_retencion"]:
        der.append(["Devolución de retención", _dinero(c["devolucion_retencion"])])
    der.append(["TOTAL", _dinero(c["total"])])
    t_der = _tabla(der, [4.4 * cm, 3.4 * cm], derecha=(1,))
    t_der.setStyle(TableStyle([("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                               ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f5f6f8"))]))
    bloques = Table([[_tabla(izq, [4.4 * cm, 4.3 * cm]), _tabla(centro, [3.6 * cm, 3.6 * cm], derecha=(1,)), t_der]],
                    colWidths=[8.9 * cm, 7.4 * cm, 8.0 * cm])
    bloques.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    historia.append(bloques)
    historia.append(Spacer(1, 2))

    historia.append(_p("Detalle de cada concepto", h2))
    filas = [["Clave", "Concepto", "Unidad", "Acum. anterior", "Estimado", "Acum. actual", "Saldo", "P. U.", "Importe"]]
    for k in conceptos:
        filas.append([k["clave"], _p(k["nombre"] + (" (excedente)" if k["excedente"] else ""), chico), k["unidad"],
                      cant(k["acumulado_anterior"]), cant(k["estimado"]), cant(k["acumulado_actual"]),
                      cant(k["saldo"]), _dinero(k["precio_unitario"]), _dinero(k["importe"])])
    if len(filas) == 1:
        filas.append(["—", "Sin conceptos", "", "", "", "", "", "", ""])
    filas.append(["", "Importe estimado", "", "", "", "", "", "", _dinero(c["importe_estimado"])])
    t_conc = _tabla(filas, [1.8 * cm, 8.2 * cm, 1.4 * cm, 2.2 * cm, 2.0 * cm, 2.2 * cm, 2.0 * cm, 2.1 * cm, 2.5 * cm],
                    encabezado=True, derecha=(3, 4, 5, 6, 7, 8))
    t_conc.setStyle(TableStyle([("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    historia.append(t_conc)

    historia.append(_p("Revisión y aprobaciones", h2))
    if not validaciones:
        historia.append(_p("Todavía no ha sido revisada.", suave))
    for v, valido in validaciones:
        renglones_v = [[_p(f"{v.estatus.nombre} · {v.usuario_validador} · {v.rol_validador or '—'}", normal),
                        _p(f"{_local(v.fecha_validacion):%d/%m/%Y %H:%M}", suave)]]
        if v.comentarios:
            renglones_v.append([_p(v.comentarios, suave), ""])
        if v.con_efirma:
            sello = "Sello VÁLIDO" if valido else "Sello NO VÁLIDO: la estimación o el certificado no coinciden"
            renglones_v += [
                [_p(f"e.firma de {v.firmante_nombre or '—'} · Certificado {v.certificado_numero} · {sello}", suave), ""],
                [_p("Cadena original: " + (v.cadena_original or ""), mono), ""],
                [_p("Sello digital: " + v.sello, mono), ""],
            ]
        t = Table(renglones_v, colWidths=[20.4 * cm, 4 * cm])
        estilo = [("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D0D5DD")),
                  ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F4F7")),
                  ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]
        estilo += [("SPAN", (0, i), (1, i)) for i in range(1, len(renglones_v))]
        t.setStyle(TableStyle(estilo))
        historia += [t, Spacer(1, 5)]

    doc.build(historia)
    return buffer.getvalue()


# Expediente de la obra (CU-12): datos, equipo, contrato, avance, estimaciones, reportes, bitácora, documentos e
# historial.
def expediente_pdf(obra, identificador, estado, equipo, x, movimientos):
    """
    PDF del expediente de la obra (incremento 3, CU-12): datos generales, equipo, contrato, avance, estimaciones,
    reportes, bitácora, documentos del repositorio e historial. `x` es consulta.expediente(usuario, obra), así que
    respeta lo que el usuario puede ver; una sección que no se pudo cargar sale con un aviso.
    """
    base = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=base["Normal"], fontSize=9, leading=12)
    suave = ParagraphStyle("s", parent=normal, textColor=colors.HexColor("#667085"))
    h1 = ParagraphStyle("h1", parent=base["Title"], fontSize=17, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=11.5, spaceBefore=10, spaceAfter=3)

    def tabla(filas, anchos, derecha=()):
        t = Table(filas, colWidths=anchos, repeatRows=1)
        estilo = [("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                  ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F4F7")),
                  ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9dde4")), ("VALIGN", (0, 0), (-1, -1), "TOP")]
        estilo += [("ALIGN", (c, 0), (c, -1), "RIGHT") for c in derecha]
        t.setStyle(TableStyle(estilo))
        return t

    # Agrega una sección; si su carga falló o no tiene datos, pone un aviso en su lugar.
    def seccion(titulo, clave, armar, vacio):
        historia.append(_p(titulo, h2))
        s = x.get(clave) or {"ok": False}
        if not s["ok"]:
            historia.append(_p(f"No se pudo cargar esta sección ({titulo.lower()}).", suave))
            return
        contenido = armar(s["datos"])
        historia.extend(contenido if contenido else [_p(vacio, suave)])

    def fecha(d):
        return f"{d:%d/%m/%Y}" if d else "—"

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.6 * cm, bottomMargin=1.6 * cm,
        title=f"Expediente {obra.nombre}", author="Sistema de Obras",
    )
    historia = [
        _p(f"Expediente de la obra · {obra.nombre}", h1),
        _p(f"Identificador {identificador} · Estado: {estado} · Generado el "
           f"{_local(timezone.now()):%d/%m/%Y %H:%M}", suave),
        Spacer(1, 6),
        tabla([["Dato", "Valor"],
               ["Ubicación", _p(obra.ubicacion or "—", normal)],
               ["Inicio oficial", fecha(obra.fecha_inicio_oficial)],
               ["Fin oficial", fecha(obra.fecha_fin_oficial)],
               ["Coordenadas", f"{obra.latitud}, {obra.longitud}" if obra.latitud is not None else "—"]],
              [4.5 * cm, 13.4 * cm]),
    ]

    historia.append(_p("Equipo de la obra", h2))
    filas = [["Rol", "Persona", "Correo"]] + [[a.rol.nombre, str(a.usuario), a.usuario.correo] for a in equipo]
    historia.append(tabla(filas, [5 * cm, 6 * cm, 6.9 * cm]) if len(filas) > 1 else _p("Sin equipo asignado.", suave))

    # Funciones que arman cada sección a partir de los datos del expediente.
    def _contrato(d):
        if not d:
            return None
        c = d["c"]
        partes = [tabla([["Dato", "Valor"],
                         ["Número de contrato", c.numero_contrato], ["Contratista", c.contratista or "—"],
                         ["RFC", c.contratista_rfc or "—"], ["Monto contratado", _dinero(c.monto_total_contratado)],
                         ["Anticipo", f"{c.porcentaje_anticipo:g} % · {_dinero(c.monto_anticipo)}"],
                         ["Fianza del anticipo", c.numero_fianza_anticipo or "—"],
                         ["Vigencia", f"{fecha(c.fecha_inicio)} – {fecha(c.fecha_fin)}"]], [4.5 * cm, 13.4 * cm])]
        if d["anticipos"]:
            partes += [Spacer(1, 4), tabla([["Anticipo", "Monto", "Programado", "Estatus"]] +
                                           [[a.tipo, _dinero(a.monto), fecha(a.fecha_programada), a.estatus]
                                            for a in d["anticipos"]], [5 * cm, 4 * cm, 4 * cm, 4.9 * cm], derecha=(1,))]
        return partes
    seccion("Contrato", "contrato", _contrato, "La obra todavía no tiene contrato.")

    def _avance(d):
        filas = [["Indicador", "Valor"],
                 ["Avance físico programado", f"{d['programado']} %" if d["programado"] is not None else "—"],
                 ["Avance físico real", f"{d['real']} %" if d["real"] is not None else "—"],
                 ["Desviación", d.get("texto") or "—"]]
        f = d.get("financiero")
        if f:
            filas += [["Estimado aprobado", f"{_dinero(f['estimado'])} ({f['pct_estimado']} % del contrato)"],
                      ["Neto pagado en estimaciones", _dinero(f["neto"])]]
        return [tabla(filas, [6 * cm, 11.9 * cm])]
    seccion(f"Avance al {fecha(timezone.localdate())}", "avance", _avance, "")

    def _estimaciones(d):
        if not d["lista"]:
            return None
        return [tabla([["Folio", "Tipo", "Periodo", "Importe", "Neto", "Estatus"]] +
                      [[e.folio, e.tipo, f"{fecha(e.periodo_inicio)} – {fecha(e.fecha_corte)}", _dinero(e.subtotal),
                        _dinero(e.monto_neto), e.estatus.nombre] for e in d["lista"]],
                      [2 * cm, 2.6 * cm, 4.2 * cm, 3.1 * cm, 3.1 * cm, 2.9 * cm], derecha=(3, 4))]
    seccion("Estimaciones", "estimaciones", _estimaciones, "Sin estimaciones.")

    def _reportes(_):
        filas = [["Reportes", "Total", "Por estatus"]]
        for clave, nombre in (("diarios", "Diarios"), ("mensuales", "Mensuales")):
            s = x.get(clave) or {"ok": False}
            if s["ok"]:
                conteo = ", ".join(f"{k}: {v}" for k, v in sorted(s["datos"]["conteo"].items())) or "—"
                filas.append([nombre, str(s["datos"]["n"]), _p(conteo, normal)])
            else:
                filas.append([nombre, "—", _p("No se pudo cargar.", suave)])
        return [tabla(filas, [3.5 * cm, 2 * cm, 12.4 * cm], derecha=(1,))]
    seccion("Reportes de supervisión", "diarios", _reportes, "")

    def _bitacora(d):
        if not d["n"]:
            return None
        return [_p(f"{d['n']} notas · " + ", ".join(f"{k}: {v}" for k, v in sorted(d["conteo"].items())), normal),
                Spacer(1, 3),
                tabla([["Folio", "Tipo", "Descripción", "Estado"]] +
                      [[str(n.folio), n.tipo.nombre, _p(n.descripcion[:160], normal), n.estado_firma]
                       for n in d["recientes"]], [1.5 * cm, 3 * cm, 10.4 * cm, 3 * cm])]
    seccion("Bitácora (notas más recientes)", "bitacora", _bitacora, "Sin notas de bitácora.")

    def _documentos(d):
        if not d["lista"]:
            return None
        return [tabla([["Documento", "Categoría", "Subió", "Fecha"]] +
                      [[_p(doc.nombre_archivo, normal), doc.categoria, str(doc.usuario_subida),
                        fecha(_local(doc.fecha_subida))] for doc in d["lista"]],
                      [7.4 * cm, 3.6 * cm, 4.4 * cm, 2.5 * cm])]
    seccion("Repositorio de documentos", "documentos", _documentos, "Sin documentos en el repositorio.")

    historia.append(_p("Historial (movimientos más recientes)", h2))
    if movimientos:
        historia.append(tabla([["Fecha", "Usuario", "Movimiento"]] +
                              [[f"{_local(m.action_time):%d/%m/%Y %H:%M}", str(m.user) if m.user else "—",
                                _p(m.change_message or m.object_repr, normal)] for m in movimientos],
                              [3 * cm, 4.4 * cm, 10.5 * cm]))
    else:
        historia.append(_p("Sin movimientos registrados.", suave))

    doc.build(historia)
    return buffer.getvalue()
