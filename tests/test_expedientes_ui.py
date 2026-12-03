"""Regresión de interfaz: análisis manual sin aviso ni casilla adicional."""
from pathlib import Path
import unittest

from services.contract_v2 import CONTRACT_SCHEMA_V2
from services.document_classifier import PDF_MIME, code_from_filename


class AnalysisInterfaceTests(unittest.TestCase):
    def test_no_confirmation_warning_in_expedientes(self):
        source = (
            Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("Antes de usar expedientes reales verifica", source)
        self.assertNotIn("Confirmo que tengo autorización para enviar estos PDF", source)
        self.assertNotIn("ex_approved_", source)
        self.assertIn('key="ex_analyze"', source)
        self.assertIn('disabled=disabled', source)

    def test_contrato_routing_uses_existing_v2_and_cache(self):
        source = (
            Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        ).read_text(encoding="utf-8")
        self.assertEqual(code_from_filename("CONTRATO.pdf", PDF_MIME), "CONTRATO")
        self.assertEqual(CONTRACT_SCHEMA_V2, "contrato-v2")
        self.assertIn('"CONTRATO": CONTRACT_SCHEMA_V2', source)
        self.assertIn('"CATALOGO": CATALOGO_SCHEMA_VERSION', source)
        self.assertIn("result = import_or_reuse_catalogo(", source)
        self.assertIn('if code == "CONTRATO":', source)
        self.assertIn("result = extract_or_reuse_v2(", source)
        self.assertIn("CONTRATO-v2 (16 campos)", source)
        self.assertIn("if pending_attempt:", source)
        self.assertIn('needs_sync += 1', source)
        self.assertIn("Pulsa Actualizar Google Drive", source)
        self.assertNotIn(
            'pending_attempt or states[doc.id].label in ("Parcial", "Revisar error")', source
        )

    def test_contract_aliases_route_to_identical_v2_extractor_and_prompt(self):
        from services.contract_prompt import PROMPT_VERSION
        source = (
            Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        ).read_text(encoding="utf-8")
        for alias in ("CNT_DIR_CNT.pdf", "CNT_LSI_CNT.pdf", "CNT_LPU_CNT.pdf"):
            with self.subTest(alias=alias):
                code = code_from_filename(alias, PDF_MIME)
                self.assertEqual(code, "CONTRATO")
        # No hay bifurcaciones por modalidad de adjudicación. Todos llegan
        # a extract_or_reuse_v2 y usan el prompt versionado ya existente.
        self.assertIn('elif code == "CONTRATO":', source)
        self.assertIn("result = extract_or_reuse_v2(", source)
        self.assertIn('from services.contract_prompt import PROMPT_VERSION', source)
        self.assertTrue(PROMPT_VERSION.startswith("contrato-prompt-"))
        self.assertNotIn('elif code == "CNT_ADJ_CNT":', source)
        self.assertNotIn('elif code == "CNT_DIR_CNT":', source)
        self.assertNotIn('elif code == "CNT_LSI_CNT":', source)
        self.assertNotIn('elif code == "CNT_LPU_CNT":', source)

    def test_work_counter_shows_exact_visible_table_rows(self):
        source = (
            Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        ).read_text(encoding="utf-8")
        # Usa exactamente la misma lista de obras que el dataframe y
        # respeta el grupo de Drive ya aplicado al inventario.
        self.assertIn('st.metric("Total de obras en la lista", len(work_list))', source)
        self.assertIn('if work.name.strip().casefold() != "recursos"', source)
        self.assertIn('inventory = selected_inventory(inventory, catalog, selection)', source)
        self.assertLess(
            source.index('st.markdown("### Obras disponibles")'),
            source.index('st.metric("Total de obras en la lista", len(work_list))'),
        )
        self.assertLess(
            source.index('st.metric("Total de obras en la lista", len(work_list))'),
            source.index(
                'st.dataframe(\n            pd.DataFrame([',
                source.index('st.metric("Total de obras en la lista", len(work_list))'),
            ),
        )

    def test_contract_analysis_filter_is_just_below_work_counter(self):
        source = (
            Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        ).read_text(encoding="utf-8")
        counter = source.index(
            'st.metric("Total de obras en la lista", len(work_list))'
        )
        selector = source.index(
            '"Filtrar obras por análisis del contrato"', counter,
        )
        table = source.index(
            'st.dataframe(\n            pd.DataFrame([', selector,
        )
        self.assertLess(counter, selector)
        self.assertLess(selector, table)
        self.assertIn('key="ex_contract_list_filter"', source)
        self.assertIn("visible_contract_work_ids(", source)
        self.assertIn('work_statuses_for_code(', source)
        self.assertIn('"Contrato": contract_status_label(', source)
        self.assertIn('f"Mostrando {len(work_list)} de {len(all_works)} obras', source)
        self.assertIn('on_select=lambda: _select_folder_from_work_table(table_key, work_ids)', source)
        self.assertIn('"Contrato (CONTRATO / CNT_DIR_CNT / CNT_LSI_CNT / CNT_LPU_CNT)"', source)
        self.assertNotIn("CNT_ADJ_CNT", source)

    def test_results_are_scoped_to_current_work_folder(self):
        source = (
            Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        ).read_text(encoding="utf-8")
        self.assertIn('st.session_state["ex_last_run_obra_id"] = obra.id', source)
        self.assertIn('st.session_state.get("ex_last_run_obra_id") == obra.id', source)
        self.assertIn('st.session_state.pop("ex_last_run", None)', source)
        self.assertIn("No hay documentos pendientes para procesar", source)

    def test_analysis_remains_manual(self):
        source = (
            Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        ).read_text(encoding="utf-8")
        self.assertIn('if st.button(\n        button_label,', source)
        self.assertIn('f"Importar {len(batch)} catálogo(s) sin IA"', source)
        self.assertIn('st.session_state["ex_last_run"] = _analyze(', source)


if __name__ == "__main__":
    unittest.main()
