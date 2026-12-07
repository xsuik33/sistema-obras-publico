"""Incremento 3: PDF del expediente de la obra (CU-12)."""
from datetime import date
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from obras import consulta
from obras.models import Contrato, Documento
from obras.tests.test_estimaciones import Base, PDF


class ExpedientePdfTests(Base):
    def pdf(self, usuario):
        self.client.force_login(usuario)
        return self.client.get(reverse("expediente_pdf", args=[self.obra.pk]))

    def test_descarga_con_todo(self):
        est = self.crear({self.a: "10"})
        self.generadores(est)
        self.enviar(est)
        r = self.pdf(self.residente)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_obra_sin_contrato_ni_datos(self):
        Contrato.objects.filter(obra=self.obra).delete()
        self.assertTrue(self.pdf(self.supervisor).content.startswith(b"%PDF"))

    def test_respeta_lo_que_cada_quien_ve(self):
        self.crear({self.a: "10"})  # borrador del Superintendente
        with mock.patch("obras.views.pdf.expediente_pdf", return_value=b"%PDF") as generar:
            self.pdf(self.supervisor)
        self.assertEqual(generar.call_args.args[4]["estimaciones"]["datos"]["lista"], [])
        with mock.patch("obras.views.pdf.expediente_pdf", return_value=b"%PDF") as generar:
            self.pdf(self.superint)
        self.assertEqual(len(generar.call_args.args[4]["estimaciones"]["datos"]["lista"]), 1)

    def test_seccion_que_falla_no_tumba_el_pdf(self):
        with mock.patch.dict(consulta.SECCIONES, {"documentos": mock.Mock(side_effect=RuntimeError("caída"))}):
            r = self.pdf(self.residente)
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_boton_en_la_obra_y_consulta_lo_descarga(self):
        self.client.force_login(self.supervisor)
        r = self.client.get(reverse("obra_detalle", args=[self.obra.pk]))
        self.assertContains(r, reverse("expediente_pdf", args=[self.obra.pk]))

    def test_sin_acceso_a_la_obra(self):
        from obras.models import Usuario
        ajeno = Usuario.objects.create_user("ajeno@obras.test", "Clave-segura-123", nombre="Ajeno", apellidos="X")
        self.assertIn(self.pdf(ajeno).status_code, (403, 404))
