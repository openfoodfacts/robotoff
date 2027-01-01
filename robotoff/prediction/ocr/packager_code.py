import re
from functools import cache

from openfoodfacts.ocr import (
    OCRField,
    OCRRegex,
    OCRResult,
    get_match_bounding_box,
    get_text,
)

from robotoff import settings
from robotoff.types import JSONType, Prediction, PredictionType
from robotoff.utils import text_file_iter
from robotoff.utils.text import KeywordProcessor

from .utils import generate_keyword_processor

# Increase version ID when introducing breaking change: changes for which we
# want old predictions to be removed in DB and replaced by newer ones
PREDICTOR_VERSION = "1"


def process_fr_packaging_match(match) -> str:
    approval_numbers = match.group(1, 2, 3)
    return "FR {}.{}.{} EC".format(*approval_numbers).upper()


def process_de_packaging_match(match) -> str:
    federal_state_tag, company_tag = match.group(1, 2)
    return f"DE {federal_state_tag}-{company_tag} EC".upper()


def process_fr_emb_match(match) -> str:
    city_code, company_code = match.group(1, 2)
    city_code = city_code.replace(" ", "")
    company_code = company_code or ""
    return f"EMB {city_code}{company_code}".upper()


def process_fsc_match(match) -> str:
    fsc_code = match.group(1)
    return f"FSC-{fsc_code}".upper()


def process_USDA_match_to_flashtext(match) -> str | None:
    """Returns the USDA code matched by REGEX the same way it exists
    in the USDA database (1st column of USDA_code_flashtext.txt)
    """

    unchecked_code = match.group().upper()
    unchecked_code = re.sub(r"\s*\.*", "", unchecked_code)

    processor = generate_USDA_code_keyword_processor()
    USDA_code = extract_USDA_code(processor, unchecked_code)
    return USDA_code


@cache
def generate_USDA_code_keyword_processor() -> KeywordProcessor:
    """Builds the KeyWordProcessor for USDA codes."""

    codes = text_file_iter(settings.OCR_USDA_CODE_FLASHTEXT_DATA_PATH)
    return generate_keyword_processor(codes)


def extract_USDA_code(processor: KeywordProcessor, text: str) -> str | None:
    """Given a string, returns the USDA code it contains or None"""
    USDA_code = None
    matches: list[tuple[str, str]] = processor.extract_keywords(text)  # type: ignore
    for USDA_code_keyword, _ in matches:
        USDA_code = USDA_code_keyword
        # Once we found a match we can return the code
        # as there should not be more than one match
        break
    return USDA_code


PACKAGER_CODE = {
    "fr_emb": [
        OCRRegex(
            # The 5-character city code is the INSEE code of the commune: Corsican
            # communes start with "2A" or "2B" instead of 2 digits (ex: EMB 2A004)
            re.compile(
                r"emb ?((?:\d ?\d|2 ?[ab]) ?\d ?\d ?\d) ?([a-z])?(?![a-z0-9])", re.I
            ),
            field=OCRField.full_text,
            processing_func=process_fr_emb_match,
        ),
    ],
    "fsc": [
        OCRRegex(
            re.compile(r"(?<!\w)fsc[^\w\r\n]? ?(c\d{6})(?!\d)", re.I),
            field=OCRField.full_text,
            processing_func=process_fsc_match,
        ),
    ],
    "eu_fr": [
        OCRRegex(
            re.compile(
                r"fr (\d{2,3}|2[ab])[\-\s.](\d{3})[\-\s.](\d{3}) (ce|ec)(?![a-z0-9])",
                re.I,
            ),
            field=OCRField.full_text_contiguous,
            processing_func=process_fr_packaging_match,
        ),
    ],
    "eu_de": [
        OCRRegex(
            re.compile(
                r"de (bb|be|bw|by|hb|he|hh|mv|ni|nw|rp|sh|sl|sn|st|th)[\-\s.](\d{1,5})[\-\s.] ?(eg|ec)(?![a-z0-9])",
                re.I,
            ),
            field=OCRField.full_text_contiguous,
            processing_func=process_de_packaging_match,
        ),
    ],
    "rspo": [
        OCRRegex(
            re.compile(r"(?<!\w)RSPO-\d{7}(?!\d)"),
            field=OCRField.full_text_contiguous,
        ),
    ],
    "fr_gluten": [
        OCRRegex(
            re.compile(r"(?<!\w)FR-\d{3}-\d{3}(?!\d)"),
            field=OCRField.full_text_contiguous,
        ),
    ],
    # Temporarily disable USDA extraction until the overmatching bug is fixed
    # "USDA": [
    #     # To match the USDA like "EST. 522"
    #     OCRRegex(
    #         re.compile(r"EST\.*\s*\d{1,5}[A-Z]{0,3}\.*"),
    #         field=OCRField.full_text_contiguous,
    #         processing_func=process_USDA_match_to_flashtext,
    #     ),
    #     # To match the USDA like "V34626"
    #     OCRRegex(
    #         re.compile(r"[A-Z]\d{1,5}[A-Z]?"),
    #         field=OCRField.full_text_contiguous,
    #         processing_func=process_USDA_match_to_flashtext,
    #     ),
    # ],
}


def find_packager_codes_regex(content: OCRResult | str) -> list[Prediction]:
    results: list[Prediction] = []

    for regex_code, regex_list in PACKAGER_CODE.items():
        for ocr_regex in regex_list:
            text = get_text(content, ocr_regex)

            if not text:
                continue

            for match in ocr_regex.regex.finditer(text):
                if ocr_regex.processing_func is None:
                    value = match.group(0)
                else:
                    value = ocr_regex.processing_func(match)

                if value is not None:
                    data: JSONType = {
                        "raw": match.group(0),
                        "type": regex_code,
                    }
                    if (
                        bounding_box := get_match_bounding_box(
                            content, match.start(), match.end()
                        )
                    ) is not None:
                        data["bounding_box_absolute"] = bounding_box

                    results.append(
                        Prediction(
                            value=value,
                            data=data,
                            type=PredictionType.packager_code,
                            automatic_processing=True,
                            predictor_version=PREDICTOR_VERSION,
                        )
                    )

    return results


@cache
def generate_fishing_code_keyword_processor() -> KeywordProcessor:
    codes = text_file_iter(settings.OCR_FISHING_FLASHTEXT_DATA_PATH)
    return generate_keyword_processor(f"{c.upper()}||{c}" for c in codes)


def extract_fishing_code(
    processor: KeywordProcessor, content: OCRResult | str
) -> list[Prediction]:
    predictions = []
    text = get_text(content)

    for (key, _), span_start, span_end in processor.extract_keywords(
        text, span_info=True
    ):
        match_str = text[span_start:span_end]
        data: JSONType = {"type": "fishing", "raw": match_str}
        if (
            bounding_box := get_match_bounding_box(content, span_start, span_end)
        ) is not None:
            data["bounding_box_absolute"] = bounding_box

        predictions.append(
            Prediction(
                type=PredictionType.packager_code,
                value=key,
                predictor="flashtext",
                data=data,
                automatic_processing=True,
                predictor_version=PREDICTOR_VERSION,
            )
        )

    return predictions


def find_packager_codes(content: OCRResult | str) -> list[Prediction]:
    predictions = find_packager_codes_regex(content)
    processor = generate_fishing_code_keyword_processor()
    predictions += extract_fishing_code(processor, content)
    return predictions
