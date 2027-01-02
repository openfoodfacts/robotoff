from openfoodfacts.ocr import OCRResult

from robotoff.prediction.ocr.trace import find_traces


def test_trace_boxes_locate_each_allergen_after_the_prompt():
    words = []
    for index, text in enumerate("Label May contain milk and eggs".split()):
        x = index * 20
        symbols = [{"text": char} for char in text]
        symbols[-1]["property"] = {"detectedBreak": {"type": "SPACE"}}
        words.append(
            {
                "symbols": symbols,
                "boundingBox": {
                    "vertices": [
                        {"x": x, "y": 0},
                        {"x": x + 10, "y": 0},
                        {"x": x + 10, "y": 10},
                        {"x": x, "y": 10},
                    ]
                },
            }
        )
    block = {"blockType": "TEXT", "paragraphs": [{"words": words}]}
    page = {"width": 120, "height": 20, "blocks": [block]}
    ocr = OCRResult({"fullTextAnnotation": {"text": "", "pages": [page]}})

    predictions = find_traces(ocr)

    assert {p.predictor_version for p in predictions} == {"2"}
    assert {p.value_tag: p.data["bounding_box_absolute"] for p in predictions} == {
        "en:milk": (0, 60, 10, 70),
        "en:eggs": (0, 100, 10, 110),
    }


def test_plain_text_trace_has_no_box():
    (prediction,) = find_traces("May contain milk")
    assert prediction.data == {"text": "milk", "prompt": "May contain"}
