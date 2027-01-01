import time

import pytest

from robotoff.prediction.ocr.category import find_category


@pytest.mark.parametrize(
    "text,value_tags",
    [
        ("Appellation Clairette de Die Controlée", ["fr:clairette-de-die"]),
        ("Appellation Clairette de Die Protégée", ["fr:clairette-de-die"]),
        ("Appellation    Clairette \tde Die\n Protégée", ["fr:clairette-de-die"]),
        ("Chinon appellation d'origine protégée", ["fr:chinon"]),
        (
            "Denominacion de Origen ProtegidA PIMENTON de la VERA",
            ["es:pimenton-de-la-vera"],
        ),
        ("DOP Mozzarella    di bufala campana", ["en:mozzarella-di-bufala-campana"]),
        ("Mixed puffed cereals    AOP", ["en:mixed-puffed-cereals"]),
    ],
)
def test_find_category_from_AOC(text: str, value_tags: list[str]):
    insights = find_category(text)
    detected_value_tags = set(i.value_tag for i in insights)
    assert detected_value_tags == set(value_tags)


def test_find_category_long_text_without_mention() -> None:
    # The regexes starting with `.+` used to take about 6 s on this text, as they
    # tried every start and end position before failing.
    start = time.perf_counter()
    assert find_category("sugar " * 2000) == []
    assert time.perf_counter() - start < 1
