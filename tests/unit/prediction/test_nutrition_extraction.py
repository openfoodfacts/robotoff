import pytest

from robotoff.prediction.nutrition_extraction import (
    aggregate_entities,
    match_nutrient_value,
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
        # Issue #2045: do not match 'o'/'O' inside ordinary nutrient names as OCR zero
        ("Iron 0.7 mg", "iron_serving", ("0.7", "mg", True)),
        ("sodium 0.5 g", "sodium_100g", ("0.5", "g", True)),
        ("protein 12 g", "proteins_100g", ("12", "g", True)),
        ("Calories 250 kcal", "energy_kcal_100g", ("250", "kcal", True)),
        ("Karbohydrat8,6 g", "carbohydrates_100g", ("8.6", "g", True)),
        ("PROTÉINES1.8G", "proteins_100g", ("1.8", "g", True)),
        ("PROTEINES6.42 g", "proteins_100g", ("6.42", "g", True)),
        ("Oats 12 g", "carbohydrates_100g", ("12", "g", True)),
        # Real dataset OCR-zero decimal examples (openfoodfacts/nutrient-detection-layout)
        ("o.1g", "salt_100g", ("0.1", "g", True)),
        ("O.13 g", "salt_100g", ("0.13", "g", True)),
        ("seľo.0g", "salt_100g", ("0.0", "g", True)),
        ("<O,02 g", "saturated_fat_100g", ("< 0.02", "g", True)),
        ("o,5 g", "sugars_100g", ("0.5", "g", True)),
        ("O,2g,", "saturated_fat_100g", ("0.2", "g", True)),
        # OCR-zero compatibility (including no-space golden fixture & dataset forms)
        ("Og", "trans_fat_serving", ("0", "g", True)),
        ("Omg", "cholesterol_serving", ("0", "mg", True)),
        ("Omcg", "vitamin_d_serving", ("0", "µg", True)),
        ("Ogr.", "salt_100g", ("0", "g", True)),
        ("Ogr", "saturated_fat_100g", ("0", "g", True)),
        ("Og8", "salt_100g", ("0", "g", True)),
        ("O.", "salt_100g", ("0", None, True)),
        # Other OCR-zero, unit-boundary, and rejection edge cases
        ("O.5 g", "salt_100g", ("0.5", "g", True)),
        ("O,5 g", "sugars_100g", ("0.5", "g", True)),
        # D3-A intentionally requires no space after '.'/',' and an ASCII leading boundary
        ("O. 5 g", "salt_100g", ("5", "g", True)),
        ("O, 5 g", "sugars_100g", ("5", "g", True)),
        ("No. 5 g", "salt_100g", ("5", "g", True)),
        ("No.5 g", "salt_100g", ("5", "g", True)),
        # Existing numeric-unit matching has no trailing boundary (kept unchanged for #2045)
        ("10 gr", "fat_100g", ("10", "g", True)),
        ("10gr", "fat_100g", ("10", "g", True)),
        ("10gabc", "fat_100g", ("10", "g", True)),
        # Non-matching text (including "zero" and "fat")
        ("zero", "salt_100g", (None, None, False)),
        ("fat", "saturated_fat_serving", (None, None, False)),
        # Standalone OCR zero after nutrient text (without matching inside words)
        ("Salt O", "salt_100g", ("0", None, True)),
        ("Salt < O", "salt_100g", ("< 0", None, True)),
        ("Salt O.", "salt_100g", ("0", None, True)),
        ("Salt <O", "salt_100g", ("< 0", None, True)),
        ("Salt<O", "salt_100g", ("< 0", None, True)),
        ("Salt< O", "salt_100g", ("< 0", None, True)),
        ("O something", "salt_100g", (None, None, False)),
        ("Salt O something", "salt_100g", (None, None, False)),
        ("sodium", "sodium_100g", (None, None, False)),
        ("Calories", "energy_kcal_serving", (None, None, False)),
        ("sodio", "sodium_100g", (None, None, False)),
        # Unicode-aware standalone boundary (keep OCR_ZERO_DECIMAL_REGEX ASCII for "seľo.0g")
        ("seľo", "salt_100g", (None, None, False)),
        ("niño", "salt_100g", (None, None, False)),
        ("año", "salt_100g", (None, None, False)),
        ("olío", "fat_100g", (None, None, False)),
        ("tamaño", "salt_100g", (None, None, False)),
        ("señor", "salt_100g", (None, None, False)),
        ("cacao", "carbohydrates_100g", (None, None, False)),
        ("proteína", "proteins_100g", (None, None, False)),
        ("sodio O", "sodium_100g", ("0", None, True)),
        ("café O", "salt_100g", ("0", None, True)),
        # Prefer earliest valid numeric or OCR-zero-with-unit match
        ("Salt Og8", "salt_100g", ("0", "g", True)),
        ("Salt - Og8", "salt_100g", ("0", "g", True)),
        ("Salt Ogr.8", "salt_100g", ("0", "g", True)),
        ("3.6 g Og", "saturated_fat_serving", ("3.6", "g", True)),
        ("0.3g Og", "salt_100g", ("0.3", "g", True)),
        ("O 120 mg", "sodium_100g", ("120", "mg", True)),
        ("Salt 8 Og", "salt_100g", ("8", None, True)),
        ("Salt 0.5 g", "salt_100g", ("0.5", "g", True)),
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
