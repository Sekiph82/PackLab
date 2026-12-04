from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QAbstractButton, QApplication, QGroupBox, QLabel, QWidget

from packlab_core.pack_sustainability import PackComponent, erp_sustainability, pack_sustainability
from packlab_studio import i18n
from packlab_studio.navigation import ROUTE_TEXT, Route
from packlab_studio.pack_sustainability_view import PackSustainabilityView


@pytest.fixture()
def app() -> QApplication:
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


BOTTLE = {
    "name": "Bottle",
    "material_family": "HDPE",
    "mass_g": 30.0,
    "mass_source": "WEIGHED",
    "product_contact": True,
    "recycled_content_pct": 25.0,
}
CAP = {
    "name": "Cap",
    "material_family": "PP",
    "mass_g": 3.0,
    "mass_source": "SUPPLIER_DECLARED",
    "product_contact": True,
    "recycled_content_pct": None,
}


def _view(tmp_path: Path, name: str = "decl.json") -> PackSustainabilityView:
    path = str(tmp_path / name)
    return PackSustainabilityView(lambda *_: path, lambda *_: path)


def test_page_matches_core_figures_and_release_block(app: QApplication, tmp_path: Path) -> None:
    view = _view(tmp_path)
    assert view.figures is None and not view.save_button.isEnabled()
    assert "add at least one component" in view.summary.text()
    view.add_component(BOTTLE)
    view.add_component(CAP)
    view.recyclability.setText(" HDPE-2 ")

    core = pack_sustainability(
        [
            PackComponent("c1", "Bottle", "HDPE", 30.0, "WEIGHED", True, recycled_content_pct=25.0),
            PackComponent("c2", "Cap", "PP", 3.0, "SUPPLIER_DECLARED", True),
        ],
        500.0,
        recyclability_class="HDPE-2",
    )
    assert view.figures == core
    # the cap's recycled content is not declared, so the release carries no recycled %
    assert view.erp_block == erp_sustainability(core)
    assert view.erp_block == {"mass_per_pack_g": 33.0, "recyclability_class": "HDPE-2"}
    assert "Pack mass: 33.00 g" in view.summary.text()
    assert "HDPE-2" in view.release.text()

    view.cell(1, 6).setValue(0.0)  # 0 % is a declaration, not "not declared"
    assert view.erp_block is not None and view.erp_block["recycled_content_percent"] == 22.73


def test_estimated_mass_is_shown_but_not_releasable(app: QApplication, tmp_path: Path) -> None:
    view = _view(tmp_path)
    view.add_component({**BOTTLE, "mass_source": "ESTIMATED"})
    assert view.figures is not None and view.figures["figure_status"] == "ESTIMATE"
    assert view.erp_block is None
    assert "weighed or supplier-declared" in view.release.text()
    view.cell(0, 2).setValue(0.0)
    assert view.figures is None and "greater than zero" in view.summary.text()


def test_save_and_open_round_trip(app: QApplication, tmp_path: Path) -> None:
    view = _view(tmp_path)
    view.add_component({**BOTTLE, "material_grade": "blow moulding", "colour": "natural"})
    view.add_component({**CAP, "recycled_content_pct": 10.0})
    view.recyclability.setText("PP-5 cap, HDPE-2 body")
    view.save_button.click()
    saved = json.loads((tmp_path / "decl.json").read_text("utf-8"))
    bottle, cap = saved["components"]
    assert (bottle["material_grade"], bottle["colour"]) == ("blow moulding", "natural")  # PL-0499
    assert (cap["material_grade"], cap["colour"]) == (None, None)  # empty = not declared
    assert saved["revision_id"] == view.figures["revision_id"]  # type: ignore[index]
    assert saved["erp_sustainability"] == view.erp_block
    assert "Declaration saved" in view.status.text()

    other = _view(tmp_path)
    other.open_button.click()
    assert other.figures == view.figures
    assert (other.cell(0, 7).text(), other.cell(0, 8).text()) == ("blow moulding", "natural")
    assert "Declaration opened" in other.status.text()

    (tmp_path / "bad.json").write_text('{"contract": "something-else"}', "utf-8")
    bad = PackSustainabilityView(lambda *_: None, lambda *_: str(tmp_path / "bad.json"))
    bad.open_button.click()
    assert "Cannot open" in bad.status.text() and bad.row_count() == 0


def test_remove_selected_row(app: QApplication, tmp_path: Path) -> None:
    view = _view(tmp_path)
    view.add_component(BOTTLE)
    view.add_component(CAP)
    view.cell(0, 9).click()  # the first row's Remove button
    assert view.row_count() == 1 and view.figures is not None
    assert view.figures["pack_mass_g"] == 3.0


def test_page_texts_are_translated(app: QApplication, tmp_path: Path) -> None:
    title, description, _icon = ROUTE_TEXT[Route.PACK_SUSTAINABILITY]
    view = _view(tmp_path)
    view.add_component(BOTTLE)
    texts = {title, description}
    texts |= {lbl.text() for lbl in view.findChildren(QLabel) if lbl.text()}
    texts |= {b.text() for b in view.findChildren(QAbstractButton) if b.text()}
    texts |= {g.title() for g in view.findChildren(QGroupBox)}
    texts -= {view.summary.text(), view.release.text(), view.status.text()}
    assert texts - set(i18n.TURKISH) == set()
    for code in ("components_required", "estimated_mass_not_releasable"):
        from packlab_studio.pack_sustainability_view import _REFUSALS

        assert _REFUSALS[code] in i18n.TURKISH


def _saved(tmp_path: Path) -> tuple[PackSustainabilityView, dict[str, object]]:
    view = _view(tmp_path)
    view.add_component(BOTTLE)
    view.add_component(CAP)
    view.recyclability.setText("HDPE-2")
    view.save_button.click()
    return view, json.loads((tmp_path / "decl.json").read_text("utf-8"))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"mass_g": "abc"}, "greater than zero"),  # review V01 MEDIUM-1
        ({"mass_source": "estimated"}, "mass source is not one PackLab knows"),  # MEDIUM-2
        ({"recycled_content_pct": 150.0}, "between 0 and 100"),
        ({"material_family": "UNOBTAINIUM"}, "material is not one PackLab knows"),
        ({"product_contact": "false"}, "true or false"),
        ({"mass_g": 30.5}, "changed after it was saved"),  # valid but not what was saved
        ({"surprise": 1}, "not a PackLab pack sustainability declaration"),
    ],
)
def test_open_refuses_bad_or_edited_files_and_keeps_the_page(
    app: QApplication, tmp_path: Path, change: dict[str, object], message: str
) -> None:
    _, saved = _saved(tmp_path)
    components = saved["components"]
    assert isinstance(components, list)
    components[0] = {**components[0], **change}
    (tmp_path / "edited.json").write_text(json.dumps(saved), "utf-8")
    view = PackSustainabilityView(lambda *_: None, lambda *_: str(tmp_path / "edited.json"))
    view.add_component(CAP)
    before = view.figures
    view.open_button.click()
    assert "Cannot open" in view.status.text() and message in view.status.text()
    assert view.row_count() == 1 and view.figures == before
    view.product_mass.setValue(250.0)  # the page still works
    assert view.figures is not None


def test_open_refuses_a_non_text_recyclability_class(app: QApplication, tmp_path: Path) -> None:
    _, saved = _saved(tmp_path)
    saved["recyclability_class"] = 5
    (tmp_path / "edited.json").write_text(json.dumps(saved), "utf-8")
    view = PackSustainabilityView(lambda *_: None, lambda *_: str(tmp_path / "edited.json"))
    view.open_button.click()
    assert "the recyclability class must be text." in view.status.text()


@pytest.mark.parametrize(
    ("component", "klass"),
    [
        (PackComponent("bottle", "Bottle", "HDPE", 30.125, "WEIGHED", True), None),
        (PackComponent("c1", "Bottle", "HDPE", 30.0, "WEIGHED", True, units_per_pack=2**31), None),
        # PL-0499 (review PL0499_STUDIO_V01 LOW-2): what the page cannot show is refused
        (PackComponent("c1", "Bottle", "HDPE", 30.0, "WEIGHED", True, material_code="M-1"), None),
        (PackComponent("c1", "Bottle", "HDPE", 30.0, "WEIGHED", True, material_grade=" x "), None),
        (PackComponent("c1", "Bottle", "HDPE", 30.0, "WEIGHED", True, material_grade=""), None),
        (PackComponent("c1", "Bottle", "HDPE", 30.0, "WEIGHED", True, colour=5), None),  # type: ignore[arg-type]
        (PackComponent("c1", "Bottle", "HDPE", 30.0, "WEIGHED", True, colour="x" * 81), None),
    ],
)
def test_open_refuses_values_the_page_cannot_show_exactly(
    app: QApplication, tmp_path: Path, component: PackComponent, klass: str | None
) -> None:
    core = pack_sustainability([component], 500.0, recyclability_class=klass)
    (tmp_path / "core.json").write_text(json.dumps(core), "utf-8")
    view = PackSustainabilityView(lambda *_: None, lambda *_: str(tmp_path / "core.json"))
    view.add_component(BOTTLE)
    before = view.figures
    view.open_button.click()
    assert "cannot show exactly" in view.status.text()
    assert view.row_count() == 1 and view.figures == before


def test_units_negative_pct_whitespace_class_and_stale_status(
    app: QApplication, tmp_path: Path
) -> None:
    view, _ = _saved(tmp_path)
    assert "Declaration saved" in view.status.text()
    view.cell(1, 3).setValue(2)  # two caps per pack (review V01 LOW-2)
    assert view.status.text() == ""  # the saved line belonged to the earlier inputs
    assert view.figures is not None and view.figures["pack_mass_g"] == 36.0
    view.cell(1, 6).setValue(-0.5)  # below 0 is "not declared" (LOW-1)
    assert view.figures is not None
    assert view.figures["components"][1]["recycled_content_pct"] is None  # type: ignore[index]
    view.recyclability.setText("   ")
    assert view.figures is not None and "recyclability_class" not in view.figures
    assert "Recyclability class: not declared" in view.summary.text()


def test_every_row_input_is_a_named_widget_reachable_by_accessibility(
    app: QApplication, tmp_path: Path
) -> None:
    """Real-app check: QTableWidget cell widgets were invisible to UI Automation."""
    view = _view(tmp_path)
    view.add_component(BOTTLE)
    view.add_component(CAP)
    view.cell(0, 9).click()
    for row in range(view.row_count()):
        for col in range(10):
            widget = view.cell(row, col)
            assert widget.objectName() == f"packlab.sustainability.r{row}.c{col}"
            assert widget.accessibleName().endswith(f" {row + 1}")
            parent = widget.parentWidget()
            assert parent is view.components  # a plain child of the group, not a table cell
    assert view.cell(0, 0).text() == "Cap"
    assert isinstance(view.cell(0, 9), QWidget)


def test_removed_rows_vanish_at_once_and_tab_follows_the_rows(
    app: QApplication, tmp_path: Path
) -> None:
    """Review PL0500_0522_STUDIO_V02 LOW-1/LOW-2."""
    view = _view(tmp_path)
    for row in (BOTTLE, CAP, BOTTLE):
        view.add_component(row)
    removed = view.cell(0, 0)
    view.remove_component(0)
    assert removed.isHidden()  # before the deferred delete runs
    expected = [view.cell(r, c) for r in range(view.row_count()) for c in range(10)]
    wanted = set(map(id, expected))
    chain, widget = [], view.recyclability.nextInFocusChain()
    while widget is not view.add_button:
        if id(widget) in wanted:
            chain.append(widget)
        widget = widget.nextInFocusChain()
    assert chain == expected


def test_grade_and_colour_edits_recompute_and_are_trimmed(
    app: QApplication, tmp_path: Path
) -> None:
    """Review PL0499_STUDIO_V01 LOW-1: editing only grade/colour updates the revision."""
    view, _ = _saved(tmp_path)
    before = view.figures
    assert before is not None
    view.cell(0, 7).setText("  blow moulding  ")
    after = view.figures
    assert after is not None and after["revision_id"] != before["revision_id"]
    assert after["components"][0]["material_grade"] == "blow moulding"  # type: ignore[index]
    view.cell(0, 8).setText("  natural ")
    assert view.figures is not None and view.figures["revision_id"] != after["revision_id"]
    assert view.figures["components"][0]["colour"] == "natural"  # type: ignore[index]
