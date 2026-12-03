"""Planificación multicarpeta: pruebas sin descargar PDFs ni llamar Gemini."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import ast
import unittest

from services.analysis_catalog import FileStatus
from services.bulk_analysis import (
    BulkItem, plan_bulk_analysis, pending_work_ids_for_code,
    work_statuses_for_code, visible_work_ids, BULK_VISIBILITY_OPTIONS,
    WorkAnalysisStatus, visible_contract_work_ids, contract_status_label,
    CONTRACT_LIST_FILTERS, BULK_CODES,
)
from services.drive_service import DocumentRecord, DriveInventory, WorkRecord
from services.document_classifier import PDF_MIME


def _pdf(work_id: str, code: str, *, suffix: str = "") -> DocumentRecord:
    return DocumentRecord(
        id=f"{work_id}-{code}{suffix}",name=f"{code}.pdf",
        mime_type=PDF_MIME,parent_id=work_id,
        md5_checksum=f"md5-{work_id}-{code}{suffix}",size_bytes=4000,
    )


def _fixture():
    work1 = WorkRecord(
        id="folder0000001",name="009_Parque",
        pdfs=(_pdf("folder0000001","CONTRATO"),_pdf("folder0000001","PUC")),
    )
    work2 = WorkRecord(
        id="folder0000002",name="010_Rehabilitación",
        pdfs=(_pdf("folder0000002","CONTRATO"),_pdf("folder0000002","PUC")),
    )
    work3 = WorkRecord(id="folder0000003",name="011_Sin PDFs")
    inv=DriveInventory("root00000000","Expedientes",(work1,work2,work3),"2026-11-20")
    docs=[doc for work in inv.works for doc in work.pdfs]
    rows=[]
    for work in inv.works:
        for doc in work.pdfs:
            rows.append({
                "documento_id":doc.id,"obra_id":work.id,"activo":"SI",
                "md5_checksum":doc.md5_checksum,
                "tipo_documental":doc.name.split(".")[0],
                "resultado_id":"","estado_procesamiento":"Pendiente",
            })
    tables={"Documentos":rows,"Extracciones":[],"DatosContrato":[]}
    states={doc.id:FileStatus(doc.id,"Pendiente","Sin análisis","documental")
            for doc in docs}
    return inv,tables,states


class BulkPlannerTests(unittest.TestCase):
    def test_all_folders_both_document_types(self):
        inv,tables,states=_fixture()
        p=plan_bulk_analysis(inv,tables,states,[w.id for w in inv.works],BULK_CODES)
        self.assertEqual(p.folders,3)
        self.assertEqual(p.ready,4)
        self.assertEqual(p.count("No encontrado"),2)
        self.assertEqual(
            [(item.work.name,item.code) for item in p.pending],
            [("009_Parque","CONTRATO"),("009_Parque","PUC"),
             ("010_Rehabilitación","CONTRATO"),("010_Rehabilitación","PUC")],
        )

    def test_contract_list_filter_shows_analyzed_and_missing_separately(self):
        sample = (
            WorkAnalysisStatus("w1", "Obra 1", "CNT_DIR_CNT.pdf", "Ya analizado", ""),
            WorkAnalysisStatus("w2", "Obra 2", "CNT_LPU_CNT.pdf", "Pendiente", ""),
            WorkAnalysisStatus("w3", "Obra 3", "—", "No encontrado", ""),
            WorkAnalysisStatus("w4", "Obra 4", "CNT_LSI_CNT.pdf", "Bloqueado", ""),
            WorkAnalysisStatus("w5", "Obra 5", "CNT_DIR_CNT.pdf", "Desactualizado", ""),
            WorkAnalysisStatus("w6", "Obra 6", "CONTRATO.pdf", "Ambiguo", ""),
        )
        self.assertEqual(CONTRACT_LIST_FILTERS, (
            "Todas las obras", "Contrato analizado", "Contrato sin analizar",
            "Sin contrato reconocido", "Requiere atención",
        ))
        expected = {
            "Todas las obras": ("w1", "w2", "w3", "w4", "w5", "w6"),
            "Contrato analizado": ("w1",),
            "Contrato sin analizar": ("w2", "w3", "w4", "w5", "w6"),
            "Sin contrato reconocido": ("w3",),
            "Requiere atención": ("w4", "w5", "w6"),
        }
        for choice, work_ids in expected.items():
            with self.subTest(choice=choice):
                self.assertEqual(
                    visible_contract_work_ids(sample, choice), work_ids,
                )
        self.assertEqual(contract_status_label("Ya analizado"), "Analizado")
        self.assertEqual(
            contract_status_label("No encontrado"), "Sin contrato reconocido",
        )
        with self.assertRaises(ValueError):
            visible_contract_work_ids(sample, "No existe")

    def test_contract_list_filter_uses_saved_v2_extraction_not_folder_state(self):
        inv, tables, states = _fixture()
        ids = [w.id for w in inv.works]
        doc = inv.works[0].pdfs[0]
        row = next(r for r in tables["Documentos"] if r["documento_id"] == doc.id)
        row["resultado_id"] = "v2-result-1"
        tables["Extracciones"].append({
            "cache_key": "v2-result-1",
            "version_esquema": "contrato-v2",
            "estado": "COMPLETADO",
            "resultado_json": '{"campos":[]}',
            "documento_id": doc.id, "obra_id": inv.works[0].id,
        })
        states[doc.id] = FileStatus(
            doc.id, "Analizado", "Extracción guardada", "contrato",
            "v2-result-1",
        )
        diagnostics = work_statuses_for_code(inv, tables, states, ids)
        self.assertEqual(
            visible_contract_work_ids(diagnostics, "Contrato analizado"),
            (ids[0],),
        )
        self.assertEqual(
            visible_contract_work_ids(diagnostics, "Contrato sin analizar"),
            (ids[1], ids[2]),
        )
        self.assertEqual(row["resultado_id"], "v2-result-1")

    def test_pending_view_shows_missing_contracts_and_incidences(self):
        inv, tables, states = _fixture()
        ids = [work.id for work in inv.works]
        diagnostic = work_statuses_for_code(inv, tables, states, ids)
        self.assertEqual(
            [item.status for item in diagnostic],
            ["Pendiente", "Pendiente", "No encontrado"],
        )
        ready = pending_work_ids_for_code(inv, tables, states, ids)
        self.assertEqual(
            visible_work_ids(
                diagnostic, ready,
                "Sin análisis completo (incluye incidencias)",
            ),
            tuple(ids),
        )
        self.assertEqual(
            visible_work_ids(diagnostic, ready, "Listas para analizar"),
            tuple(ids[:2]),
        )
        self.assertEqual(
            visible_work_ids(diagnostic, ready, "Todas las obras"),
            tuple(ids),
        )

    def test_diagnostic_displays_blocked_and_completed_without_reprocessing(self):
        inv, tables, states = _fixture()
        ids = [work.id for work in inv.works]
        first = inv.works[0].pdfs[0]
        row = next(r for r in tables["Documentos"] if r["documento_id"] == first.id)
        row["resultado_id"] = "previous-contract-cache"
        tables["Extracciones"].append({
            "cache_key": "previous-contract-cache",
            "version_esquema": "contrato-v2",
            "estado": "COMPLETADO",
            "resultado_json": '{"campos":[]}',
            "documento_id": first.id,
            "obra_id": inv.works[0].id,
        })
        states[first.id] = FileStatus(
            first.id, "Analizado", "Extracción existente", "contrato",
            "previous-contract-cache",
        )
        second = inv.works[1]
        damaged = replace(second.pdfs[0], md5_checksum="")
        modified = replace(inv, works=(
            inv.works[0],
            replace(second, pdfs=(damaged, *second.pdfs[1:])),
            inv.works[2],
        ))
        diagnostic = work_statuses_for_code(modified, tables, states, ids)
        self.assertEqual(
            [item.status for item in diagnostic],
            ["Ya analizado", "Bloqueado", "No encontrado"],
        )
        self.assertIn("MD5", diagnostic[1].detail)
        ready = pending_work_ids_for_code(modified, tables, states, ids)
        self.assertFalse(ready)
        self.assertEqual(
            visible_work_ids(
                diagnostic, ready,
                "Sin análisis completo (incluye incidencias)",
            ),
            (ids[1], ids[2]),
        )
        self.assertEqual(
            visible_work_ids(diagnostic, ready, "Listas para analizar"), (),
        )
        self.assertEqual(
            visible_work_ids(diagnostic, ready, "Todas las obras"),
            tuple(ids),
        )
        self.assertEqual(row["resultado_id"], "previous-contract-cache")
        self.assertEqual(tables["Extracciones"][0]["estado"], "COMPLETADO")

    def test_all_150_works_can_be_viewed_even_if_none_are_ready(self):
        source, tables, states = _fixture()
        works = tuple(
            WorkRecord(id=f"work{i:08d}", name=f"Obra_{i:03d}")
            for i in range(150)
        )
        inv = replace(source, works=works)
        ids = [w.id for w in works]
        diagnostic = work_statuses_for_code(inv, tables, states, ids)
        self.assertEqual(len(diagnostic), 150)
        self.assertTrue(all(item.status == "No encontrado" for item in diagnostic))
        self.assertEqual(len(visible_work_ids(
            diagnostic, (), "Todas las obras",
        )), 150)
        self.assertEqual(len(visible_work_ids(
            diagnostic, (), "Sin análisis completo (incluye incidencias)",
        )), 150)
        self.assertEqual(len(visible_work_ids(
            diagnostic, (), "Listas para analizar",
        )), 0)
        with self.assertRaises(ValueError):
            visible_work_ids(diagnostic, (), "vista inválida")

    def test_diagnostic_filters_by_group_selected_inventory(self):
        inv, tables, states = _fixture()
        # La vista global de grupo ya pasa solo las obras autorizadas;
        # el diagnóstico no debe incorporar obras fuera de esa selección.
        restricted = replace(inv, works=(inv.works[1],))
        ids = [restricted.works[0].id]
        diagnostic = work_statuses_for_code(restricted, tables, states, ids)
        self.assertEqual(tuple(item.work_id for item in diagnostic), tuple(ids))
        self.assertEqual(
            visible_work_ids(diagnostic, ids, "Todas las obras"),
            tuple(ids),
        )

    def test_visibility_options_match_available_modes(self):
        self.assertEqual(BULK_VISIBILITY_OPTIONS, (
            "Sin análisis completo (incluye incidencias)",
            "Listas para analizar",
            "Todas las obras",
        ))

    def test_only_folders_with_pending_contracts_appear_in_selector(self):
        inv, tables, states = _fixture()
        all_ids = [work.id for work in inv.works]
        self.assertEqual(
            pending_work_ids_for_code(
                inv, tables, states, all_ids, "CONTRATO",
            ), (all_ids[0], all_ids[1]),
        )
        # Guardar una extracción completa del primer contrato en Sheets:
        # debe desaparecer de la lista, no perder su resultado.
        doc = inv.works[0].pdfs[0]
        row = next(r for r in tables["Documentos"] if r["documento_id"] == doc.id)
        row["resultado_id"] = "saved-contract-1"
        tables["Extracciones"].append({
            "cache_key": "saved-contract-1",
            "version_esquema": "contrato-v2",
            "estado": "COMPLETADO",
            "resultado_json": '{"campos":[]}',
            "documento_id": doc.id,
            "obra_id": inv.works[0].id,
        })
        states[doc.id] = FileStatus(
            doc.id, "Analizado", "Extracción guardada", "contrato",
            "saved-contract-1",
        )
        self.assertEqual(
            pending_work_ids_for_code(inv, tables, states, all_ids),
            (all_ids[1],),
        )
        self.assertEqual(row["resultado_id"], "saved-contract-1")
        self.assertEqual(
            pending_work_ids_for_code(
                inv, tables, states, all_ids, "PUC",
            ), (all_ids[0], all_ids[1]),
        )

    def test_selector_excludes_blocked_ambiguous_stale_and_missing_contract(self):
        inv, tables, states = _fixture()
        docs = list(inv.works[0].pdfs)
        # Primer contrato sin huella MD5, el segundo con un intento incierto.
        docs[0] = replace(docs[0], md5_checksum="")
        changed_work = replace(inv.works[0], pdfs=tuple(docs))
        contract2 = inv.works[1].pdfs[0]
        tables["Extracciones"].append({
            "cache_key": "pending-contract-attempt",
            "version_esquema": "contrato-v2",
            "estado": "EN_PROCESO",
            "resultado_json": "",
            "documento_id": contract2.id,
            "obra_id": inv.works[1].id,
        })
        modified = replace(inv, works=(changed_work, *inv.works[1:]))
        ids = [work.id for work in modified.works]
        self.assertEqual(
            pending_work_ids_for_code(modified, tables, states, ids), (),
        )
        # No resucitar una obra bloqueada al filtrar, pero permitir
        # elegir PUC si sus documentos sí están listos.
        self.assertEqual(
            pending_work_ids_for_code(modified, tables, states, ids, "PUC"),
            (ids[0], ids[1]),
        )
        with self.assertRaises(ValueError):
            pending_work_ids_for_code(modified, tables, states, ids, "ORDEN_AD")

    def test_selector_excludes_ambiguous_contracts_even_if_both_are_pending(self):
        inv, tables, states = _fixture()
        first = inv.works[0]
        duplicate = replace(
            first.pdfs[0], id="duplicate-contract-doc-id",
            name="CNT_LSI_CNT.pdf",
        )
        tables["Documentos"].append({
            "documento_id": duplicate.id, "obra_id": first.id,
            "activo": "SI", "md5_checksum": duplicate.md5_checksum,
            "tipo_documental": "CONTRATO", "resultado_id": "",
        })
        states[duplicate.id] = FileStatus(
            duplicate.id, "Pendiente", "Sin extracción", "contrato",
        )
        modified = replace(
            inv, works=(replace(first, pdfs=(*first.pdfs, duplicate)), *inv.works[1:]),
        )
        ids = [work.id for work in modified.works]
        self.assertEqual(
            pending_work_ids_for_code(modified, tables, states, ids),
            (ids[1],),
        )

    def test_selector_includes_aliases_and_respects_group_scope(self):
        inv, tables, states = _fixture()
        for name in (
            "CONTRATO.pdf", "CNT_DIR_CNT.pdf",
            "CNT_LSI_CNT.pdf", "CNT_LPU_CNT.pdf",
        ):
            with self.subTest(name=name):
                doc = replace(inv.works[0].pdfs[0], name=name)
                modified = replace(inv, works=(
                    replace(inv.works[0], pdfs=(doc, *inv.works[0].pdfs[1:])),
                    *inv.works[1:],
                ))
                first_id = inv.works[0].id
                self.assertEqual(
                    pending_work_ids_for_code(
                        modified, tables, states, [first_id],
                    ), (first_id,),
                )

    def test_selector_follows_documents_just_processed(self):
        inv, tables, states = _fixture()
        all_ids = [work.id for work in inv.works]
        first = inv.works[0].pdfs[0]
        self.assertEqual(len(pending_work_ids_for_code(
            inv, tables, states, all_ids,
        )), 2)
        # La siguiente actualización de estados ya no ofrecerá la obra
        # finalizada aunque se hubiera seleccionado en el lote previo.
        row = next(r for r in tables["Documentos"] if r["documento_id"] == first.id)
        row["resultado_id"] = "cache-after-run"
        tables["Extracciones"].append({
            "cache_key": "cache-after-run",
            "version_esquema": "contrato-v2",
            "estado": "COMPLETADO",
            "resultado_json": '{"campos":[]}',
            "documento_id": first.id,
            "obra_id": inv.works[0].id,
        })
        states[first.id] = FileStatus(first.id, "Analizado", "Listo", "contrato")
        self.assertEqual(pending_work_ids_for_code(
            inv, tables, states, all_ids,
        ), (all_ids[1],))

    def test_subset_and_only_puc_or_contracts(self):
        inv,tables,states=_fixture()
        selected=[inv.works[1].id]
        for typ in BULK_CODES:
            with self.subTest(typ=typ):
                p=plan_bulk_analysis(inv,tables,states,selected,[typ])
                self.assertEqual(p.ready,1)
                self.assertEqual(p.pending[0].code,typ)
                self.assertEqual(p.pending[0].work.id,selected[0])

    def test_contract_aliases_share_the_same_bulk_extractor(self):
        for alias in ("CNT_DIR_CNT.pdf", "CNT_LSI_CNT.pdf", "CNT_LPU_CNT.pdf"):
            with self.subTest(alias=alias):
                inv, tables, states = _fixture()
                work = inv.works[0]
                alias_doc = replace(work.pdfs[0], name=alias)
                work_alias = replace(work, pdfs=(alias_doc, work.pdfs[1]))
                alias_inv = replace(inv, works=(work_alias, *inv.works[1:]))
                plan = plan_bulk_analysis(
                    alias_inv, tables, states, [work.id], ["CONTRATO"],
                )
                self.assertEqual(plan.ready, 1)
                self.assertEqual(plan.pending[0].code, "CONTRATO")
                self.assertEqual(plan.pending[0].document.name, alias)
                self.assertEqual(plan.count("Desactualizado"), 0)

    def test_cached_specialized_document_is_not_sent_again(self):
        inv,tables,states=_fixture()
        doc=inv.works[0].pdfs[0]
        row=next(r for r in tables["Documentos"] if r["documento_id"]==doc.id)
        row["resultado_id"]="cache00000001"
        tables["Extracciones"].append({
            "cache_key":"cache00000001","version_esquema":"contrato-v2",
            "estado":"COMPLETADO","resultado_json":'{"campos":[]}',
            "documento_id":doc.id,"obra_id":inv.works[0].id,
        })
        states[doc.id]=FileStatus(doc.id,"Analizado","Guardado","contrato",
                                   "cache00000001")
        p=plan_bulk_analysis(inv,tables,states,[inv.works[0].id],["CONTRATO","PUC"])
        self.assertEqual(p.ready,1)
        self.assertEqual(p.pending[0].code,"PUC")
        self.assertEqual(p.count("Ya analizado"),1)

    def test_uncertain_attempt_blocks_even_when_another_extraction_exists(self):
        inv,tables,states=_fixture()
        doc=inv.works[0].pdfs[0]
        tables["Extracciones"].append({
            "cache_key":"pending0001","version_esquema":"contrato-v2",
            "estado":"EN_PROCESO","resultado_json":"",
            "documento_id":doc.id,"obra_id":inv.works[0].id,
        })
        p=plan_bulk_analysis(inv,tables,states,[inv.works[0].id],["CONTRATO"])
        self.assertEqual(p.ready,0)
        self.assertEqual(p.count("Bloqueado"),1)

    def test_stale_registration_and_size_cannot_be_processed(self):
        inv,tables,states=_fixture()
        row=tables["Documentos"][0]
        row["md5_checksum"]="wrong"
        p=plan_bulk_analysis(inv,tables,states,[inv.works[0].id],["CONTRATO"])
        self.assertEqual(p.ready,0)
        self.assertEqual(p.count("Desactualizado"),1)
        row["md5_checksum"]=inv.works[0].pdfs[0].md5_checksum
        work=inv.works[0]
        oversize=replace(work.pdfs[0],size_bytes=50_000_001)
        changed=replace(work,pdfs=(oversize,*work.pdfs[1:]))
        newinv=replace(inv,works=(changed,*inv.works[1:]))
        p=plan_bulk_analysis(newinv,tables,states,[work.id],["CONTRATO"])
        self.assertEqual(p.count("Bloqueado"),1)
        self.assertEqual(p.ready,0)

    def test_duplicate_documents_in_same_work_are_ambiguous(self):
        inv,tables,states=_fixture()
        work=inv.works[0]
        dup=_pdf(work.id,"CONTRATO",suffix="copy")
        changed=replace(work,pdfs=(*work.pdfs,dup))
        newinv=replace(inv,works=(changed,*inv.works[1:]))
        p=plan_bulk_analysis(newinv,tables,states,[work.id],["CONTRATO"])
        self.assertEqual(p.count("Ambiguo"),1)
        self.assertEqual(p.ready,0)

    def test_unrecognized_or_wrong_folder_selection_is_rejected(self):
        inv,tables,states=_fixture()
        for selected,codes in (
            ([],["CONTRATO"]),(["unknown"],["PUC"]),
            ([inv.works[0].id],[]),([inv.works[0].id],["DICTAMEN_AD"]),
        ):
            with self.subTest(selected=selected,codes=codes):
                with self.assertRaises(ValueError):
                    plan_bulk_analysis(inv,tables,states,selected,codes)

    def test_irrelevant_documents_never_enter_bulk_plan(self):
        inv,tables,states=_fixture()
        work=inv.works[0]
        other=DocumentRecord(id="other0000001",name="ORDEN_AD.pdf",
                             md5_checksum="other",size_bytes=900,mime_type=PDF_MIME)
        changed=replace(work,pdfs=(*work.pdfs,other))
        newinv=replace(inv,works=(changed,*inv.works[1:]))
        p=plan_bulk_analysis(newinv,tables,states,[work.id],BULK_CODES)
        self.assertEqual(p.ready,2)
        self.assertTrue(all(item.code in BULK_CODES for item in p.pending))

    def test_ui_keeps_single_folder_mode_and_requires_confirmation(self):
        path=Path(__file__).resolve().parents[1]/"ui"/"expedientes.py"
        source=path.read_text(encoding="utf-8")
        ast.parse(source)
        for phrase in (
            '"Una carpeta", "Varias carpetas"',
            '"Todas las carpetas", "Seleccionar varias carpetas"',
            'key="ex_bulk_selected_folders"',
            'key="ex_bulk_codes"',
            'key="ex_bulk_approve"',
            'key="ex_bulk_analyze"',
            'disabled=disabled, key="ex_bulk_analyze"',
            'if work.name.strip().casefold() != "recursos"',
            '"ex_bulk_approval_signature"',
            '"ex_bulk_reset_approval"',
            'batch = plan.pending[:MAX_BULK_BATCH]',
            'st.session_state.pop("award_limits_contracts", None)',
            'st.session_state.pop("results_portfolio", None)',
            'st.session_state["ex_last_run"] = _analyze(obra, batch, model)',
        ):
            self.assertIn(phrase,source)

    def test_multicarpeta_ui_filters_options_before_selection(self):
        path = Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        src = path.read_text(encoding="utf-8")
        ast.parse(src)
        self.assertIn("pending_work_ids_for_code(", src)
        self.assertIn('filter_code = "CONTRATO" if "CONTRATO" in codes else "PUC"', src)
        self.assertIn('chosen_before = st.session_state.get("ex_bulk_selected_folders", [])', src)
        self.assertIn("if folder_id in choices", src)
        self.assertIn('folder_ids = choices', src)
        self.assertLess(
            src.index('filter_code = "CONTRATO" if "CONTRATO" in codes else "PUC"'),
            src.index('folder_ids = st.multiselect('),
        )

    def test_ui_exposes_all_works_and_diagnostic_statuses(self):
        path = Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        source = path.read_text("utf-8")
        ast.parse(source)
        self.assertIn('"Qué carpetas mostrar"', source)
        self.assertIn("BULK_VISIBILITY_OPTIONS", source)
        self.assertIn("work_statuses_for_code(", source)
        self.assertIn("visible_work_ids(", source)
        self.assertIn("Ver diagnóstico de las", source)
        self.assertIn("ready_folder_ids", source)
        self.assertIn("plan = plan_bulk_analysis(inventory, tables, states, folder_ids, codes)", source)
        self.assertIn("batch = plan.pending[:MAX_BULK_BATCH]", source)
        self.assertIn("disabled=disabled, key=\"ex_bulk_analyze\"", source)

    def test_multicarpeta_20_pdf_limit_is_independent_from_single_folder(self):
        path = Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        content = path.read_text(encoding="utf-8")
        tree = ast.parse(content)
        constants = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name) and target.id in (
                    "MAX_BATCH", "MAX_BULK_BATCH",
                ):
                    constants[target.id] = ast.literal_eval(node.value)
        self.assertEqual(constants["MAX_BATCH"], 10)
        self.assertEqual(constants["MAX_BULK_BATCH"], 20)
        self.assertIn("batch = plan.pending[:MAX_BULK_BATCH]", content)
        self.assertIn("batch = to_process[:MAX_BATCH]", content)
        self.assertIn("f\"Máximo {MAX_BULK_BATCH} documentos por ejecución.", content)
        self.assertIn('key="ex_bulk_approve"', content)
        self.assertIn('st.session_state["ex_bulk_reset_approval"] = True', content)

    def test_bulk_runner_accepts_20_distinct_work_documents_but_blocks_21(self):
        from unittest.mock import Mock
        from services.document_classifier import code_from_filename
        path = Path(__file__).resolve().parents[1] / "ui" / "expedientes.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        func = next(node for node in tree.body
                    if isinstance(node, ast.FunctionDef)
                    and node.name == "_run_bulk_batch")
        module = ast.Module(body=[
            ast.ImportFrom(
                module="__future__",
                names=[ast.alias(name="annotations")], level=0,
            ),
            func,
        ], type_ignores=[])
        namespace = {
            "MAX_BULK_BATCH": 20,
            "code_from_filename": code_from_filename,
        }
        extracted = Mock(return_value=[{
            "Documento": "CONTRATO.pdf", "Resultado": "Guardado",
        }])
        namespace["_analyze"] = extracted
        exec(compile(ast.fix_missing_locations(module), str(path), "exec"),
             namespace)

        records = []
        for index in range(21):
            work_id = f"folder-{index:02d}"
            doc = _pdf(work_id, "CONTRATO")
            work = WorkRecord(
                id=work_id, name=f"Obra {index:02d}", pdfs=(doc,),
            )
            records.append(BulkItem(work, doc, "CONTRATO"))
        log = namespace["_run_bulk_batch"](tuple(records[:20]), "gemini-test")
        self.assertEqual(len(log), 20)
        self.assertEqual(extracted.call_count, 20)
        self.assertEqual(log[-1]["Carpeta"], "Obra 19")
        with self.assertRaisesRegex(ValueError, "20 PDFs"):
            namespace["_run_bulk_batch"](tuple(records), "gemini-test")
        with self.assertRaises(ValueError):
            namespace["_run_bulk_batch"]((), "gemini-test")
        self.assertEqual(extracted.call_count, 20)

    def test_bulk_runner_preserves_original_analysis_function_per_work(self):
        """Ejecutar el código del runner aislado: CI no instala Streamlit/Pandas."""
        from unittest.mock import Mock
        from services.document_classifier import code_from_filename
        path=Path(__file__).resolve().parents[1]/"ui"/"expedientes.py"
        source=ast.parse(path.read_text(encoding="utf-8"))
        fn=next(x for x in source.body if isinstance(x,ast.FunctionDef)
                and x.name=="_run_bulk_batch")
        module=ast.Module(body=[
            ast.ImportFrom(module="__future__",names=[ast.alias(name="annotations")],level=0),
            fn,
        ],type_ignores=[])
        ns={"MAX_BULK_BATCH":20,"code_from_filename":code_from_filename}
        analyze=Mock(side_effect=[
            [{"Documento":"CONTRATO.pdf","Resultado":"Analizado y guardado"},
             {"Documento":"PUC.pdf","Resultado":"Analizado y guardado"}],
            [{"Documento":"CONTRATO.pdf","Resultado":"Analizado y guardado"}],
        ])
        ns["_analyze"]=analyze
        exec(compile(ast.fix_missing_locations(module),str(path),"exec"),ns)

        inv,_,_=_fixture()
        batch=(
            BulkItem(inv.works[0],inv.works[0].pdfs[0],"CONTRATO"),
            BulkItem(inv.works[0],inv.works[0].pdfs[1],"PUC"),
            BulkItem(inv.works[1],inv.works[1].pdfs[0],"CONTRATO"),
        )
        log=ns["_run_bulk_batch"](batch,"gemini-test")
        self.assertEqual(analyze.call_count,2)
        self.assertEqual(len(analyze.call_args_list[0].args[1]),2)
        self.assertEqual(len(analyze.call_args_list[1].args[1]),1)
        self.assertEqual(len(log),3)
        self.assertEqual(log[-1]["Carpeta"],"010_Rehabilitación")
        with self.assertRaisesRegex(ValueError,"20 PDFs"):
            ns["_run_bulk_batch"](batch*7,"gemini-test")



if __name__=="__main__":
    unittest.main()
