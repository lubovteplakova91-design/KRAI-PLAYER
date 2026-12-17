"""Premium Silver / glass theme palette and gradient configuration tests."""
from krai_player.ui.theme import PALETTE_OPTIONS, GRADIENT_OPTIONS, build_theme_qss


def test_all_five_required_accent_themes_are_present():
    keys = {key for _label, key in PALETTE_OPTIONS}
    assert {"silver", "midnight", "violet", "crimson", "emerald"} <= keys


def test_ten_palette_tokens_are_unique_and_render_stylesheets():
    keys = [key for _label, key in PALETTE_OPTIONS]
    assert len(keys) == 10
    assert len(set(keys)) == 10

    styles = [build_theme_qss(key, "diagonal") for key in keys]
    assert all("QWidget" in stylesheet and "qlineargradient(" in stylesheet for stylesheet in styles)
    assert len(set(styles)) == 10


def test_all_supported_gradient_directions_render_for_each_palette():
    gradients = [key for _label, key in GRADIENT_OPTIONS]
    palettes = [key for _label, key in PALETTE_OPTIONS]
    assert len(gradients) >= 5
    assert len(set(gradients)) == len(gradients)

    for palette in palettes:
        for gradient in gradients:
            stylesheet = build_theme_qss(palette, gradient)
            assert "qlineargradient(" in stylesheet
            assert "QPushButton" in stylesheet


def test_unknown_theme_tokens_fall_back_to_safe_silver_diagonal():
    assert build_theme_qss("not-a-palette", "not-a-gradient") == build_theme_qss(
        "silver", "diagonal"
    )
