import dataclasses
import functools
import logging
import re
import time
import typing
from collections import Counter
from pathlib import Path

import numpy as np
from openfoodfacts.ocr import OCRResult
from openfoodfacts.utils import load_json
from PIL import Image
from transformers import AutoProcessor, BatchEncoding, PreTrainedTokenizerBase
from tritonclient.grpc import service_pb2

from robotoff import settings
from robotoff.triton import (
    GRPCInferenceServiceStub,
    add_triton_infer_input_tensor,
    get_triton_inference_stub,
)
from robotoff.types import JSONType
from robotoff.utils.cache import function_cache_register

logger = logging.getLogger(__name__)
ml_metrics_logger = logging.getLogger("robotoff.ml_metrics")

MODEL_NAME = "nutrition_extractor"
MODEL_VERSION = f"{MODEL_NAME}-2.0"

# The tokenizer assets are stored in the model directory
MODEL_DIR = settings.TRITON_MODELS_DIR / f"{MODEL_NAME}/2/model.onnx"

# Maximum number of tokens (special tokens included) the LayoutLMv3 model can
# process in a single forward pass.
MAX_SEQ_LENGTH = 512
# Number of tokens shared by two consecutive windows when the input is longer
# than MAX_SEQ_LENGTH. The overlap makes sure that a nutrition table located at
# the boundary between two windows is fully visible in at least one of them.
WINDOW_STRIDE = 128


@dataclasses.dataclass
class NutrientPrediction:
    entity: str
    text: str
    value: str | None
    unit: str | None
    score: float
    start: int
    end: int
    char_start: int
    char_end: int


@dataclasses.dataclass
class NutritionEntities:
    raw: list[dict]
    aggregated: list[dict]
    postprocessed: list[dict]


@dataclasses.dataclass
class NutritionExtractionPrediction:
    nutrients: dict[str, NutrientPrediction]
    entities: NutritionEntities


def predict(
    image: Image.Image,
    ocr_result: OCRResult,
    model_version: str | None = None,
    triton_uri: str | None = None,
) -> NutritionExtractionPrediction | None:
    """Predict the nutrient values from an image and an OCR result.

    The function returns a `NutritionExtractionPrediction` object with the following
    fields:

    - `nutrients`: a dictionary mapping nutrient names to `NutrientPrediction` objects
    - `entities`: a `NutritionEntities` object containing the raw, aggregated and
        postprocessed entities

    If the OCR result does not contain any text annotation, the function returns
    `None`.

    :param image: the *original* image (not resized)
    :param ocr_result: the OCR result
    :param model_version: the version of the model to use, defaults to None (latest)
    :param triton_uri: the URI of the Triton Inference Server, if not provided, the
        default value from settings is used (settings.TRITON_URI_NUTRITION_EXTRACTOR).
    :return: a `NutritionExtractionPrediction` object
    """
    start_time = time.monotonic()
    id2label = get_id2label(MODEL_DIR)
    processor = get_processor(MODEL_DIR)

    preprocess_result = preprocess(image, ocr_result, processor)

    if preprocess_result is None:
        return None

    words, char_offsets, _, batch_encoding = preprocess_result
    ml_metrics_logger.info(
        "Preprocessing time for %s: %ss", MODEL_NAME, time.monotonic() - start_time
    )

    start_time = time.monotonic()
    triton_stub = get_triton_inference_stub(
        triton_uri or settings.TRITON_URI_NUTRITION_EXTRACTOR
    )
    # If the input is longer than MAX_SEQ_LENGTH tokens, the tokenizer splits it
    # into several overlapping windows (one row per window). Inputs that fit in a
    # single window produce exactly one row, as before.
    num_windows = len(batch_encoding.input_ids)
    # With `return_overflowing_tokens=True`, the processor returns the pixel values
    # as a Python list (one image per window): convert it to a numpy array so that
    # it can be sliced and sent to Triton.
    pixel_values = np.asarray(batch_encoding.pixel_values)
    window_logits = []
    for window_index in range(num_windows):
        # The processor duplicates the image for each overflowing window, but we
        # fall back to the first image if it does not.
        pixel_index = window_index if window_index < len(pixel_values) else 0
        logits = send_infer_request(
            input_ids=batch_encoding.input_ids[window_index : window_index + 1],
            attention_mask=batch_encoding.attention_mask[
                window_index : window_index + 1
            ],
            bbox=batch_encoding.bbox[window_index : window_index + 1],
            pixel_values=pixel_values[pixel_index : pixel_index + 1],
            model_name=MODEL_NAME,
            triton_stub=triton_stub,
            model_version=model_version,
        )
        window_logits.append(logits[0])
    ml_metrics_logger.info(
        "Inference time for %s (%d window(s)): %ss",
        MODEL_NAME,
        num_windows,
        time.monotonic() - start_time,
    )

    start_time = time.monotonic()
    results = postprocess(
        np.stack(window_logits), words, char_offsets, batch_encoding, id2label
    )
    ml_metrics_logger.info(
        "Post-processing time for %s: %ss", MODEL_NAME, time.monotonic() - start_time
    )
    return results


def preprocess(
    image: Image.Image, ocr_result: OCRResult, processor
) -> (
    tuple[
        list[str], list[tuple[int, int]], list[tuple[int, int, int, int]], BatchEncoding
    ]
    | None
):
    """Preprocess an image and OCR result for the LayoutLMv3 model.

    The *original* image must be provided, as we use the image size to normalize
    the bounding boxes.

    The function returns a tuple containing the following elements:

    - `words`: a list of words
    - `char_offsets`: a list of character offsets
    - `bboxes`: a list of bounding boxes
    - `batch_encoding`: the BatchEncoding returned by the tokenizer

    If the OCR result does not contain any text annotation, the function returns
    `None`.

    :param image: the original image
    :param ocr_result: the OCR result
    :param processor: the LaymoutLM processor
    :return: a tuple containing the words, character offsets, bounding boxes and
        BatchEncoding
    """
    if not ocr_result.full_text_annotation:
        return None

    words = []
    char_offsets = []
    bboxes = []

    if image.mode != "RGB":
        image = image.convert("RGB")

    width, height = image.size
    for page in ocr_result.full_text_annotation.pages:
        for block in page.blocks:
            for paragraph in block.paragraphs:
                for word in paragraph.words:
                    words.append(word.text)
                    char_offsets.append((word.start_idx, word.end_idx))
                    vertices = word.bounding_poly.vertices
                    # LayoutLM requires an integer between 0 and 1000 (excluded)
                    # for the dataset
                    x_min = int(min(v[0] for v in vertices) * 1000 / width)
                    x_max = int(max(v[0] for v in vertices) * 1000 / width)
                    y_min = int(min(v[1] for v in vertices) * 1000 / height)
                    y_max = int(max(v[1] for v in vertices) * 1000 / height)
                    bboxes.append(
                        (
                            max(0, min(999, x_min)),
                            max(0, min(999, y_min)),
                            max(0, min(999, x_max)),
                            max(0, min(999, y_max)),
                        )
                    )

    # Inputs longer than MAX_SEQ_LENGTH tokens are split into overlapping windows
    # (see https://github.com/openfoodfacts/robotoff/issues/1617) instead of
    # being truncated, so that the nutrition table is never silently dropped.
    # `padding=True` is a no-op when there is a single window, and pads the
    # last (shorter) window otherwise so that all windows can be stacked.
    batch_encoding = processor(
        [image],
        [words],
        boxes=[bboxes],
        truncation=True,
        max_length=MAX_SEQ_LENGTH,
        stride=WINDOW_STRIDE,
        return_overflowing_tokens=True,
        padding=True,
        return_tensors="np",
        return_offsets_mapping=True,
        return_special_tokens_mask=True,
    )
    return words, char_offsets, bboxes, batch_encoding


def postprocess(
    logits: np.ndarray,
    words: list[str],
    char_offsets: list[tuple[int, int]],
    batch_encoding: BatchEncoding,
    id2label: dict[int, str],
) -> NutritionExtractionPrediction:
    """Postprocess the model output to extract the nutrient predictions.

    The function returns a `NutritionExtractionPrediction` object with the following
    fields:

    - `nutrients`: a dictionary mapping nutrient names to `NutrientPrediction` objects
    - `entities`: a `NutritionEntities` object containing the raw, aggregated and
        postprocessed entities

    :param logits: the predicted logits, either of shape (num_tokens, num_labels)
        for a single window, or (num_windows, num_tokens, num_labels) when the
        input was split into several overlapping windows
    :param words: the words corresponding to the input
    :param char_offsets: the character offsets of the words
    :param batch_encoding: the BatchEncoding returned by the tokenizer
    :param id2label: a dictionary mapping label IDs to label names
    :return: a `NutritionExtractionPrediction` object
    """
    if logits.ndim == 2:
        logits = logits[np.newaxis, ...]
    pre_entities = merge_window_pre_entities(
        [
            gather_pre_entities(
                window_logits,
                words,
                char_offsets,
                batch_encoding,
                id2label,
                window_index=window_index,
            )
            for window_index, window_logits in enumerate(logits)
        ]
    )
    aggregated_entities = aggregate_entities(pre_entities)
    postprocessed_entities = postprocess_aggregated_entities(aggregated_entities)
    return NutritionExtractionPrediction(
        nutrients={
            entity["entity"]: NutrientPrediction(
                **{k: v for k, v in entity.items() if k != "valid"}
            )
            for entity in postprocessed_entities
            if entity["valid"]
        },
        entities=NutritionEntities(
            raw=pre_entities,
            aggregated=aggregated_entities,
            postprocessed=postprocessed_entities,
        ),
    )


@typing.no_type_check
def gather_pre_entities(
    logits: np.ndarray,
    words: list[str],
    char_offsets: list[tuple[int, int]],
    batch_encoding: BatchEncoding,
    id2label: dict[int, str],
    window_index: int = 0,
) -> list[JSONType]:
    """Gather the pre-entities extracted by the model.

    This function takes as input the predicted logits returned by the model and
    additional preprocessing outputs (words, char_offsets, batch_encoding) and returns a
    list of pre-entities with the following fields:

    - `word`: the word corresponding to the entity (string)
    - `entity`: the entity type (string, ex: "ENERGY_KCAL_100G")
    - `score`: the score of the entity (float)
    - `index`: the index of the word in the input
    - `char_start`: the character start index of the entity
    - `char_end`: the character end index of the entity

    :param logits: the predicted logits
    :param words: the words corresponding to the input
    :param char_offsets: the character offsets of the words
    :param batch_encoding: the BatchEncoding returned by the tokenizer
    :param id2label: a dictionary mapping label IDs to label names
    :param window_index: the index of the window (row of the batch encoding)
        the logits belong to, 0 if the input was not split into several windows
    :return: a list of pre-entities. Each pre-entity also has an internal
        `edge_distance` field (the distance in tokens between the word and the
        closest edge of the window), used by `merge_window_pre_entities`.
    """
    special_tokens_mask = batch_encoding.special_tokens_mask[window_index]
    # Number of real (non-padding) tokens in the window
    num_window_tokens = int(np.sum(batch_encoding.attention_mask[window_index]))

    maxes = np.max(logits, axis=-1, keepdims=True)
    shifted_exp = np.exp(logits - maxes)
    scores = shifted_exp / shifted_exp.sum(axis=-1, keepdims=True)
    label_ids = logits.argmax(axis=-1)

    pre_entities = []
    previous_word_id = None
    word_ids = batch_encoding.word_ids(batch_index=window_index)

    for idx in range(len(scores)):
        # idx may be out of bounds if the input_ids are padded
        # word_id corresponds to the index of the input words, while
        # idx is the index of the token. A word can have multiple tokens
        # if it is split into subwords.
        word_id = word_ids[idx] if idx < len(word_ids) else None
        # Filter special_tokens (BOS, EOS, PAD)
        if special_tokens_mask[idx]:
            previous_word_id = word_id
            continue

        # The token is a subword if it has the same word_id as the previous token
        is_subword = word_id == previous_word_id
        if int(batch_encoding.input_ids[window_index, idx]) == 3:  # unknown token
            is_subword = False

        if is_subword:
            # If the token is a subword, we skip it
            # The entity will be attached to the first token of the word
            # and the score will be the score of the first token
            continue

        previous_word_id = word_id

        # TODO(raphael): there is a possible indexing bug here highlighted by
        # mypy, check this
        word = words[word_id]
        label_id = label_ids[idx]
        score = float(scores[idx, label_id])
        label = id2label[label_id]
        # As the entities are very short (< 3 tokens most of the time) and as
        # two entities with the same label are in practice never adjacent,
        # we simplify the schema by ignoring the B- and I- prefix.
        # It simplifies processing and makes it more robust against model
        # prefix mis-predictions.
        entity = label.split("-", maxsplit=1)[-1]

        pre_entity = {
            "word": word,
            "entity": entity,
            "score": score,
            "index": word_id,
            "char_start": char_offsets[word_id][0],
            "char_end": char_offsets[word_id][1],
            "edge_distance": min(idx, num_window_tokens - 1 - idx),
        }
        pre_entities.append(pre_entity)
    return pre_entities


def merge_window_pre_entities(
    window_pre_entities: list[list[JSONType]],
) -> list[JSONType]:
    """Merge the pre-entities gathered from several overlapping windows.

    When the input is longer than the model maximum sequence length, it is split
    into overlapping windows, so words located in the overlap get one prediction
    per window. The model sees less context for tokens close to the edge of a
    window, so for each word we keep the prediction from the window where the word
    is the furthest from the edge (ties are resolved in favor of the first
    window).

    The returned pre-entities are sorted by word index (as expected by
    `aggregate_entities`), contain each word at most once and don't contain the
    internal `edge_distance` field anymore.

    :param window_pre_entities: the pre-entities of each window, in window order
        (see `gather_pre_entities`)
    :return: the merged list of pre-entities
    """
    best_by_word_index: dict[int, JSONType] = {}
    for pre_entities in window_pre_entities:
        for pre_entity in pre_entities:
            word_index = pre_entity["index"]
            current = best_by_word_index.get(word_index)
            if current is None or pre_entity.get("edge_distance", 0) > current.get(
                "edge_distance", 0
            ):
                best_by_word_index[word_index] = pre_entity

    merged = []
    for word_index in sorted(best_by_word_index):
        pre_entity = dict(best_by_word_index[word_index])
        pre_entity.pop("edge_distance", None)
        merged.append(pre_entity)
    return merged


def aggregate_entities(pre_entities: list[JSONType]) -> list[JSONType]:
    """Aggregate the entities extracted by the model.

    This function takes as input the list of pre-entities (see the
    `gather_pre_entities` function) and aggregate them into entities with the
    following fields:

    - `entity`: the entity type (string, ex: "ENERGY_KCAL_100G")
    - `words`: the words forming the entity (list of strings)
    - `score`: the score of the entity (float), we use the score of the first token
    - `start`: the token start index of the entity
    - `end`: the token end index of the entity
    - `char_start`: the character start index of the entity
    - `char_end`: the character end index of the entity

    The entities are aggregated by grouping consecutive tokens with the same entity
    type.
    """
    entities = []

    current_entity = None
    for pre_entity in pre_entities:
        if pre_entity["entity"] == "O":
            if current_entity is not None:
                entities.append(current_entity)
                current_entity = None
            continue

        if current_entity is None:
            current_entity = {
                "entity": pre_entity["entity"],
                "words": [pre_entity["word"]],
                # We use the score of the first word as the score of the entity
                "score": pre_entity["score"],
                "start": pre_entity["index"],
                "end": pre_entity["index"] + 1,
                "char_start": pre_entity["char_start"],
                "char_end": pre_entity["char_end"],
            }
            continue

        if current_entity["entity"] == pre_entity["entity"]:
            current_entity["words"].append(pre_entity["word"])
            current_entity["end"] = pre_entity["index"] + 1
            current_entity["char_end"] = pre_entity["char_end"]
            continue

        # If we reach this point, the entity has changed
        entities.append(current_entity)
        current_entity = {
            "entity": pre_entity["entity"],
            "words": [pre_entity["word"]],
            "score": pre_entity["score"],
            "start": pre_entity["index"],
            "end": pre_entity["index"] + 1,
            "char_start": pre_entity["char_start"],
            "char_end": pre_entity["char_end"],
        }

    if current_entity is not None:
        entities.append(current_entity)

    return entities


def postprocess_aggregated_entities(
    aggregated_entities: list[JSONType],
) -> list[JSONType]:
    """Postprocess the aggregated entities to extract the nutrient values.

    This function takes as input the list of aggregated entities (see the
    `aggregate_entities` function) and add the following fields to each entity:

    - `value`: the nutrient value (string, ex: "12.5")
    - `unit`: the nutrient unit (string, ex: "g")
    - `valid`: a boolean indicating whether the entity is valid or not
    - `invalid_reason`: a string indicating the reason why the entity is invalid
    - `text`: the text of the entity

    The field `words` is removed from the aggregated entities.

    Some additional postprocessing steps are also performed to try to fix specific
    errors:

    - The OCR engine can split incorrectly tokens for energy nutrients
    - The OCR engine can fail to detect the word corresponding to the unit after the
      value
    - The OCR mistakenly detected the 'g' unit as a '9'
    """
    postprocessed_entities = []

    for entity in aggregated_entities:
        postprocessed_entity = postprocess_aggregated_entities_single(entity)
        postprocessed_entities.append(postprocessed_entity)

    entity_type_multiple = set(
        entity
        for entity, count in Counter(
            entity["entity"] for entity in postprocessed_entities
        ).items()
        if count > 1
    )
    for postprocessed_entity in postprocessed_entities:
        if postprocessed_entity["entity"] in entity_type_multiple:
            postprocessed_entity["valid"] = False
            postprocessed_entity["invalid_reason"] = "multiple_entities"

    return postprocessed_entities


SERVING_SIZE_MISSING_G = re.compile(r"([0-9]+[,.]?[0-9]*)\s*9")


def postprocess_aggregated_entities_single(entity: JSONType) -> JSONType:
    """Postprocess a single aggregated entity and return an entity with the extracted
    information. This is the first step in the postprocessing of aggregated entities.

    For each aggregated entity, we return the following fields:

    - `value`: the nutrient value (string, ex: "12.5")
    - `unit`: the nutrient unit (string, ex: "g")
    - `valid`: a boolean indicating whether the entity is valid or not
    - `text`: the text of the entity

    The field `words` is removed from the aggregated entities.

    Some additional postprocessing steps are also performed to try to fix specific
    errors:

    - The OCR engine can split incorrectly tokens for energy nutrients
    - The OCR engine can fail to detect the word corresponding to the unit after the
      value
    - The OCR mistakenly detected the 'g' unit as a '9'
    """
    words = [word.strip().strip("()/") for word in entity["words"]]
    entity_label = entity["entity"].lower()

    if entity_label == "serving_size":
        entity_base = None
        entity_per = None
        full_entity_label = entity_label
    else:
        # Reformat the nutrient name so that it matches Open Food Facts format
        # Ex: "ENERGY_KCAL_100G" -> "energy-kcal_100g"
        entity_base, entity_per = entity_label.rsplit("_", 1)
        entity_base = entity_base.replace("_", "-")
        full_entity_label = f"{entity_base}_{entity_per}"

    if entity_label.startswith("energy_"):
        # Due to incorrect token split by the OCR, the unit (kcal or kj) can be
        # attached to the next token.
        # Ex: "525 kJ/126 kcal" is often tokenized into ["525", "kJ/"126", "kcal"]
        # We handle this case here.
        if len(words[0]) > 3 and words[0][:3].lower() == "kj/":
            words[0] = words[0][3:]

    words_str = " ".join(words)
    value = None
    unit = None
    is_valid = True

    if entity_label == "serving_size":
        value = words_str
        # Sometimes the unit 'g' in the `serving_size is detected as a '9'
        # In such cases, we replace the '9' with 'g'
        match = SERVING_SIZE_MISSING_G.match(value)
        if match:
            value = f"{match.group(1)} g"
    elif words_str in ("trace", "traces"):
        value = "traces"
    else:
        value, unit, is_valid = match_nutrient_value(words_str, entity_label)

    return {
        "entity": full_entity_label,
        "text": words_str,
        "value": value,
        "unit": unit,
        "score": entity["score"],
        "start": entity["start"],
        "end": entity["end"],
        "char_start": entity["char_start"],
        "char_end": entity["char_end"],
        "valid": is_valid,
    }


# We match "O" to handle the case where the OCR engine failed to
# recognize correctly "0" (zero) and uses "O" (letter O) instead
NUTRIENT_VALUE_REGEX = re.compile(
    r"(< ?)?((?:[0-9]+[,.]?[0-9]*)|O) ?(g|mg|µg|mcg|kj|kcal)?", re.I
)


# Energy values in kJ often have a thousands separator (a dot, a comma, a space or an
# apostrophe, depending on the country). Ex: "1.504 kJ", "1 504 kJ".
ENERGY_THOUSANDS_SEPARATOR_REGEX = re.compile(
    r"(?<!\d)(?<!\d[.,])([1-9])[ .,'’](\d{3})(?!\d)"
)


def match_nutrient_value(
    words_str: str, entity_label: str
) -> tuple[str | None, str | None, bool]:
    """From an entity label and the words forming the entity, extract the nutrient
    value, the unit and a boolean indicating whether the entity is valid or not.

    The function returns a tuple containing the following elements:

    - `value`: the nutrient value (string, ex: "12.5")
    - `unit`: the nutrient unit (string, ex: "g")
    - `is_valid`: a boolean indicating whether the entity is valid or not

    Currently, the only invalid entities are energy entities with a unit that does not
    match the entity label (ex: "energy_kcal_100g" with a unit of "kJ").

    In case we could not extract the nutrient value, the function returns `None` for the
    value and the unit and `False` for the validity.
    Otherwise, the value is never null but the unit can be null if the OCR engine didn't
    detect the unit after the value.

    :param words_str: the words forming the entity
    :param entity_label: the entity label
    :return: a tuple containing the value, the unit and a boolean indicating whether the
        entity is valid or not
    """
    if entity_label.startswith("energy_kj"):
        # Remove the thousands separator: "1.504 kJ" -> "1504 kJ"
        words_str = ENERGY_THOUSANDS_SEPARATOR_REGEX.sub(r"\1\2", words_str)

    match = NUTRIENT_VALUE_REGEX.search(words_str)

    if not match:
        logger.warning("Could not extract nutrient value from %s", words_str)
        return None, None, False

    prefix = match.group(1)
    value = match.group(2).replace(",", ".")
    is_valid = True

    if value in ("O", "o"):
        # The OCR engine failed to recognize correctly "0" (zero) and uses
        # "O" (letter O) instead
        value = "0"
    unit = match.group(3)
    # Unit can be none if the OCR engine didn't detect the unit after the
    # value as a word
    if unit is None:
        if entity_label.startswith("energy_"):
            # Due to incorrect splitting by OCR engine, we don't necessarily
            # have a unit for energy, but as the entity can only have a
            # single unit (kcal or kJ), we infer the unit from the entity
            # name
            # `entity_label` is in the form "energy_kcal_100g", so we can
            # extract the unit from the 2nd part (index 1) of the entity name
            unit = entity_label.split("_")[1].lower()
        if any(
            entity_label.startswith(target)
            for target in (
                "proteins",
                "sugars",
                "carbohydrates",
                "fat",
                "fiber",
                "salt",
                # we use "_" here as separator as '-' is only used in
                # Product Opener, the label names are all separated by '_'
                "saturated_fat",
                "added_sugars",
                "trans_fat",
            )
        ) and (
            value in ("08", "09")
            or (
                len(value) > 2
                and "." not in value
                and (value.endswith("8") or (value.endswith("9")))
            )
            or (value.endswith("8") and "." in value and not value.endswith(".8"))
            or (value.endswith("9") and "." in value and not value.endswith(".9"))
        ):
            unit = "g"
            value = value[:-1]
    else:
        unit = unit.lower()
        if unit == "mcg":
            unit = "µg"

        if (entity_label.startswith("energy_kcal") and unit != "kcal") or (
            entity_label.startswith("energy_kj") and unit != "kj"
        ):
            # The unit should always be "kcal" for "energy_kcal_100g"
            # and "kJ" for "energy_kj_100g", mark the entity as invalid
            is_valid = False

        # Check the reverse: kcal/kj units should only be used for energy entities
        if (unit == "kcal" and not entity_label.startswith("energy_kcal")) or (
            unit == "kj" and not entity_label.startswith("energy_kj")
        ):
            # Energy units should only be used for energy entities
            # (e.g., sodium_100g should not have kcal as unit)
            is_valid = False

    if prefix is not None:
        value = f"{prefix.strip()} {value}"

    return value, unit, is_valid


@functools.cache
def get_processor(model_dir: Path) -> PreTrainedTokenizerBase:
    """Return the processor located in `model_dir`.

    The processor is only loaded once and then cached in memory.

    :param model_dir: the model directory
    :return: the processor
    """
    return AutoProcessor.from_pretrained(model_dir)


@functools.cache
def get_id2label(model_dir: Path) -> dict[int, str]:
    """Return a dictionary mapping label IDs to labels for a model located in
    `model_dir`."""
    config_path = model_dir / "config.json"

    if not config_path.exists():
        raise ValueError(f"Model config not found in {model_dir}")

    id2label = typing.cast(dict, load_json(config_path))["id2label"]
    return {int(k): v for k, v in id2label.items()}


def send_infer_request(
    input_ids: np.ndarray,
    attention_mask: np.ndarray,
    bbox: np.ndarray,
    pixel_values: np.ndarray,
    model_name: str,
    triton_stub: GRPCInferenceServiceStub,
    model_version: str | None = None,
) -> np.ndarray:
    """Send a NER infer request to the Triton inference server.

    The first dimension of `input_ids` and `attention_mask` must be the batch
    dimension. This function returns the predicted logits.

    :param input_ids: input IDs, generated using the transformers tokenizer.
    :param attention_mask: attention mask, generated using the transformers
        tokenizer.
    :param bbox: bounding boxes of the tokens, generated using the transformers
        tokenizer.
    :param pixel_values: pixel values of the image, generated using the
        transformers tokenizer.
    :param model_name: the name of the model to use
    :param model_version: version of the model model to use, defaults to None (latest).
    :return: the predicted logits
    """
    request = build_triton_request(
        input_ids=input_ids,
        attention_mask=attention_mask,
        bbox=bbox,
        pixel_values=pixel_values,
        model_name=model_name,
        model_version=model_version,
    )
    response = triton_stub.ModelInfer(request)
    num_tokens = response.outputs[0].shape[1]
    num_labels = response.outputs[0].shape[2]
    return np.frombuffer(
        response.raw_output_contents[0],
        dtype=np.float32,
    ).reshape((len(input_ids), num_tokens, num_labels))


def build_triton_request(
    input_ids: np.ndarray,
    attention_mask: np.ndarray,
    bbox: np.ndarray,
    pixel_values: np.ndarray,
    model_name: str,
    model_version: str | None = None,
):
    """Build a Triton ModelInferRequest gRPC request for LayoutLMv3 models.

    :param input_ids: input IDs, generated using the transformers tokenizer.
    :param attention_mask: attention mask, generated using the transformers
        tokenizer.
    :param bbox: bounding boxes of the tokens, generated using the transformers
        tokenizer.
    :param pixel_values: pixel values of the image, generated using the
        transformers tokenizer.
    :param model_name: the name of the model to use.
    :param model_version: version of the model model to use, defaults to None (latest).
    :return: the gRPC ModelInferRequest
    """
    request = service_pb2.ModelInferRequest()
    request.model_name = model_name

    if model_version:
        request.model_version = model_version

    add_triton_infer_input_tensor(request, "input_ids", input_ids, "INT64")
    add_triton_infer_input_tensor(request, "attention_mask", attention_mask, "INT64")
    add_triton_infer_input_tensor(request, "bbox", bbox, "INT64")
    add_triton_infer_input_tensor(request, "pixel_values", pixel_values, "FP32")

    return request


function_cache_register.register(get_processor)
function_cache_register.register(get_id2label)
