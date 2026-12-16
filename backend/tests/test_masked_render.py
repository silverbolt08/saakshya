"""The masked (internal-tier) output pack: no CME, bid or threshold value in any file; the
Working still recalculates; the note JSON carries structured refs."""

# ruff: noqa: F811
import json
import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import openpyxl
import pymupdf
import pytest
from docx import Document as Docx

from saakshya.access import MASKED_TEXT, mask_analysis
from saakshya.models import Page
from saakshya.pipeline.analyse_job import run_analysis
from saakshya.pipeline.render_job import render_outputs
from saakshya.render.note import _Filler
from saakshya.render.recalc import verify_recalc
from saakshya.render.working import Lookups, build_working, write_working
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)
from tests.test_policy_engine import SPECS
from tests.test_working import OMAP, PERIODS, RULES, analysis

# CME inputs (38 industry, 742 equity CME, 212 annual IPO), the bid 10, bid-dependent results
# (48, 222, 752) and the policy thresholds (50, 25, 300, 1000, 2000)
DCM_NUMBERS = {38, 742, 212, 10, 48, 222, 752, 50, 25, 300, 1000, 2000}
_BIG = re.compile(r"(?<![\w.,])(742|212|752|222)(?:\.\d+)?(?![\w])")
_AMOUNT = re.compile(
    r"(?:₹\s?|INR\s?|Rs\.?\s?)(38|10|48|50|25|300|1,?000|2,?000)(?:\.\d+)?(?![\d])"
    r"|(?<![\w.,])(38|10|48|50|25|300|1,?000|2,?000)\.00(?![\d])"
)


def _numbers(path: Path) -> set[Decimal]:
    out = set()
    for ws in openpyxl.load_workbook(path, data_only=False):
        if ws.title == "Exceptions & Sources":
            continue  # page numbers of the source register; its text is still checked
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, int | float) and not isinstance(c.value, bool):
                    out.add(Decimal(str(c.value)).normalize())
    return out


def _strings(path: Path) -> list[str]:
    if path.suffix == ".xlsx":
        wb = openpyxl.load_workbook(path)
        out = []
        for ws in wb:
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str):
                        out.append(c.value)
                    if c.comment is not None:
                        out.append(c.comment.text)
        return out
    if path.suffix == ".docx":
        d = Docx(str(path))
        paras = [p.text for p in d.paragraphs]
        for s in d.sections:
            paras += [p.text for p in s.header.paragraphs] + [p.text for p in s.footer.paragraphs]
        return paras
    if path.suffix == ".pdf":
        with pymupdf.open(path) as doc:
            return [page.get_text() for page in doc]
    return [path.read_text(encoding="utf-8")]


def _leaks(path: Path) -> list[str]:
    hits = []
    for s in _strings(path):
        hits += [m.group(0) for m in _BIG.finditer(s)] + [m.group(0) for m in _AMOUNT.finditer(s)]
    if path.suffix == ".xlsx":
        hits += [str(n) for n in _numbers(path) if n in {Decimal(x) for x in DCM_NUMBERS}]
    return hits


# --- unit: the masked Working ------------------------------------------------------------------


def test_masked_working_recalcs_and_withholds_dcm_cells(tmp_path):
    full = analysis()
    masked = mask_analysis(full, SPECS, "internal")
    lk = Lookups({1: "RHP"}, {1: "rhp.pdf"}, {})
    paths = {}
    for name, a, m in (("full", full, False), ("internal", masked, True)):
        model = build_working(a, OMAP, SPECS, PERIODS, synthetic=True, rules=RULES, lookups=lk,
                              masked=m)  # fmt: skip
        paths[name] = tmp_path / f"{name}.xlsx"
        expected = write_working(model, paths[name])
        report = verify_recalc(paths[name], expected)
        assert report.mismatches == [], (name, report.mismatches[:3])
    full_nums = _numbers(paths["full"])
    assert {Decimal(38), Decimal(742), Decimal(212), Decimal(10), Decimal(50)} <= full_nums
    assert _leaks(paths["internal"]) == []
    text = "\n".join(_strings(paths["internal"]))
    assert MASKED_TEXT in text
    assert "Policy threshold" not in text  # no threshold input row at all
    ws = openpyxl.load_workbook(paths["internal"])["Limits & Policy Tests"]
    bid_rows = [r for r in range(4, ws.max_row + 1) if ws.cell(r, 2).value == "proposal:bid_amount"]
    assert bid_rows and all(ws.cell(r, 3).value == MASKED_TEXT for r in bid_rows)


def test_corrected_fact_comment_names_the_reviewer_not_gates(tmp_path):
    a = analysis()
    facts = [
        replace(f, review_state="corrected", override_id=7, gates=(), gates_passed=0)
        if f.field_id == "issuer.promoter_group_holding_post_issue" else f
        for f in a.facts
    ]  # fmt: skip
    a = type(a)(a.run, facts, a.metrics, a.policy, a.exceptions)
    lk = Lookups({1: "RHP"}, {1: "rhp.pdf"}, {}, override_actors={7: "meera.approver"})
    model = build_working(a, OMAP, SPECS, PERIODS, synthetic=True, rules=RULES, lookups=lk)
    path = tmp_path / "w.xlsx"
    write_working(model, path)
    ws = openpyxl.load_workbook(path)["Extracted Data"]
    row = next(r for r in range(4, ws.max_row + 1)
               if ws.cell(r, 2).value == "field:issuer.promoter_group_holding_post_issue")  # fmt: skip
    comment = ws.cell(row, 3).comment.text
    assert "corrected by meera.approver" in comment and "gates 0/5" not in comment


def test_masked_note_placeholder_fills_masked():
    masked = mask_analysis(analysis(), SPECS, "internal")
    fl = _Filler(masked, None, None, SPECS)
    text, _exc, _c = fl.fill("Exposure after bid: {{metric:industry_exposure_after_bid}}.")
    assert text == f"Exposure after bid: {MASKED_TEXT}."


# --- the rendered pack -------------------------------------------------------------------------


@pytest.fixture
def rendered(analysed_db):
    session, cfg, case = analysed_db
    run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    row = render_outputs(session, "tonbo", provider_name="none", settings=cfg)
    return session, cfg, case, row, cfg.storage_dir / "outputs/tonbo/v1"


def test_masked_pack_has_no_dcm_numbers(rendered):
    _s, _cfg, _c, _row, folder = rendered
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    names = manifest["tiers"]["dcm_only"]
    assert {"IPO_Working_v1.xlsx", "IC_Note_v1.json", "Audit_v1.json"} <= set(names)
    assert manifest["tiers"]["internal"] == [f"internal/{n}" for n in names]
    assert manifest["recalc_internal"]["mismatches"] == 0
    assert manifest["recalc_internal"]["checked"] > 0
    full = _numbers(folder / "IPO_Working_v1.xlsx")
    assert {Decimal(38), Decimal(742), Decimal(212), Decimal(10)} <= full
    full_text = "\n".join(_strings(folder / "IC_Note_v1.json"))
    assert MASKED_TEXT not in full_text
    for name in manifest["tiers"]["internal"]:
        path = folder / name
        assert path.is_file(), name
        assert _leaks(path) == [], (name, _leaks(path)[:5])
    note = json.loads((folder / "internal/IC_Note_v1.json").read_text(encoding="utf-8"))
    assert MASKED_TEXT in json.dumps(note, ensure_ascii=False)
    audit = json.loads((folder / "internal/Audit_v1.json").read_text(encoding="utf-8"))
    started = [e for e in audit["events"] if e["action"] == "analysis.started"]
    assert started and MASKED_TEXT in started[0]["after_json"]
    assert audit["masked"] is True


def test_note_json_refs(rendered):
    session, _cfg, _c, _row, folder = rendered
    note = json.loads((folder / "IC_Note_v1.json").read_text(encoding="utf-8"))
    assert isinstance(note["synthetic"], bool) and len(note["sections"]) == 10
    extracted = [ln for s in note["sections"] for ln in s["lines"] if ln["tag"] == "EXTRACTED"]
    assert extracted
    for ln in extracted:
        assert len(ln["refs"]) == len(ln["citations"]), ln
        assert ln["fact_ref"] and ln["fact_ref"].startswith("field:"), ln
        for doc_id, page_no in (r for r in ln["refs"] if r is not None):
            assert session.query(Page).filter_by(document_id=doc_id, page_no=page_no).count() == 1
    assert any(ln["refs"] for ln in extracted)
    assert any(ln["fact_ref"] == "field:financial.revenue_from_operations@FY2026"
               for ln in extracted)  # fmt: skip
    assert all(ln["fact_ref"] is None for s in note["sections"] for ln in s["lines"]
               if ln["tag"] != "EXTRACTED")  # fmt: skip


def test_masked_recalc_mismatch_refuses_whole_render(analysed_db, monkeypatch):
    from sqlalchemy import func, select

    from saakshya.models import AuditEvent, OutputVersion
    from saakshya.pipeline import render_job

    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    real = render_job.verify_recalc
    calls = []

    def second_fails(path, expected):
        calls.append(path)
        rep = real(path, expected)
        if "internal" in Path(path).parts:
            rep.mismatches.append(("Summary!C4", "1", "2"))
        return rep

    monkeypatch.setattr(render_job, "verify_recalc", second_fails)
    with pytest.raises(render_job.RenderError, match="masked"):
        render_outputs(session, "tonbo", provider_name="none", settings=cfg)
    assert len(calls) == 2
    assert session.scalar(select(func.count()).select_from(OutputVersion)) == 0
    assert not list(session.scalars(select(AuditEvent).where(AuditEvent.action == "output.rendered")))
    base = cfg.storage_dir / "outputs/tonbo"
    assert not base.exists() or not any(base.iterdir())
