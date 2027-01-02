import numpy as np
import pytest

from robotoff.prediction import nutrition_extraction
from robotoff.prediction.nutrition_extraction import (
    aggregate_entities,
    gather_pre_entities,
    match_nutrient_value,
    merge_window_pre_entities,
    postprocess,
    postprocess_aggregated_entities,
    postprocess_aggregated_entities_single,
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


# ---------------------------------------------------------------------------
# Tests for inputs longer than the model maximum sequence length
# (https://github.com/openfoodfacts/robotoff/issues/1617)
# ---------------------------------------------------------------------------

ID2LABEL = {0: "O", 1: "B-ENERGY_KCAL_100G", 2: "I-ENERGY_KCAL_100G", 3: "B-SALT_100G"}
LABEL2ID = {v: k for k, v in ID2LABEL.items()}
# Token ids used by the fake encoding: 0 = BOS, 2 = EOS, 1 = PAD (the id 3 is
# reserved for the unknown token by gather_pre_entities)
BOS, PAD, EOS = 0, 1, 2


class FakeBatchEncoding:
    """Minimal stand-in for the transformers BatchEncoding returned by the
    LayoutLMv3 processor, so that the windowing logic can be tested without
    downloading the tokenizer or calling Triton.

    `windows` is a list of windows, each window being the list of word indices
    covered by the window (one token per word). BOS/EOS special tokens are
    added around each window, and shorter windows are padded to the length of
    the longest one, as the real processor does with `padding=True`.
    """

    def __init__(self, windows: list[list[int]]):
        seq_len = max(len(w) for w in windows) + 2
        self._word_ids = []
        input_ids, attention_mask, special_tokens_mask = [], [], []
        for window in windows:
            n_pad = seq_len - (len(window) + 2)
            self._word_ids.append([None] + list(window) + [None] + [None] * n_pad)
            input_ids.append([BOS] + [10 + w for w in window] + [EOS] + [PAD] * n_pad)
            attention_mask.append([1] * (len(window) + 2) + [0] * n_pad)
            special_tokens_mask.append([1] + [0] * len(window) + [1] + [1] * n_pad)
        self.input_ids = np.array(input_ids)
        self.attention_mask = np.array(attention_mask)
        self.special_tokens_mask = np.array(special_tokens_mask)
        self.seq_len = seq_len

    def word_ids(self, batch_index: int = 0):
        return self._word_ids[batch_index]


def make_logits(encoding: FakeBatchEncoding, window_index: int, labels: dict):
    """Build fake logits for one window: every token is predicted as "O" except
    the words listed in `labels` ({word_index: label}), which get a high logit
    for the given label."""
    logits = np.zeros((encoding.seq_len, len(ID2LABEL)), dtype=np.float32)
    logits[:, LABEL2ID["O"]] = 5.0
    for token_idx, word_id in enumerate(encoding.word_ids(window_index)):
        if word_id is not None and word_id in labels:
            logits[token_idx, :] = 0.0
            logits[token_idx, LABEL2ID[labels[word_id]]] = 5.0
    return logits


WORDS = [f"w{i}" for i in range(10)]
CHAR_OFFSETS = [(i * 3, i * 3 + 2) for i in range(10)]


class TestGatherPreEntitiesWindows:
    def test_single_window_unchanged_behavior(self):
        encoding = FakeBatchEncoding([[0, 1, 2]])
        logits = make_logits(encoding, 0, {1: "B-SALT_100G"})
        pre_entities = gather_pre_entities(
            logits, WORDS, CHAR_OFFSETS, encoding, ID2LABEL
        )
        assert [e["index"] for e in pre_entities] == [0, 1, 2]
        assert [e["entity"] for e in pre_entities] == ["O", "SALT_100G", "O"]
        assert pre_entities[1]["word"] == "w1"
        assert pre_entities[1]["char_start"] == 3

    def test_second_window_uses_its_own_word_ids(self):
        # Window 1 covers words 3..6: its word ids must be used, not window 0's
        encoding = FakeBatchEncoding([[0, 1, 2, 3, 4], [3, 4, 5, 6]])
        logits = make_logits(encoding, 1, {6: "B-SALT_100G"})
        pre_entities = gather_pre_entities(
            logits, WORDS, CHAR_OFFSETS, encoding, ID2LABEL, window_index=1
        )
        assert [e["index"] for e in pre_entities] == [3, 4, 5, 6]
        assert pre_entities[-1]["entity"] == "SALT_100G"
        assert pre_entities[-1]["word"] == "w6"

    def test_padding_tokens_are_ignored(self):
        # The last window is shorter and padded: padding must not create entities
        encoding = FakeBatchEncoding([[0, 1, 2, 3], [3, 4]])
        logits = make_logits(encoding, 1, {})
        pre_entities = gather_pre_entities(
            logits, WORDS, CHAR_OFFSETS, encoding, ID2LABEL, window_index=1
        )
        assert [e["index"] for e in pre_entities] == [3, 4]

    def test_edge_distance(self):
        # tokens: BOS w0 w1 w2 w3 w4 EOS -> w2 is the most central word
        encoding = FakeBatchEncoding([[0, 1, 2, 3, 4]])
        logits = make_logits(encoding, 0, {})
        pre_entities = gather_pre_entities(
            logits, WORDS, CHAR_OFFSETS, encoding, ID2LABEL
        )
        assert [e["edge_distance"] for e in pre_entities] == [1, 2, 3, 2, 1]


class TestMergeWindowPreEntities:
    def test_single_window_only_removes_internal_field(self):
        pre_entities = [
            {"index": 0, "entity": "O", "edge_distance": 1},
            {"index": 1, "entity": "SALT_100G", "edge_distance": 2},
        ]
        assert merge_window_pre_entities([pre_entities]) == [
            {"index": 0, "entity": "O"},
            {"index": 1, "entity": "SALT_100G"},
        ]

    def test_each_word_appears_once_sorted_by_index(self):
        window_0 = [
            {"index": i, "entity": "O", "edge_distance": d}
            for i, d in [(0, 1), (1, 2), (2, 2), (3, 1)]
        ]
        window_1 = [
            {"index": i, "entity": "O", "edge_distance": d}
            for i, d in [(2, 1), (3, 2), (4, 2), (5, 1)]
        ]
        merged = merge_window_pre_entities([window_0, window_1])
        assert [e["index"] for e in merged] == [0, 1, 2, 3, 4, 5]

    def test_keeps_prediction_from_most_central_window(self):
        # Word 3 is at the edge of window 0 but central in window 1
        window_0 = [{"index": 3, "entity": "O", "edge_distance": 1}]
        window_1 = [{"index": 3, "entity": "SALT_100G", "edge_distance": 3}]
        merged = merge_window_pre_entities([window_0, window_1])
        assert merged == [{"index": 3, "entity": "SALT_100G"}]
        # The order of the windows does not matter
        merged = merge_window_pre_entities([window_1, window_0])
        assert merged == [{"index": 3, "entity": "SALT_100G"}]

    def test_tie_keeps_first_window(self):
        window_0 = [{"index": 3, "entity": "O", "edge_distance": 2}]
        window_1 = [{"index": 3, "entity": "SALT_100G", "edge_distance": 2}]
        assert merge_window_pre_entities([window_0, window_1]) == [
            {"index": 3, "entity": "O"}
        ]


class TestPostprocessWindows:
    def test_2d_and_single_window_3d_logits_give_same_result(self):
        # Backward compatibility: a single window can be passed as a 2D array
        encoding = FakeBatchEncoding([[0, 1, 2]])
        logits = make_logits(encoding, 0, {1: "B-SALT_100G"})
        result_2d = postprocess(logits, WORDS, CHAR_OFFSETS, encoding, ID2LABEL)
        result_3d = postprocess(
            logits[np.newaxis, ...], WORDS, CHAR_OFFSETS, encoding, ID2LABEL
        )
        assert result_2d == result_3d

    def test_entity_after_first_window_is_extracted(self):
        # Before the fix, only the first window was processed: an entity
        # located after it (words 7 and 8) was silently dropped.
        words = WORDS[:7] + ["250", "kcal", "w9"]
        encoding = FakeBatchEncoding([[0, 1, 2, 3, 4, 5], [4, 5, 6, 7, 8, 9]])
        energy = {7: "B-ENERGY_KCAL_100G", 8: "I-ENERGY_KCAL_100G"}
        logits = np.stack(
            [make_logits(encoding, 0, {}), make_logits(encoding, 1, energy)]
        )
        result = postprocess(logits, words, CHAR_OFFSETS, encoding, ID2LABEL)
        assert "energy-kcal_100g" in result.nutrients
        nutrient = result.nutrients["energy-kcal_100g"]
        assert nutrient.value == "250"
        assert nutrient.unit == "kcal"
        # Each word appears only once in the raw entities, in order
        assert [e["index"] for e in result.entities.raw] == list(range(10))
        assert all("edge_distance" not in e for e in result.entities.raw)

    def test_entity_split_across_window_boundary(self):
        # The entity spans words 5 and 6: word 5 is at the end of window 0 and
        # word 6 is only in window 1. Thanks to the overlap, window 1 contains
        # the whole entity and the merge must rebuild it in one piece.
        words = WORDS[:5] + ["250", "kcal"] + WORDS[7:]
        encoding = FakeBatchEncoding([[0, 1, 2, 3, 4, 5], [3, 4, 5, 6, 7, 8, 9]])
        energy = {5: "B-ENERGY_KCAL_100G", 6: "I-ENERGY_KCAL_100G"}
        logits = np.stack(
            [make_logits(encoding, 0, {}), make_logits(encoding, 1, energy)]
        )
        result = postprocess(logits, words, CHAR_OFFSETS, encoding, ID2LABEL)
        nutrient = result.nutrients["energy-kcal_100g"]
        assert nutrient.text == "250 kcal"
        assert (nutrient.start, nutrient.end) == (5, 7)


def test_predict_sends_one_request_per_window(monkeypatch):
    encoding = FakeBatchEncoding([[0, 1, 2, 3, 4, 5], [4, 5, 6, 7, 8, 9]])
    encoding.bbox = np.zeros((2, encoding.seq_len, 4), dtype=np.int64)
    # The processor returns pixel values as a Python list (one image per window)
    # when `return_overflowing_tokens=True`, so the test uses a list too.
    encoding.pixel_values = [
        np.zeros((3, 224, 224), dtype=np.float32) for _ in range(2)
    ]
    words = WORDS[:7] + ["250", "kcal", "w9"]
    energy = {7: "B-ENERGY_KCAL_100G", 8: "I-ENERGY_KCAL_100G"}
    window_logits = [make_logits(encoding, 0, {}), make_logits(encoding, 1, energy)]
    calls = []

    def fake_send_infer_request(
        input_ids, attention_mask, bbox, pixel_values, **kwargs
    ):
        window_index = len(calls)
        calls.append(input_ids)
        # Each request must contain exactly one window
        assert input_ids.shape == (1, encoding.seq_len)
        # pixel_values must be a numpy array (Triton needs `.shape`) with one image
        assert isinstance(pixel_values, np.ndarray)
        assert pixel_values.shape == (1, 3, 224, 224)
        np.testing.assert_array_equal(input_ids[0], encoding.input_ids[window_index])
        return window_logits[window_index][np.newaxis, ...]

    monkeypatch.setattr(nutrition_extraction, "get_id2label", lambda _: ID2LABEL)
    monkeypatch.setattr(nutrition_extraction, "get_processor", lambda _: None)
    monkeypatch.setattr(
        nutrition_extraction,
        "preprocess",
        lambda image, ocr_result, processor: (words, CHAR_OFFSETS, [], encoding),
    )
    monkeypatch.setattr(
        nutrition_extraction, "get_triton_inference_stub", lambda uri: None
    )
    monkeypatch.setattr(
        nutrition_extraction, "send_infer_request", fake_send_infer_request
    )

    result = nutrition_extraction.predict(image=None, ocr_result=None)
    assert len(calls) == 2
    assert result is not None
    assert result.nutrients["energy-kcal_100g"].value == "250"
