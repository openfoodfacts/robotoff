from unittest.mock import MagicMock

import numpy as np
import pytest
from openfoodfacts.ocr import OCRResult
from PIL import Image
from tokenizers import Tokenizer, models, pre_tokenizers
from transformers import (
    LayoutLMv3ImageProcessor,
    LayoutLMv3Processor,
    LayoutLMv3TokenizerFast,
)

from robotoff.prediction.nutrition_extraction import (
    MAX_BATCH_SIZE,
    aggregate_entities,
    gather_pre_entities,
    match_nutrient_value,
    postprocess,
    postprocess_aggregated_entities,
    postprocess_aggregated_entities_single,
    predict,
    preprocess,
    send_infer_request,
)


class TestProcessAggregatedEntities:
    def test_postprocess_aggregated_entities_single_entity(self):
        aggregated_entities = [
            {
                "entity": "ENERGY_KCAL_100G",
                "words": ["525", "kcal"],
                "score": 0.99,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 7,
            }
        ]
        expected_output = [
            {
                "entity": "energy-kcal_100g",
                "text": "525 kcal",
                "value": "525",
                "unit": "kcal",
                "score": 0.99,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 7,
                "valid": True,
            }
        ]
        assert postprocess_aggregated_entities(aggregated_entities) == expected_output

    def test_postprocess_aggregated_entities_multiple_entities(self):
        aggregated_entities = [
            {
                "entity": "ENERGY_KCAL_100G",
                "words": ["525", "kcal"],
                "score": 0.99,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 7,
            },
            {
                "entity": "ENERGY_KCAL_100G",
                "words": ["126", "kcal"],
                "score": 0.95,
                "start": 3,
                "end": 5,
                "char_start": 8,
                "char_end": 15,
            },
        ]
        expected_output = [
            {
                "entity": "energy-kcal_100g",
                "text": "525 kcal",
                "value": "525",
                "unit": "kcal",
                "score": 0.99,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 7,
                "valid": False,
                "invalid_reason": "multiple_entities",
            },
            {
                "entity": "energy-kcal_100g",
                "text": "126 kcal",
                "value": "126",
                "unit": "kcal",
                "score": 0.95,
                "start": 3,
                "end": 5,
                "char_start": 8,
                "char_end": 15,
                "valid": False,
                "invalid_reason": "multiple_entities",
            },
        ]
        assert postprocess_aggregated_entities(aggregated_entities) == expected_output

    def test_postprocess_aggregated_entities_no_value(self):
        aggregated_entities = [
            {
                "entity": "SATURATED_FAT_SERVING",
                "words": ["fat"],
                "score": 0.85,
                "start": 0,
                "end": 1,
                "char_start": 0,
                "char_end": 3,
            }
        ]
        expected_output = [
            {
                "entity": "saturated-fat_serving",
                "text": "fat",
                "value": None,
                "unit": None,
                "score": 0.85,
                "start": 0,
                "end": 1,
                "char_start": 0,
                "char_end": 3,
                "valid": False,
            }
        ]
        assert postprocess_aggregated_entities(aggregated_entities) == expected_output

    def test_postprocess_aggregated_entities_trace_value(self):
        aggregated_entities = [
            {
                "entity": "SALT_SERVING",
                "words": ["trace"],
                "score": 0.90,
                "start": 0,
                "end": 1,
                "char_start": 0,
                "char_end": 5,
            }
        ]
        expected_output = [
            {
                "entity": "salt_serving",
                "text": "trace",
                "value": "traces",
                "unit": None,
                "score": 0.90,
                "start": 0,
                "end": 1,
                "char_start": 0,
                "char_end": 5,
                "valid": True,
            }
        ]
        assert postprocess_aggregated_entities(aggregated_entities) == expected_output

    def test_postprocess_aggregated_entities_serving_size(self):
        aggregated_entities = [
            {
                "entity": "SERVING_SIZE",
                "words": ["25", "g"],
                "score": 0.95,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 5,
            }
        ]
        expected_output = [
            {
                "entity": "serving_size",
                "text": "25 g",
                "value": "25 g",
                "unit": None,
                "score": 0.95,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 5,
                "valid": True,
            }
        ]
        assert postprocess_aggregated_entities(aggregated_entities) == expected_output

    def test_postprocess_aggregated_entities_mcg(self):
        aggregated_entities = [
            {
                "entity": "SALT_100G",
                "words": ["1.2", "mcg"],
                "score": 0.95,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 7,
            }
        ]
        expected_output = [
            {
                "entity": "salt_100g",
                "text": "1.2 mcg",
                "value": "1.2",
                "unit": "µg",
                "score": 0.95,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 7,
                "valid": True,
            }
        ]
        assert postprocess_aggregated_entities(aggregated_entities) == expected_output

    def test_postprocess_aggregated_entities_merged_kcal_kj(self):
        aggregated_entities = [
            {
                "entity": "ENERGY_KJ_100G",
                "words": ["525"],
                "score": 0.99,
                "start": 0,
                "end": 1,
                "char_start": 0,
                "char_end": 3,
            },
            {
                "entity": "ENERGY_KCAL_100G",
                "words": ["kj/126", "kcal"],
                "score": 0.99,
                "start": 1,
                "end": 3,
                "char_start": 4,
                "char_end": 15,
            },
        ]
        expected_output = [
            {
                "entity": "energy-kj_100g",
                "text": "525",
                "value": "525",
                "unit": "kj",
                "score": 0.99,
                "start": 0,
                "end": 1,
                "char_start": 0,
                "char_end": 3,
                "valid": True,
            },
            {
                "entity": "energy-kcal_100g",
                "text": "126 kcal",
                "value": "126",
                "unit": "kcal",
                "score": 0.99,
                "start": 1,
                "end": 3,
                "char_start": 4,
                "char_end": 15,
                "valid": True,
            },
        ]
        assert postprocess_aggregated_entities(aggregated_entities) == expected_output


class TestAggregateEntities:
    def test_aggregate_entities_single_entity(self):
        pre_entities = [
            {
                "entity": "ENERGY_KCAL_100G",
                "word": "525",
                "score": 0.99,
                "index": 0,
                "char_start": 0,
                "char_end": 3,
            },
            {
                "entity": "ENERGY_KCAL_100G",
                "word": "KJ",
                "score": 0.99,
                "index": 1,
                "char_start": 4,
                "char_end": 6,
            },
            {
                "entity": "O",
                "word": "matières",
                "score": 0.99,
                "index": 2,
                "char_start": 7,
                "char_end": 15,
            },
        ]
        expected_output = [
            {
                "entity": "ENERGY_KCAL_100G",
                "words": ["525", "KJ"],
                "score": 0.99,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 6,
            }
        ]
        assert aggregate_entities(pre_entities) == expected_output

    def test_aggregate_entities_multiple_entities(self):
        pre_entities = [
            {
                "entity": "SALT_SERVING",
                "word": "0.1",
                "score": 0.99,
                "index": 0,
                "char_start": 0,
                "char_end": 3,
            },
            {
                "entity": "SALT_SERVING",
                "word": "g",
                "score": 0.99,
                "index": 1,
                "char_start": 4,
                "char_end": 5,
            },
            {
                "entity": "PROTEINS_SERVING",
                "word": "101",
                "score": 0.93,
                "index": 2,
                "char_start": 6,
                "char_end": 9,
            },
            {
                "entity": "O",
                "word": "portion",
                "score": 0.99,
                "index": 3,
                "char_start": 10,
                "char_end": 17,
            },
            {
                "entity": "CARBOHYDRATES_SERVING",
                "word": "126",
                "score": 0.91,
                "index": 4,
                "char_start": 18,
                "char_end": 21,
            },
            {
                "entity": "CARBOHYDRATES_SERVING",
                "word": "g",
                "score": 0.95,
                "index": 5,
                "char_start": 22,
                "char_end": 23,
            },
        ]
        expected_output = [
            {
                "entity": "SALT_SERVING",
                "words": ["0.1", "g"],
                "score": 0.99,
                "start": 0,
                "end": 2,
                "char_start": 0,
                "char_end": 5,
            },
            {
                "entity": "PROTEINS_SERVING",
                "words": ["101"],
                "score": 0.93,
                "start": 2,
                "end": 3,
                "char_start": 6,
                "char_end": 9,
            },
            {
                "entity": "CARBOHYDRATES_SERVING",
                "words": ["126", "g"],
                "score": 0.91,
                "start": 4,
                "end": 6,
                "char_start": 18,
                "char_end": 23,
            },
        ]
        assert aggregate_entities(pre_entities) == expected_output


@pytest.mark.parametrize(
    "words_str,entity_label,expected_output",
    [
        ("525 kcal", "energy_kcal_100g", ("525", "kcal", True)),
        ("525 kj", "energy_kj_100g", ("525", "kj", True)),
        # Thousands separators are removed for energy in kJ
        ("1.504 kJ", "energy_kj_100g", ("1504", "kj", True)),
        ("1 504 kJ", "energy_kj_100g", ("1504", "kj", True)),
        ("1.504,8 kJ", "energy_kj_100g", ("1504.8", "kj", True)),
        # but not when the digits aren't a thousands group
        ("150.4 kJ", "energy_kj_100g", ("150.4", "kj", True)),
        ("25 g", "proteins_serving", ("25", "g", True)),
        # Check that the prefix is correctly detected and formatted
        ("<0.5 g", "salt_serving", ("< 0.5", "g", True)),
        ("< 0.5 g", "salt_serving", ("< 0.5", "g", True)),
        # Invalid value
        ("ababa", "proteins_serving", (None, None, False)),
        # Missing unit and value ends with '9' -> infer 'g' as unit and delete '9' digit
        ("25.49", "proteins_serving", ("25.4", "g", True)),
        # Missing unit and value ends with '9', but as only decimal -> keep as it
        ("25.9", "proteins_serving", ("25.9", None, True)),
        # Missing unit and value ends with '9' but not in target entity list
        ("25.9", "iron_100g", ("25.9", None, True)),
        ("O g", "salt_100g", ("0", "g", True)),
        ("o mg", "sodium_100g", ("0", "mg", True)),
        ("O", "salt_100g", ("0", None, True)),
        # Missing unit and value ends with '9' or '8'
        ("0.19", "saturated_fat_100g", ("0.1", "g", True)),
        ("0,18", "saturated_fat_100g", ("0.1", "g", True)),
        ("08", "saturated_fat_100g", ("0", "g", True)),
        ("09", "salt_100g", ("0", "g", True)),
        # Missing unit but value does not end with '8' or '9'
        ("091", "proteins_100g", ("091", None, True)),
        ("219", "proteins_100g", ("21", "g", True)),
        ("318", "carbohydrates_100g", ("31", "g", True)),
        ("105", "proteins_100g", ("105", None, True)),
        # For energy, if unit is not the same as the one indicated in the entity label,
        # mark as invalid
        ("525 kcal", "energy_kj_100g", ("525", "kcal", False)),
        ("525 g", "energy_kcal_100g", ("525", "g", False)),
        ("525 kJ", "energy_kcal_100g", ("525", "kj", False)),
        ("525 g", "energy_kj_100g", ("525", "g", False)),
        # Reverse: kcal/kj units should only be used for energy entities
        ("66.3 kcal", "sodium_100g", ("66.3", "kcal", False)),
        ("100 kcal", "proteins_100g", ("100", "kcal", False)),
        ("200 kj", "carbohydrates_100g", ("200", "kj", False)),
        ("50 kcal", "salt_100g", ("50", "kcal", False)),
        ("75 kJ", "fat_100g", ("75", "kj", False)),
        # Prefix "<" must be applied after "O" normalization and the 8/9 unit heuristic
        ("< 8", "fat_100g", ("< 8", None, True)),
        ("<8", "sugars_100g", ("< 8", None, True)),
        ("< 9", "proteins_100g", ("< 9", None, True)),
        ("< 18", "fat_100g", ("< 18", None, True)),
        ("< 19", "carbohydrates_100g", ("< 19", None, True)),
        ("< 08", "saturated_fat_100g", ("< 0", "g", True)),
        ("<09", "salt_100g", ("< 0", "g", True)),
        ("< 0.59", "saturated_fat_100g", ("< 0.5", "g", True)),
        ("< 219", "proteins_100g", ("< 21", "g", True)),
        ("< 0.8", "fat_100g", ("< 0.8", None, True)),
        ("<O g", "sugars_100g", ("< 0", "g", True)),
        ("< O", "fat_100g", ("< 0", None, True)),
    ],
)
def test_match_nutrient_value(words_str: str, entity_label: str, expected_output):
    assert match_nutrient_value(words_str, entity_label) == expected_output


@pytest.mark.parametrize(
    "aggregated_entity,expected_output",
    [
        (
            {
                "end": 90,
                "score": 0.9985358715057373,
                "start": 89,
                "words": ["0,19\n"],
                "entity": "SATURATED_FAT_100G",
                "char_end": 459,
                "char_start": 454,
            },
            {
                "char_end": 459,
                "char_start": 454,
                "end": 90,
                "entity": "saturated-fat_100g",
                "score": 0.9985358715057373,
                "start": 89,
                "text": "0,19",
                "unit": "g",
                "valid": True,
                "value": "0.1",
            },
        ),
        (
            {
                "end": 92,
                "score": 0.9985358715057373,
                "start": 90,
                "words": ["42.5 9"],
                "entity": "SERVING_SIZE",
                "char_end": 460,
                "char_start": 454,
            },
            {
                "char_end": 460,
                "char_start": 454,
                "end": 92,
                "entity": "serving_size",
                "score": 0.9985358715057373,
                "start": 90,
                "text": "42.5 9",
                "unit": None,
                "valid": True,
                "value": "42.5 g",
            },
        ),
        (
            {
                "end": 91,
                "score": 0.995,
                "start": 89,
                "words": ["< 8\n"],
                "entity": "FAT_100G",
                "char_end": 460,
                "char_start": 456,
            },
            {
                "char_end": 460,
                "char_start": 456,
                "end": 91,
                "entity": "fat_100g",
                "score": 0.995,
                "start": 89,
                "text": "< 8",
                "unit": None,
                "valid": True,
                "value": "< 8",
            },
        ),
        (
            {
                "end": 91,
                "score": 0.995,
                "start": 89,
                "words": ["< 0.59\n"],
                "entity": "SATURATED_FAT_100G",
                "char_end": 463,
                "char_start": 456,
            },
            {
                "char_end": 463,
                "char_start": 456,
                "end": 91,
                "entity": "saturated-fat_100g",
                "score": 0.995,
                "start": 89,
                "text": "< 0.59",
                "unit": "g",
                "valid": True,
                "value": "< 0.5",
            },
        ),
    ],
)
def test_postprocess_aggregated_entities_single(aggregated_entity, expected_output):
    assert postprocess_aggregated_entities_single(aggregated_entity) == expected_output


def _build_test_processor(words: list[str]) -> LayoutLMv3Processor:
    vocab = {"<s>": 0, "<pad>": 1, "</s>": 2, "<unk>": 3}
    for word in words:
        if word not in vocab:
            vocab[word] = len(vocab)
    tok = Tokenizer(models.WordLevel(vocab=vocab, unk_token="<unk>"))
    tok.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    fast_tok = LayoutLMv3TokenizerFast(
        tokenizer_object=tok,
        cls_token="<s>",
        sep_token="</s>",
        pad_token="<pad>",
        unk_token="<unk>",
        bos_token="<s>",
        eos_token="</s>",
    )
    image_processor = LayoutLMv3ImageProcessor(
        apply_ocr=False, size={"height": 224, "width": 224}
    )
    return LayoutLMv3Processor(image_processor=image_processor, tokenizer=fast_tok)


def _build_test_ocr_result(words: list[str]) -> OCRResult:
    ocr_words = []
    for idx, word in enumerate(words):
        symbols: list[dict] = [{"text": ch} for ch in word]
        x0 = (idx % 20) * 10
        y0 = (idx // 20) * 10
        ocr_words.append(
            {
                "symbols": symbols,
                "boundingBox": {
                    "vertices": [
                        {"x": x0, "y": y0},
                        {"x": x0 + 8, "y": y0},
                        {"x": x0 + 8, "y": y0 + 8},
                        {"x": x0, "y": y0 + 8},
                    ]
                },
            }
        )

    return OCRResult(
        {
            "fullTextAnnotation": {
                "text": " ".join(words),
                "pages": [
                    {
                        "width": 300,
                        "height": 300,
                        "blocks": [
                            {
                                "blockType": "TEXT",
                                "paragraphs": [
                                    {
                                        "words": ocr_words,
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        }
    )


def _logits_for_labels(
    seq_len: int,
    num_labels: int,
    token_labels: dict[int, int],
    default_label: int = 0,
) -> np.ndarray:
    logits = np.full((seq_len, num_labels), -10.0, dtype=np.float32)
    logits[:, default_label] = 5.0
    for token_idx, label_id in token_labels.items():
        logits[token_idx, default_label] = -10.0
        logits[token_idx, label_id] = 10.0
    return logits


class TestMaxLengthWindowing:
    def test_preprocess_short_input_single_window(self):
        words = ["Energy", "525", "kcal", "Fat", "10", "g"]
        processor = _build_test_processor(words)
        ocr_result = _build_test_ocr_result(words)
        image = Image.new("RGB", (250, 250))

        result = preprocess(image, ocr_result, processor, max_length=16, stride=4)
        assert result is not None
        parsed_words, char_offsets, bboxes, batch_encoding = result

        assert parsed_words == words
        assert len(char_offsets) == len(words)
        assert len(bboxes) == len(words)
        assert batch_encoding.input_ids.shape == (1, len(words) + 2)
        assert isinstance(batch_encoding.pixel_values, np.ndarray)
        assert batch_encoding.pixel_values.shape == (1, 3, 224, 224)
        assert batch_encoding.pixel_values.dtype == np.float32

    def test_preprocess_long_input_creates_overlapping_windows(self):
        words = [f"tok{i}" for i in range(25)]
        processor = _build_test_processor(words)
        ocr_result = _build_test_ocr_result(words)
        image = Image.new("RGB", (250, 250))

        result = preprocess(image, ocr_result, processor, max_length=12, stride=4)
        assert result is not None
        _, _, _, batch_encoding = result

        num_windows = batch_encoding.input_ids.shape[0]
        assert num_windows > 1
        assert batch_encoding.input_ids.shape[1] == 12
        assert batch_encoding.bbox.shape == (num_windows, 12, 4)
        assert isinstance(batch_encoding.pixel_values, np.ndarray)
        assert batch_encoding.pixel_values.shape == (num_windows, 3, 224, 224)

        covered_word_ids = {
            wid
            for w_idx in range(num_windows)
            for wid in batch_encoding.word_ids(w_idx)
            if wid is not None
        }
        assert covered_word_ids == set(range(len(words)))

    def test_gather_pre_entities_prefers_window_furthest_from_truncated_edge(self):
        words = [f"w{i}" for i in range(18)]
        processor = _build_test_processor(words)
        ocr_result = _build_test_ocr_result(words)
        image = Image.new("RGB", (250, 250))
        id2label = {0: "O", 1: "B-FAT_100G", 2: "B-SUGARS_100G"}

        # max_length=12 -> 10 content tokens/window, stride=4
        # win 0 covers words 0..9; win 1 covers words 6..15; win 2 covers words 12..17
        result = preprocess(image, ocr_result, processor, max_length=12, stride=4)
        assert result is not None
        parsed_words, char_offsets, _, batch_encoding = result
        num_windows, seq_len = batch_encoding.input_ids.shape
        assert num_windows == 3

        # Word 6 & 7 are closer to center/start in win 0 than in win 1's left edge.
        # Word 8 & 9 are closer to win 1's interior than win 0's right edge.
        win0_w6 = batch_encoding.word_ids(0).index(6)
        win1_w6 = batch_encoding.word_ids(1).index(6)
        win0_w9 = batch_encoding.word_ids(0).index(9)
        win1_w9 = batch_encoding.word_ids(1).index(9)
        win2_w17 = batch_encoding.word_ids(2).index(17)

        logits = np.stack(
            [
                _logits_for_labels(seq_len, 3, {win0_w6: 1, win0_w9: 2}),
                _logits_for_labels(seq_len, 3, {win1_w6: 2, win1_w9: 1}),
                _logits_for_labels(seq_len, 3, {win2_w17: 2}),
            ],
            axis=0,
        )

        pre_entities = gather_pre_entities(
            logits, parsed_words, char_offsets, batch_encoding, id2label
        )
        by_idx = {entry["index"]: entry for entry in pre_entities}

        assert len(pre_entities) == len(words)
        assert [entry["index"] for entry in pre_entities] == list(range(len(words)))
        # Word 6 comes from win 0 (FAT_100G), word 9 from win 1 (FAT_100G), word 17 from win 2
        assert by_idx[6]["entity"] == "FAT_100G"
        assert by_idx[9]["entity"] == "FAT_100G"
        assert by_idx[17]["entity"] == "SUGARS_100G"

    def test_postprocess_merges_entities_across_windows_and_2d_compat(self):
        words = (
            [f"w{i}" for i in range(15)] + ["525", "kcal"] + [f"t{i}" for i in range(3)]
        )
        words[8] = "12"
        words[9] = "g"
        processor = _build_test_processor(words)
        ocr_result = _build_test_ocr_result(words)
        image = Image.new("RGB", (250, 250))
        id2label = {0: "O", 1: "B-SUGARS_100G", 2: "B-ENERGY_KCAL_100G"}

        result = preprocess(image, ocr_result, processor, max_length=12, stride=4)
        assert result is not None
        parsed_words, char_offsets, _, batch_encoding = result
        num_windows, seq_len = batch_encoding.input_ids.shape
        assert num_windows == 3

        # Put SUGARS_100G ("12", "g") at words 8-9 cleanly predicted in win 1,
        # while win 0 (right edge) misses word 9; put ENERGY_KCAL_100G ("525", "kcal")
        # past the first window in win 2 (words 15-16).
        win1_w8 = batch_encoding.word_ids(1).index(8)
        win1_w9 = batch_encoding.word_ids(1).index(9)
        win2_w15 = batch_encoding.word_ids(2).index(15)
        win2_w16 = batch_encoding.word_ids(2).index(16)

        logits = np.stack(
            [
                _logits_for_labels(
                    seq_len, 3, {batch_encoding.word_ids(0).index(8): 1}
                ),
                _logits_for_labels(seq_len, 3, {win1_w8: 1, win1_w9: 1}),
                _logits_for_labels(seq_len, 3, {win2_w15: 2, win2_w16: 2}),
            ],
            axis=0,
        )

        prediction = postprocess(
            logits, parsed_words, char_offsets, batch_encoding, id2label
        )
        assert set(prediction.nutrients.keys()) == {"sugars_100g", "energy-kcal_100g"}
        assert prediction.nutrients["sugars_100g"].value == "12"
        assert prediction.nutrients["sugars_100g"].unit == "g"
        assert prediction.nutrients["energy-kcal_100g"].value == "525"
        assert prediction.nutrients["energy-kcal_100g"].unit == "kcal"

        # Verify legacy 2D logits input still works for single-window postprocess calls
        short_words = ["525", "kcal"]
        short_proc = _build_test_processor(short_words)
        short_res = preprocess(
            image,
            _build_test_ocr_result(short_words),
            short_proc,
            max_length=12,
            stride=4,
        )
        assert short_res is not None
        s_words, s_offsets, _, s_enc = short_res
        s_logits_2d = _logits_for_labels(s_enc.input_ids.shape[1], 3, {1: 2, 2: 2})
        legacy_pred = postprocess(s_logits_2d, s_words, s_offsets, s_enc, id2label)
        assert legacy_pred.nutrients["energy-kcal_100g"].value == "525"

    def test_send_infer_request_respects_max_batch_size(self):
        num_windows = MAX_BATCH_SIZE + 2
        seq_len = 8
        num_labels = 3
        input_ids = np.ones((num_windows, seq_len), dtype=np.int64)
        attention_mask = np.ones((num_windows, seq_len), dtype=np.int64)
        bbox = np.zeros((num_windows, seq_len, 4), dtype=np.int64)
        pixel_values = np.zeros((num_windows, 3, 224, 224), dtype=np.float32)

        batch_sizes_seen: list[int] = []

        def fake_model_infer(request):
            batch_size = request.inputs[0].shape[0]
            batch_sizes_seen.append(batch_size)
            out = np.arange(
                batch_size * seq_len * num_labels, dtype=np.float32
            ).reshape((batch_size, seq_len, num_labels))
            resp = MagicMock()
            output_tensor = MagicMock()
            output_tensor.shape = [batch_size, seq_len, num_labels]
            resp.outputs = [output_tensor]
            resp.raw_output_contents = [out.tobytes()]
            return resp

        stub = MagicMock()
        stub.ModelInfer.side_effect = fake_model_infer

        logits = send_infer_request(
            input_ids=input_ids,
            attention_mask=attention_mask,
            bbox=bbox,
            pixel_values=pixel_values,
            model_name="nutrition_extractor",
            triton_stub=stub,
        )

        assert batch_sizes_seen == [MAX_BATCH_SIZE, 2]
        assert logits.shape == (num_windows, seq_len, num_labels)

    def test_predict_handles_over_512_tokens_end_to_end(self, mocker):
        # 560 words -> exceeds MAX_LENGTH (512) and splits into 2 windows with STRIDE=128
        words = [f"w{i}" for i in range(560)]
        words[530] = "420"
        words[531] = "kcal"
        processor = _build_test_processor(words)
        ocr_result = _build_test_ocr_result(words)
        image = Image.new("RGB", (300, 300))
        id2label = {0: "O", 1: "B-ENERGY_KCAL_100G"}

        mocker.patch(
            "robotoff.prediction.nutrition_extraction.get_processor",
            return_value=processor,
        )
        mocker.patch(
            "robotoff.prediction.nutrition_extraction.get_id2label",
            return_value=id2label,
        )

        def fake_send_infer_request(
            input_ids,
            attention_mask,
            bbox,
            pixel_values,
            model_name,
            triton_stub,
            model_version=None,
        ):
            num_windows, seq_len = input_ids.shape
            assert num_windows == 2
            assert seq_len == 512
            assert pixel_values.shape == (2, 3, 224, 224)

            win1_w530 = batch_encoding_ref.word_ids(1).index(530)
            win1_w531 = batch_encoding_ref.word_ids(1).index(531)
            return np.stack(
                [
                    _logits_for_labels(seq_len, 2, {}),
                    _logits_for_labels(seq_len, 2, {win1_w530: 1, win1_w531: 1}),
                ],
                axis=0,
            )

        res = preprocess(image, ocr_result, processor)
        assert res is not None
        batch_encoding_ref = res[3]

        mocker.patch(
            "robotoff.prediction.nutrition_extraction.get_triton_inference_stub",
            return_value=MagicMock(),
        )
        mocker.patch(
            "robotoff.prediction.nutrition_extraction.send_infer_request",
            side_effect=fake_send_infer_request,
        )

        prediction = predict(image, ocr_result)
        assert prediction is not None
        assert "energy-kcal_100g" in prediction.nutrients
        assert prediction.nutrients["energy-kcal_100g"].value == "420"
        assert prediction.nutrients["energy-kcal_100g"].unit == "kcal"
