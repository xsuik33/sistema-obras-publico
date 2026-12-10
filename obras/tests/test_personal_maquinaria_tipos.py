from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from obras import estimaciones, reportes
from obras.models import (
    CatalogoConcepto, Contrato, Estimacion, EstimacionDetalle, Maquinaria, Obra, Personal, ProgramaObra, ReporteDiario,
    Rol, Usuario, UsuarioProyectoRol,
)


# Pruebas del tercer incremento (pedido de Leonardo):
# catálogos de personal y maquinaria de la institución, su registro en los reportes diarios
# y tipo de concepto para que cada estimación lleve solo conceptos de su mismo tipo.
@override_settings(ADMIN_EMAILS=["admin@obras.test"], SITE_URL="")
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.obra = Obra.objects.create(nombre="ESCOM", fecha_inicio_oficial=date(2026, 1, 1))
        ProgramaObra.objects.create(obra=cls.obra, fecha=date(2026, 1, 31), avance_programado_porcentaje=30)
        cls.contrato = Contrato.objects.create(
            obra=cls.obra, numero_contrato="C001", contratista="Arale", monto_total_contratado=Decimal("1000000"),
            porcentaje_anticipo=15, porcentaje_retencion=Decimal("0.5"), porcentaje_iva=16, fecha_inicio=date(2026, 1, 1))
        cls.normal = cls._concepto("1", "Normal")
        cls.adicional = cls._concepto("AD-1", "Adicional")
        cls.extra = cls._concepto("EX-1", "Extraordinaria")
        cls.superint = cls._usuario("superint", reportes.ROL_SUPERINTENDENTE)
        cls.supervisor = cls._usuario("supervisor", "Supervisor")
        cls.residente = cls._usuario("residente", reportes.ROL_RESIDENTE)
        cls.admin = cls._usuario("admin", "Administrador")

    @classmethod
    def _concepto(cls, clave, tipo):
        return CatalogoConcepto.objects.create(obra=cls.obra, clave=clave, descripcion=f"Concepto {clave}",
                                               unidad_medida="m2", volumen_total_contratado=100,
                                               precio_unitario=1000, tipo=tipo)

    @classmethod
    def _usuario(cls, nombre, rol):
        u = Usuario.objects.create_user(f"{nombre}@obras.test", "Clave-segura-123", nombre=nombre.title(), apellidos="Prueba")
        UsuarioProyectoRol.objects.create(usuario=u, obra=cls.obra, rol=Rol.objects.get(nombre=rol))
        return u


# Cada estimación usa solo conceptos de su mismo tipo.
class TipoDeConceptoTests(Base):
    def crear(self, tipo, cantidades):
        self.client.force_login(self.superint)
        datos = {"tipo": tipo, "periodo_inicio": "2026-01-01", "fecha_corte": "2026-01-31", "observaciones": ""}
        datos.update({f"cant_{c.pk}": v for c, v in cantidades.items()})
        r = self.client.post(reverse("estimacion_nueva", args=[self.obra.pk]), datos)
        self.assertEqual(r.status_code, 302)
        return Estimacion.objects.order_by("-numero_estimacion").first()

    def claves(self, est):
        return sorted(d.concepto.clave for d in est.estimaciondetalle_set.all())

    def test_normal_solo_lleva_conceptos_del_contrato(self):
        est = self.crear("Normal", {self.normal: "5", self.adicional: "5", self.extra: "5"})
        self.assertEqual(self.claves(est), ["1"])
        self.assertEqual(est.subtotal, Decimal("5000.00"))

    def test_adicional_solo_lleva_adicionales(self):
        est = self.crear("Adicional", {self.normal: "5", self.adicional: "3", self.extra: "5"})
        self.assertEqual(self.claves(est), ["AD-1"])

    def test_extraordinaria_solo_lleva_extraordinarios(self):
        est = self.crear("Extraordinaria", {self.normal: "5", self.adicional: "3", self.extra: "2"})
        self.assertEqual(self.claves(est), ["EX-1"])

    def test_formulario_marca_el_tipo_de_cada_fila(self):
        self.client.force_login(self.superint)
        r = self.client.get(reverse("estimacion_nueva", args=[self.obra.pk]))
        for tipo in ("Normal", "Adicional", "Extraordinaria"):
            self.assertContains(r, f'data-tipo="{tipo}"')

    def test_no_se_envia_con_un_concepto_de_otro_tipo(self):
        est = self.crear("Normal", {self.normal: "5"})
        EstimacionDetalle.objects.create(estimacion=est, concepto=self.adicional, cantidad_ejecutada=1)
        motivos = estimaciones.faltantes_para_enviar(est)
        self.assertTrue(any("AD-1" in m and "mismo tipo" in m for m in motivos))

    def test_catalogo_muestra_el_tipo(self):
        self.client.force_login(self.residente)
        r = self.client.get(reverse("catalogo_ver", args=[self.obra.pk]))
        self.assertContains(r, "Adicional")
        self.assertContains(r, "Extraordinario")


# Agregar adicionales y extraordinarios cuando el catálogo ya está en uso.
class ConceptoExtraTests(Base):
    def datos(self, **extra):
        return {"clave": "AD-2", "capitulo": "", "descripcion": "Barandal", "unidad_medida": "m",
                "volumen_total_contratado": "20", "precio_unitario": "500", "tipo": "Adicional", **extra}

    def poner_en_uso(self):
        self.client.force_login(self.superint)
        self.client.post(reverse("estimacion_nueva", args=[self.obra.pk]),
                         {"tipo": "Normal", "periodo_inicio": "2026-01-01", "fecha_corte": "2026-01-31",
                          "observaciones": "", f"cant_{self.normal.pk}": "1"})

    def test_con_catalogo_en_uso_se_agregan_adicionales(self):
        self.poner_en_uso()
        r = self.client.get(reverse("catalogo_ver", args=[self.obra.pk]))
        self.assertContains(r, reverse("concepto_extra_nuevo", args=[self.obra.pk]))
        r = self.client.post(reverse("concepto_extra_nuevo", args=[self.obra.pk]), self.datos())
        self.assertEqual(r.status_code, 302)
        self.assertEqual(CatalogoConcepto.objects.get(obra=self.obra, clave="AD-2").tipo, "Adicional")

    def test_no_permite_agregar_conceptos_normales(self):
        self.client.force_login(self.superint)
        r = self.client.post(reverse("concepto_extra_nuevo", args=[self.obra.pk]), self.datos(tipo="Normal"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(CatalogoConcepto.objects.filter(clave="AD-2").exists())

    def test_no_repite_clave(self):
        self.client.force_login(self.superint)
        r = self.client.post(reverse("concepto_extra_nuevo", args=[self.obra.pk]), self.datos(clave="ad-1"))
        self.assertContains(r, "ya existe")

    def test_supervisor_no_agrega_conceptos(self):
        self.client.force_login(self.supervisor)
        r = self.client.post(reverse("concepto_extra_nuevo", args=[self.obra.pk]), self.datos())
        self.assertEqual(r.status_code, 403)
        self.assertFalse(CatalogoConcepto.objects.filter(clave="AD-2").exists())

    def test_editor_guarda_el_tipo(self):
        self.client.force_login(self.superint)
        conceptos = [self.normal, self.adicional, self.extra]
        datos = {"form-TOTAL_FORMS": "3", "form-INITIAL_FORMS": "3", "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000"}
        for i, c in enumerate(conceptos):
            datos.update({f"form-{i}-id": c.pk, f"form-{i}-clave": c.clave, f"form-{i}-capitulo": "",
                          f"form-{i}-descripcion": c.descripcion, f"form-{i}-unidad_medida": "m2",
                          f"form-{i}-volumen_total_contratado": "100", f"form-{i}-precio_unitario": "1000",
                          f"form-{i}-tipo": c.tipo})
        datos["form-0-tipo"] = "Adicional"
        self.client.post(reverse("catalogo_editar", args=[self.obra.pk]), datos)
        self.normal.refresh_from_db()
        self.assertEqual(self.normal.tipo, "Adicional")


# Catálogos de personal y maquinaria (solo Administrador).
class CatalogosInstitucionTests(Base):
    def test_admin_registra_personal_y_maquinaria(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("catalogo_inst_nuevo", args=["personal"]),
                             {"nombre": "  Juan López ", "categoria": "Albañil", "area": "Obras", "activo": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Personal.objects.get().nombre, "Juan López")
        self.client.post(reverse("catalogo_inst_nuevo", args=["maquinaria"]),
                         {"descripcion": "Revolvedora", "numero_economico": "RV-01", "marca_modelo": "", "activo": "on"})
        self.assertEqual(Maquinaria.objects.get().numero_economico, "RV-01")
        r = self.client.get(reverse("catalogo_inst_lista", args=["maquinaria"]))
        self.assertContains(r, "Revolvedora")

    def test_editar_y_dar_de_baja(self):
        p = Personal.objects.create(nombre="Ana", categoria="Fierrera")
        self.client.force_login(self.admin)
        self.client.post(reverse("catalogo_inst_editar", args=["personal", p.pk]),
                         {"nombre": "Ana Ruiz", "categoria": "Fierrera", "area": ""})
        p.refresh_from_db()
        self.assertEqual((p.nombre, p.activo), ("Ana Ruiz", False))

    def test_numero_economico_no_se_repite(self):
        Maquinaria.objects.create(descripcion="Revolvedora", numero_economico="RV-01")
        self.client.force_login(self.admin)
        r = self.client.post(reverse("catalogo_inst_nuevo", args=["maquinaria"]),
                             {"descripcion": "Otra", "numero_economico": "RV-01", "activo": "on"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Maquinaria.objects.count(), 1)

    def test_numero_economico_vacio_se_permite_varias_veces(self):
        self.client.force_login(self.admin)
        for d in ("Pala", "Carretilla"):
            self.client.post(reverse("catalogo_inst_nuevo", args=["maquinaria"]),
                             {"descripcion": d, "numero_economico": " ", "activo": "on"})
        self.assertEqual(Maquinaria.objects.filter(numero_economico__isnull=True).count(), 2)

    def test_otros_roles_no_entran(self):
        for u in (self.supervisor, self.superint, self.residente):
            self.client.force_login(u)
            r = self.client.get(reverse("catalogo_inst_lista", args=["personal"]))
            self.assertIn(r.status_code, (302, 403))
            r = self.client.post(reverse("catalogo_inst_nuevo", args=["personal"]), {"nombre": "X", "categoria": "Y"})
            self.assertIn(r.status_code, (302, 403))
        self.assertFalse(Personal.objects.exists())

    def test_catalogo_desconocido(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("catalogo_inst_lista", args=["usuarios"])).status_code, 404)

    def test_sin_sesion_pide_login(self):
        r = self.client.get(reverse("catalogo_inst_lista", args=["personal"]))
        self.assertEqual(r.status_code, 302)


# Personal y maquinaria en el reporte diario, su detalle y su PDF.
class ReporteConPersonalTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.juan = Personal.objects.create(nombre="Juan López", categoria="Albañil")
        cls.baja = Personal.objects.create(nombre="Pedro Baja", categoria="Peón", activo=False)
        cls.revolvedora = Maquinaria.objects.create(descripcion="Revolvedora", numero_economico="RV-01")

    def nuevo(self, **extra):
        self.client.force_login(self.supervisor)
        datos = {"fecha_reporte": "2026-01-21", "jornada_inicio": "08:00", "jornada_fin": "17:00", "clima": "Soleado",
                 "temperatura_c": "24", "actividades_realizadas": "Colado de losa del eje 3",
                 "avance_fisico_real_porcentaje": "21", "accion": "borrador", **extra}
        return self.client.post(reverse("reporte_nuevo", args=[self.obra.pk]), datos)

    def test_guarda_personal_y_maquinaria(self):
        r = self.nuevo(personal=[self.juan.pk], maquinaria=[self.revolvedora.pk])
        self.assertEqual(r.status_code, 302)
        rep = ReporteDiario.objects.get()
        self.assertEqual(list(rep.personal.all()), [self.juan])
        self.assertEqual(list(rep.maquinaria.all()), [self.revolvedora])
        r = self.client.get(reverse("reporte_detalle", args=[self.obra.pk, rep.pk]))
        self.assertContains(r, "Juan López")
        self.assertContains(r, "RV-01")

    def test_aparece_en_el_pdf(self):
        self.nuevo(personal=[self.juan.pk], maquinaria=[self.revolvedora.pk])
        r = self.client.get(reverse("reporte_pdf", args=[self.obra.pk, ReporteDiario.objects.get().pk]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_es_opcional(self):
        self.assertEqual(self.nuevo().status_code, 302)
        r = self.client.get(reverse("reporte_detalle", args=[self.obra.pk, ReporteDiario.objects.get().pk]))
        self.assertContains(r, "No se registró personal ni maquinaria")

    def test_personal_de_baja_no_se_ofrece(self):
        self.client.force_login(self.supervisor)
        r = self.client.get(reverse("reporte_nuevo", args=[self.obra.pk]))
        self.assertContains(r, "Juan López")
        self.assertNotContains(r, "Pedro Baja")
        r = self.nuevo(personal=[self.baja.pk])
        self.assertEqual(r.status_code, 200)
        self.assertFalse(ReporteDiario.objects.exists())

    def test_al_editar_conserva_al_que_se_dio_de_baja(self):
        self.nuevo(personal=[self.juan.pk])
        rep = ReporteDiario.objects.get()
        Personal.objects.filter(pk=self.juan.pk).update(activo=False)
        r = self.client.get(reverse("reporte_editar", args=[self.obra.pk, rep.pk]))
        self.assertContains(r, "Juan López")

    def test_no_se_borra_personal_usado(self):
        from django.db.models import ProtectedError
        self.nuevo(personal=[self.juan.pk])
        with self.assertRaises(ProtectedError):
            self.juan.delete()

    def test_borrar_reporte_borra_sus_registros(self):
        from obras.models import ReporteDiarioPersonal
        self.nuevo(personal=[self.juan.pk])
        ReporteDiario.objects.all().delete()
        self.assertFalse(ReporteDiarioPersonal.objects.exists())
        self.assertTrue(Personal.objects.filter(pk=self.juan.pk).exists())
