from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from scripts.eval_cases_extended import substantive_plot


def _png(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


@pytest.mark.parametrize("transpose", [False, True], ids=["wide", "tall"])
def test_substantive_plot_accepts_molecule_grid(transpose):
    image = Image.new("RGB", (1280, 260), "white")
    draw = ImageDraw.Draw(image)
    for x in range(160, 1280, 320):
        draw.regular_polygon((x, 130, 58), 6, outline="black", width=4)
    if transpose:
        image = image.transpose(Image.Transpose.TRANSPOSE)

    assert substantive_plot(_png(image))


@pytest.mark.parametrize("content", ["blank", "line", "sparse"])
def test_substantive_plot_rejects_insufficient_grid_content(content):
    image = Image.new("RGB", (1280, 260), "white")
    draw = ImageDraw.Draw(image)
    if content == "line":
        draw.line((10, 130, 1270, 130), fill="black", width=5)
    elif content == "sparse":
        # More short-axis samples alone can push these scattered dots over 160 edge pixels.
        for i in range(16):
            x, y = 50 + 70 * i, 20 + 14 * i
            draw.rectangle((x, y, x + 3, y + 3), fill="black")

    assert not substantive_plot(_png(image))
    assert not substantive_plot(_png(image.transpose(Image.Transpose.TRANSPOSE)))
