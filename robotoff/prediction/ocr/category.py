import logging
import re

from openfoodfacts.ocr import (
    OCRField,
    OCRRegex,
    OCRResult,
    get_match_bounding_box,
    get_text,
)

from robotoff.off import normalize_tag
from robotoff.taxonomy import TaxonomyType, get_taxonomy
from robotoff.types import JSONType, Prediction, PredictionType

logger = logging.getLogger(__name__)


# Increase version ID when introducing breaking change: changes for which we
# want old predictions to be removed in DB and replaced by newer ones
PREDICTOR_VERSION = "1"


def category_taxonomisation(lang, match) -> str | None:
    """Function to match categories detected via AOP REGEX with categories
    taxonomy database. If no match is possible, we return None.
    """

    unchecked_category = lang + normalize_tag(match.group("category"))

    checked_category = get_taxonomy(TaxonomyType.category.name).nodes.get(
        unchecked_category
    )

    # TODO: We may want to create a utility function in Taxonomy  to match
    # also with synonyms of the category existing in the taxonomy

    if checked_category is not None:
        return checked_category.id

    return None


AOC_REGEX = {
    "fr:": [
        OCRRegex(
            # re.compile(r"(?<=appellation\s).*(?=(\scontr[ôo]l[ée]e)|(\sprot[ée]g[ée]e))"),
            re.compile(
                r"(appellation)\s*(?P<category>.+)\s*(contr[ôo]l[ée]e|prot[ée]g[ée]e)",
                re.I,
            ),
            field=OCRField.full_text_contiguous,
            processing_func=category_taxonomisation,
        ),
        OCRRegex(
            re.compile(
                r"(?P<category>.+)\s*(appellation d'origine contr[ôo]l[ée]e|appellation d'origine prot[ée]g[ée]e)",
                re.I,
            ),
            field=OCRField.full_text_contiguous,
            processing_func=category_taxonomisation,
        ),
    ],
    "es:": [
        OCRRegex(
            re.compile(r"(?P<category>.+)(\s*denominacion de origen protegida)", re.I),
            field=OCRField.full_text_contiguous,
            processing_func=category_taxonomisation,
        ),
        OCRRegex(
            re.compile(r"(denominacion de origen protegida\s*)(?P<category>.+)", re.I),
            field=OCRField.full_text_contiguous,
            processing_func=category_taxonomisation,
        ),
    ],
    "en:": [
        OCRRegex(
            re.compile(r"(?P<category>.+)\s*(aop|dop|pdo)", re.I),
            field=OCRField.full_text_contiguous,
            processing_func=category_taxonomisation,
        ),
        OCRRegex(
            re.compile(r"(aop|dop|pdo)\s*(?P<category>.+)", re.I),
            field=OCRField.full_text_contiguous,
            processing_func=category_taxonomisation,
        ),
    ],
}

# Every regex of a language needs this mention. The regexes starting with `.+`
# take time quadratic in the text length when they do not match, so they are
# only run when the mention is in the text.
AOC_MENTION_REGEX = {
    "fr:": re.compile(r"appellation", re.I),
    "es:": re.compile(r"denominacion de origen protegida", re.I),
    "en:": re.compile(r"aop|dop|pdo", re.I),
}


def find_category(content: OCRResult | str) -> list[Prediction]:
    """This function returns a prediction of the product category.
    For now we are extracting categories via REGEX
    only thanks to an AOP syntax but we may find in the future
    other ways to get sure prediction of categories.
    """

    predictions = []

    for lang, regex_list in AOC_REGEX.items():
        for ocr_regex in regex_list:
            text = get_text(content, ocr_regex)

            if not text or not AOC_MENTION_REGEX[lang].search(text):
                continue

            for match in ocr_regex.regex.finditer(text):
                if ocr_regex.processing_func:
                    category_value = ocr_regex.processing_func(lang, match)

                if category_value is None:
                    continue

                data: JSONType = {"text": match.group()}
                if (
                    bounding_box := get_match_bounding_box(
                        content, match.start(), match.end()
                    )
                ) is not None:
                    data["bounding_box_absolute"] = bounding_box

                predictions.append(
                    Prediction(
                        type=PredictionType.category,
                        value_tag=category_value,
                        predictor="regex",
                        data=data,
                        automatic_processing=False,
                        predictor_version=PREDICTOR_VERSION,
                    )
                )
    return predictions
