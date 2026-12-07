"""Diagnóstico de sincronización sin filtrar credenciales o mensajes API."""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

from services.drive_service import DriveConnectionError, DriveConfigurationError
from services.refresh_diagnostics import RefreshStageError, safe_refresh_message
from services.sync_engine import SchemaMismatch


ROOT = Path(__file__).resolve().parents[1]


class RefreshDiagnosticsTests(unittest.TestCase):
    def test_drive_failure_is_reported_in_correct_stage(self):
        for exception in (
            DriveConnectionError("La carpeta raíz no existe o no es válida."),
            DriveConfigurationError("La cuenta de Google Drive no está configurada."),
        ):
            with self.subTest(exception=type(exception).__name__):
                error = RefreshStageError("exploración de Google Drive", exception)
                self.assertIn("exploración de Google Drive", str(error))
                self.assertEqual(error.cause_type, type(exception).__name__)
                self.assertIsNone(error.http_status)

    def test_schema_mismatch_is_not_mislabeled_as_permissions(self):
        error = RefreshStageError(
            "sincronización de Google Sheets",
            SchemaMismatch("Los encabezados de la pestaña Documentos no corresponden."),
        )
        self.assertIn("encabezados", str(error))
        self.assertIn("Google Sheets", str(error))
        self.assertNotIn("permisos sobre la carpeta", str(error))

    def test_http_statuses_have_actionable_messages(self):
        expected = {
            400: "rangos",
            401: "credenciales",
            403: "permisos o límites",
            404: "ID de carpeta/hoja",
            429: "límite de solicitudes",
            500: "error temporal",
            503: "error temporal",
        }
        for code, fragment in expected.items():
            with self.subTest(status=code):
                error = Exception("SECRET_API_KEY_12345")
                error.resp = SimpleNamespace(status=code)
                message = safe_refresh_message(
                    "sincronización de Google Sheets", error,
                )
                self.assertIn(str(code), message)
                self.assertIn(fragment, message)
                self.assertNotIn("SECRET_API_KEY_12345", message)

    def test_unexpected_exception_shows_stage_and_type_not_private_detail(self):
        bad = RuntimeError("private_key=do_not_display user@example.com")
        message = safe_refresh_message(
            "lectura de los estados guardados en Google Sheets", bad,
        )
        self.assertIn("RuntimeError", message)
        self.assertIn("estados guardados", message)
        self.assertNotIn("do_not_display", message)
        self.assertNotIn("user@example.com", message)

    def test_unexpected_http_code_and_invalid_status(self):
        problem = RuntimeError("hidden")
        problem.resp = SimpleNamespace(status="418")
        self.assertIn("HTTP 418", str(RefreshStageError("Drive", problem)))
        problem.resp = SimpleNamespace(status="no-numérico")
        self.assertIsNone(RefreshStageError("Drive", problem).http_status)
        self.assertIn("RuntimeError", str(RefreshStageError("Drive", problem)))

    def test_refresh_preserves_inventory_and_reports_stage_on_error(self):
        source = (ROOT / "ui" / "expedientes.py").read_text("utf-8")
        tree = ast.parse(source)
        self.assertIn("def _raise_refresh_error(stage: str, exc: Exception)", source)
        for phase in (
            "exploración de Google Drive",
            "sincronización de Google Sheets",
            "lectura de los estados guardados en Google Sheets",
        ):
            self.assertIn(phase, source)
        self.assertIn(
            "except (InventoryProtectionError, RefreshStageError) as exc:", source,
        )
        # Protección de resultados antes de guardar datos del inventario
        self.assertIn("protect_existing=True", source)
        self.assertLess(
            source.index("tables = load_status_tables(sheets"),
            source.index('st.session_state["ex_inventory"] = inventory'),
        )
        self.assertIn('st.session_state["ex_sync_error"] = str(exc)', source)


if __name__ == "__main__":
    unittest.main()
