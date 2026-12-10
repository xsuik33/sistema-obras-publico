from datetime import date
from unittest import mock
from decimal import Decimal

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from obras.tests import efirma_prueba
from obras import efirma
from obras import bitacora, estimaciones, reportes
from obras.documentos import validar
from obras.models import (
    CatalogoConcepto, CatalogoTipoNota, Contrato, Estimacion, NotaBitacora, Obra, ProgramaObra, ReporteDiario, Rol,
    Usuario, UsuarioProyectoRol,
)

MEMORIA = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
PDF = b"%PDF-1.7\n" + b"x" * 64


# Pruebas de estimaciones (CU-02, CU-05, CU-08, CU-16, CU-17).
@override_settings(ADMIN_EMAILS=["admin@obras.test"], SITE_URL="", STORAGES=MEMORIA)
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Programa lineal: 1 de enero (0 %) al 31 de enero (30 %), 1 % por día.
        cls.obra = Obra.objects.create(nombre="Puente Norte", fecha_inicio_oficial=date(2026, 1, 1))
        ProgramaObra.objects.create(obra=cls.obra, fecha=date(2026, 1, 31), avance_programado_porcentaje=30)
        cls.contrato = Contrato.objects.create(
            obra=cls.obra, numero_contrato="LP-2026-001", contratista="Constructora", monto_total_contratado=Decimal("1000000"),
            porcentaje_anticipo=30, porcentaje_retencion=Decimal("0.5"), porcentaje_iva=16, fecha_inicio=date(2026, 1, 1))
        cls.a = CatalogoConcepto.objects.create(obra=cls.obra, clave="A1", descripcion="Concreto", unidad_medida="m3",
                                                volumen_total_contratado=100, precio_unitario=1000)
        cls.b = CatalogoConcepto.objects.create(obra=cls.obra, clave="B1", descripcion="Acero", unidad_medida="ton",
                                                volumen_total_contratado=50, precio_unitario=18000)
        cls.superint = cls._usuario("superint", reportes.ROL_SUPERINTENDENTE)
        cls.supervisor = cls._usuario("supervisor", "Supervisor")
        cls.residente = cls._usuario("residente", reportes.ROL_RESIDENTE)
        cls.admin = cls._usuario("admin", "Administrador")

    @classmethod
    def _usuario(cls, nombre, rol):
        u = Usuario.objects.create_user(f"{nombre}@obras.test", "Clave-segura-123", nombre=nombre.title(), apellidos="Prueba")
        UsuarioProyectoRol.objects.create(usuario=u, obra=cls.obra, rol=Rol.objects.get(nombre=rol))
        return u

    def crear(self, cantidades=None, inicio="2026-01-01", corte="2026-01-31", esperar_ok=True, **extra):
        self.client.force_login(self.superint)
        datos = {"tipo": "Normal", "periodo_inicio": inicio, "fecha_corte": corte, "observaciones": "", **extra}
        for concepto, cantidad in (cantidades or {self.a: "10"}).items():
            datos[f"cant_{concepto.pk}"] = cantidad
        r = self.client.post(reverse("estimacion_nueva", args=[self.obra.pk]), datos)
        if esperar_ok:
            self.assertEqual(r.status_code, 302, r.context and "form" in r.context and r.context["form"].errors)
            return Estimacion.objects.order_by("-numero_estimacion").first()
        return r

    def generadores(self, est):
        self.client.force_login(self.superint)
        archivo = SimpleUploadedFile("generadores.pdf", PDF, content_type="application/pdf")
        self.client.post(reverse("estimacion_documento_subir", args=[self.obra.pk, est.pk]),
                         {"archivo": archivo, "categoria": "Números generadores"})

    def enviar(self, est):
        self.client.force_login(self.superint)
        self.client.post(reverse("estimacion_enviar", args=[self.obra.pk, est.pk]))
        est.refresh_from_db()
        return est

    def decidir(self, usuario, est, nombre, rol, comentarios=""):
        self.client.force_login(usuario)
        datos = {"rol": rol, "estatus": reportes.estatus(nombre).pk, "comentarios": comentarios}
        self.client.post(reverse("estimacion_validar", args=[self.obra.pk, est.pk]), datos)
        est.refresh_from_db()
        return est

    def destinatarios(self):
        return sorted({d for m in mail.outbox for d in m.to})


# Captura de cantidades por concepto y validaciones del formulario.
class CapturaTests(Base):
    def test_admin_no_crea_estimaciones(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("estimaciones_lista", args=[self.obra.pk]))
        self.assertNotContains(r, "Nueva estimación")
        r = self.client.get(reverse("estimacion_nueva", args=[self.obra.pk]))
        self.assertEqual(r.status_code, 403)

    def test_calculos_al_guardar(self):
        est = self.crear({self.a: "10", self.b: "0.5"})
        self.assertEqual((est.folio, est.estatus.nombre), ("EST-001", estimaciones.BORRADOR))
        self.assertEqual(est.subtotal, Decimal("19000.00"))               # 10 × 1,000 + 0.5 × 18,000
        self.assertEqual(est.amortizacion_anticipo, Decimal("5700.00"))   # 30 %
        self.assertEqual(est.iva, Decimal("2128.00"))                     # 16 % de (19,000 − 5,700)
        self.assertEqual(est.retencion, Decimal("95.00"))                 # 0.5 %
        self.assertEqual(est.monto_neto, Decimal("15333.00"))
        self.assertEqual(est.retencion_atraso, 0)  # sin reportes aprobados no hay avance real con qué comparar

    def test_corte_antes_del_inicio_y_cantidad_invalida(self):
        r = self.crear(inicio="2026-01-20", corte="2026-01-05", esperar_ok=False)
        self.assertIn("fecha_corte", r.context["form"].errors)
        r = self.crear({self.a: "-3"}, esperar_ok=False)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Estimacion.objects.exists())

    def test_excedente_requiere_nota_firmada(self):
        r = self.crear({self.a: "120"}, esperar_ok=False)
        self.assertContains(r, "Rebasa el volumen contratado")
        tipo = CatalogoTipoNota.objects.get(nombre="Instrucción")
        nota = bitacora.crear_nota(NotaBitacora(obra=self.obra, tipo=tipo, descripcion="Se autoriza excedente"), self.superint)
        r = self.crear({self.a: "120"}, esperar_ok=False, **{f"nota_{self.a.pk}": str(nota.pk)})
        self.assertContains(r, "Rebasa el volumen contratado")  # todavía no la firman todos
        NotaBitacora.objects.filter(pk=nota.pk).update(estado_firma=bitacora.FIRMADA)
        est = self.crear({self.a: "120"}, **{f"nota_{self.a.pk}": str(nota.pk)})
        renglon = est.estimaciondetalle_set.get()
        self.assertTrue(renglon.es_excedente)
        self.assertEqual(renglon.nota_bitacora, NotaBitacora.objects.get(pk=nota.pk))

    def test_solo_una_estimacion_abierta(self):
        est = self.crear()
        r = self.client.get(reverse("estimacion_nueva", args=[self.obra.pk]))
        self.assertRedirects(r, reverse("estimacion_detalle", args=[self.obra.pk, est.pk]))

    def test_borrador_privado(self):
        est = self.crear()
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(reverse("estimacion_detalle", args=[self.obra.pk, est.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("estimaciones_lista", args=[self.obra.pk])).context["filas"], [])

    def test_documentos_por_contenido(self):
        self.assertEqual(validar(SimpleUploadedFile("hoja.xlsx", b"PK\x03\x04" + b"0" * 40)), "xlsx")
        self.assertEqual(validar(SimpleUploadedFile("plano.dwg", b"AC1032" + b"0" * 40)), "dwg")
        with self.assertRaises(Exception):
            validar(SimpleUploadedFile("virus.pdf", b"MZ\x90\x00" + b"0" * 40))


# Envío, revisión del Supervisor, validación del Residente y cambios del Administrador.
class FlujoTests(Base):
    def test_flujo_completo_con_rechazo_y_reenvio(self):
        est = self.crear()
        est = self.enviar(est)
        self.assertEqual(est.estatus.nombre, estimaciones.BORRADOR)  # faltan los números generadores
        self.generadores(est)
        mail.outbox.clear()
        est = self.enviar(est)
        self.assertEqual(est.estatus.nombre, estimaciones.PENDIENTE)
        self.assertEqual(self.destinatarios(), ["supervisor@obras.test"])
        # bloqueada mientras está en validación
        self.assertEqual(self.client.get(reverse("estimacion_editar", args=[self.obra.pk, est.pk])).status_code, 403)
        # el Residente todavía no decide; el Supervisor la rechaza (exige comentario)
        est = self.decidir(self.residente, est, reportes.APROBADO, estimaciones.ROL_RESIDENTE)
        self.assertEqual(est.estatus.nombre, estimaciones.PENDIENTE)
        est = self.decidir(self.supervisor, est, reportes.RECHAZADO, "Supervisor")
        self.assertEqual(est.estatus.nombre, estimaciones.PENDIENTE)
        est = self.decidir(self.supervisor, est, estimaciones.OBSERVACIONES, "Supervisor", "Falta el croquis.")
        self.assertEqual(est.estatus.nombre, estimaciones.PENDIENTE)  # ya no existe la opción
        mail.outbox.clear()
        est = self.decidir(self.supervisor, est, reportes.RECHAZADO, "Supervisor", "Falta el croquis.")
        self.assertEqual(est.estatus.nombre, reportes.RECHAZADO)
        self.assertEqual(self.destinatarios(), ["superint@obras.test"])
        # corrige y reenvía: las decisiones se reinician
        est = self.enviar(est)
        self.assertEqual(est.estatus.nombre, estimaciones.PENDIENTE)
        self.assertEqual(estimaciones.decisiones(est), {"Supervisor": None, "Residente": None})
        mail.outbox.clear()
        est = self.decidir(self.supervisor, est, reportes.APROBADO, "Supervisor")
        self.assertEqual(est.estatus.nombre, estimaciones.EN_REVISION)
        self.assertEqual(self.destinatarios(), ["residente@obras.test", "superint@obras.test"])
        self.client.force_login(self.residente)
        self.assertEqual(len(self.client.get(reverse("pendientes")).context["est_revisar"]), 1)
        mail.outbox.clear()
        est = self.decidir(self.residente, est, reportes.APROBADO, estimaciones.ROL_RESIDENTE)
        self.assertEqual(est.estatus.nombre, estimaciones.APROBADO)
        self.assertEqual(self.destinatarios(), ["superint@obras.test", "supervisor@obras.test"])
        # ya aprobada, se puede crear la siguiente
        self.client.force_login(self.superint)
        self.assertEqual(self.client.get(reverse("estimacion_nueva", args=[self.obra.pk])).status_code, 200)

    def test_rechazo_del_residente(self):
        est = self.crear()
        self.generadores(est)
        est = self.enviar(est)
        est = self.decidir(self.supervisor, est, reportes.APROBADO, "Supervisor")
        est = self.decidir(self.residente, est, reportes.RECHAZADO, estimaciones.ROL_RESIDENTE, "Volúmenes mal medidos.")
        self.assertEqual(est.estatus.nombre, estimaciones.RECHAZADO)
        self.assertIn("Residente", estimaciones.estado_legible(est))
        self.client.force_login(self.superint)
        self.assertEqual(self.client.get(reverse("estimacion_editar", args=[self.obra.pk, est.pk])).status_code, 200)

    def test_admin_cambia_desde_validaciones_con_motivo(self):
        est = self.crear()
        self.generadores(est)
        est = self.enviar(est)
        est = self.decidir(self.supervisor, est, reportes.APROBADO, "Supervisor")
        self.client.force_login(self.admin)
        lista = self.client.get(reverse("validaciones"), {"tipo": "estimaciones"})
        url = reverse("validacion_cambiar", args=["estimaciones", est.pk])
        self.assertContains(lista, url)
        datos = {"rol": "Supervisor", "estatus": reportes.estatus(reportes.PENDIENTE).pk}
        self.assertEqual(self.client.post(url, datos).status_code, 200)  # sin motivo
        mail.outbox.clear()
        self.client.post(url, {**datos, "comentarios": "Se aprobó sin revisar el croquis."})
        est.refresh_from_db()
        self.assertEqual(est.estatus.nombre, estimaciones.PENDIENTE)
        self.assertEqual(self.destinatarios(), ["residente@obras.test", "superint@obras.test", "supervisor@obras.test"])


# Retención por atraso y su devolución al regularizarse.
class RetencionAtrasoTests(Base):
    def diario(self, fecha, avance):
        ReporteDiario.objects.create(obra=self.obra, supervisor=self.supervisor, fecha_reporte=fecha,
                                     actividades_realizadas="x", avance_fisico_real_porcentaje=Decimal(avance),
                                     estatus=reportes.estatus(reportes.APROBADO))

    def aprobar(self, est):
        self.generadores(est)
        est = self.enviar(est)
        est = self.decidir(self.supervisor, est, reportes.APROBADO, "Supervisor")
        return self.decidir(self.residente, est, reportes.APROBADO, estimaciones.ROL_RESIDENTE)

    def test_retiene_y_devuelve(self):
        self.diario(date(2026, 1, 31), 20)  # programado 30 %, real 20 % → 10 puntos de atraso
        est = self.crear()
        self.assertEqual(est.retencion_atraso, Decimal("5000.00"))  # 5 % de 1,000,000 × 10 %
        self.assertEqual(est.dias_atraso, 10)  # el 20 % se programó para el 21 de enero
        self.assertEqual(est.monto_neto, Decimal("8120.00") - Decimal("50.00") - Decimal("5000.00"))
        self.aprobar(est)
        # en febrero el programa ya terminó (30 %) y la obra se regulariza: se devuelve lo retenido
        self.diario(date(2026, 2, 28), 30)
        siguiente = self.crear(inicio="2026-02-01", corte="2026-02-28")
        self.assertEqual((siguiente.retencion_atraso, siguiente.devolucion_retencion), (0, Decimal("5000.00")))

    def test_atraso_no_imputable_no_retiene(self):
        self.diario(date(2026, 1, 31), 20)
        r = self.crear(esperar_ok=False, atraso_no_imputable="on")
        self.assertIn("justificacion_atraso", r.context["form"].errors)
        est = self.crear(atraso_no_imputable="on", justificacion_atraso="Lluvias extraordinarias documentadas.")
        self.assertEqual(est.retencion_atraso, 0)



class AprobacionYPdfTests(Base):
    """Incremento 2: las estimaciones se aprueban sin e.firma (la e.firma solo es de la bitácora)."""

    def enviada(self):
        est = self.crear()
        self.generadores(est)
        return self.enviar(est)

    def test_aprobar_sin_efirma(self):
        est = self.enviada()
        est = self.decidir(self.supervisor, est, reportes.APROBADO, "Supervisor")
        est = self.decidir(self.residente, est, reportes.APROBADO, estimaciones.ROL_RESIDENTE)
        self.assertEqual(est.estatus.nombre, estimaciones.APROBADO)
        self.assertFalse(any(v.con_efirma for v in est.validacionestimacion_set.all()))

    def test_detalle_no_pide_pin(self):
        est = self.enviada()
        self.client.force_login(self.supervisor)
        r = self.client.get(reverse("estimacion_detalle", args=[self.obra.pk, est.pk]))
        self.assertNotContains(r, "PIN")
        self.assertNotContains(r, "necesitas tu e.firma")

    def test_rechazo(self):
        est = self.enviada()
        est = self.decidir(self.supervisor, est, reportes.RECHAZADO, "Supervisor", "Mal medido")
        self.assertEqual(est.estatus.nombre, reportes.RECHAZADO)

    def test_pdf_de_la_estimacion(self):
        est = self.enviada()
        self.decidir(self.supervisor, est, reportes.APROBADO, "Supervisor")
        self.client.force_login(self.residente)
        r = self.client.get(reverse("estimacion_pdf", args=[self.obra.pk, est.pk]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))


class PeriodoYAmortizacionTests(Base):
    """Periodo libre, sin traslapes entre normales, y amortización capturable."""

    def aprobar(self, est):
        Estimacion.objects.filter(pk=est.pk).update(estatus=reportes.estatus(estimaciones.APROBADO))

    def test_periodo_de_mas_de_un_mes(self):
        est = self.crear(inicio="2026-01-01", corte="2026-02-20")
        self.assertEqual(est.fecha_corte, date(2026, 2, 20))

    def test_normal_no_se_traslapa(self):
        self.aprobar(self.crear(inicio="2026-01-01", corte="2026-01-31"))
        r = self.crear(inicio="2026-01-15", corte="2026-02-15", esperar_ok=False)
        self.assertIn("periodo_inicio", r.context["form"].errors)
        est = self.crear(inicio="2026-02-01", corte="2026-02-28")
        self.assertEqual(est.folio, "EST-002")

    def test_extraordinaria_y_adicional_si_pueden_traslaparse(self):
        self.aprobar(self.crear(inicio="2026-01-01", corte="2026-01-31"))
        ext = self.crear(inicio="2026-01-01", corte="2026-01-31", tipo="Extraordinaria")
        self.assertEqual(ext.tipo, "Extraordinaria")
        self.aprobar(ext)
        adi = self.crear(inicio="2026-01-10", corte="2026-01-20", tipo="Adicional")
        self.assertEqual(adi.tipo, "Adicional")

    def test_amortizacion_capturada(self):
        est = self.crear({self.a: "10"}, amortizacion="2000")
        self.assertTrue(est.amortizacion_manual)
        self.assertEqual(est.amortizacion_anticipo, Decimal("2000.00"))
        self.assertEqual(est.iva, Decimal("1280.00"))  # 16 % de (10,000 − 2,000)

    def test_amortizacion_vacia_usa_el_porcentaje(self):
        est = self.crear({self.a: "10"}, amortizacion="")
        self.assertFalse(est.amortizacion_manual)
        self.assertEqual(est.amortizacion_anticipo, Decimal("3000.00"))

    def test_amortizacion_mayor_al_saldo(self):
        r = self.crear({self.a: "10"}, amortizacion="400000", esperar_ok=False)
        self.assertIn("amortizacion", r.context["form"].errors)

    def test_amortizacion_cero(self):
        est = self.crear({self.a: "10"}, amortizacion="0")
        self.assertEqual(est.amortizacion_anticipo, 0)

    def test_editar_cambia_tipo_y_amortizacion(self):
        adicional = CatalogoConcepto.objects.create(obra=self.obra, clave="AD-1", descripcion="Rampa", unidad_medida="m2",
                                                    volumen_total_contratado=100, precio_unitario=1000, tipo="Adicional")
        est = self.crear({self.a: "10"})
        self.client.post(reverse("estimacion_editar", args=[self.obra.pk, est.pk]),
                         {"tipo": "Adicional", "periodo_inicio": "2026-01-01", "fecha_corte": "2026-01-31",
                          "observaciones": "", "amortizacion": "1500", f"cant_{self.a.pk}": "10",
                          f"cant_{adicional.pk}": "10"})
        est.refresh_from_db()
        self.assertEqual((est.tipo, est.amortizacion_anticipo), ("Adicional", Decimal("1500.00")))
        # Al volverse adicional, el concepto normal se descarta y queda solo el adicional.
        self.assertEqual([d.concepto.clave for d in est.estimaciondetalle_set.all()], ["AD-1"])


class CaratulaTests(Base):
    """La estimación lleva los datos que pide el profesor: los de consulta y los calculados."""

    def test_caratula_con_acumulados_y_saldos(self):
        c = self.obra.contrato
        c.contratista_rfc, c.numero_fianza_anticipo = "ABC010203XY1", "FZ-ANT-77"
        c.save(update_fields=["contratista_rfc", "numero_fianza_anticipo"])
        est = self.crear()
        datos = estimaciones.caratula(est)
        self.assertEqual((datos["rfc"], datos["fianza_anticipo"], datos["tipo"]), ("ABC010203XY1", "FZ-ANT-77", "Normal"))
        self.assertEqual(datos["acumulado_anterior"], 0)
        self.assertEqual(datos["acumulado_actual"], est.subtotal)
        self.assertEqual(datos["saldo_por_estimar"], c.monto_total_contratado - est.subtotal)
        self.assertEqual(datos["amortizacion_actual"], est.amortizacion_anticipo)
        self.assertEqual(datos["saldo_por_amortizar"], c.monto_anticipo - est.amortizacion_anticipo)
        self.assertEqual(datos["total"], est.monto_neto)
        for k in estimaciones.conceptos_caratula(est):
            self.assertEqual(k["acumulado_actual"], k["acumulado_anterior"] + k["estimado"])
            self.assertEqual(k["saldo"], k["contratado"] - k["acumulado_actual"])

    def test_la_segunda_suma_la_primera(self):
        primera = self.crear()
        self.generadores(primera)
        primera = self.enviar(primera)
        primera = self.decidir(self.supervisor, primera, reportes.APROBADO, "Supervisor")
        primera = self.decidir(self.residente, primera, reportes.APROBADO, estimaciones.ROL_RESIDENTE)
        segunda = self.crear(inicio="2026-02-01", corte="2026-02-28")
        datos = estimaciones.caratula(segunda)
        self.assertEqual(datos["acumulado_anterior"], primera.subtotal)
        self.assertEqual(datos["amortizacion_anterior"], primera.amortizacion_anticipo)
        self.assertEqual(datos["acumulado_actual"], primera.subtotal + segunda.subtotal)

    def test_el_detalle_muestra_la_caratula(self):
        est = self.crear()
        self.client.force_login(self.superint)
        r = self.client.get(reverse("estimacion_detalle", args=[self.obra.pk, est.pk]))
        for texto in ("Carátula de la estimación", "Razón social del contratista", "Saldo por estimar",
                      "Saldo por amortizar", "Acum. anterior", "Retención SFP"):
            self.assertContains(r, texto)

    def test_rfc_del_contratista_se_valida(self):
        from obras.forms import ContratoForm
        f = ContratoForm(data={"numero_contrato": "X", "contratista": "Y", "contratista_rfc": "123",
                               "monto_total_contratado": "10", "porcentaje_anticipo": "0", "porcentaje_iva": "16",
                               "porcentaje_retencion": "0.5", "porcentaje_retencion_atraso": "5"})
        self.assertIn("contratista_rfc", f.errors)

    def test_tipos_normal_adicional_extraordinaria(self):
        r = self.crear(tipo="Ordinaria", esperar_ok=False)
        self.assertIn("tipo", r.context["form"].errors)  # «Ordinaria» ya no es una opción
        est = self.crear(tipo="Adicional")
        self.assertEqual(est.tipo, "Adicional")
