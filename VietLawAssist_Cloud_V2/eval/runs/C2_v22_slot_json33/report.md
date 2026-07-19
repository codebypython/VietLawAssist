# Task A Structured Slot Extraction Benchmark (C2)

- **Model:** `qwen2.5-7b-instruct-q4_k_m`
- **Endpoint:** `http://127.0.0.1:8088/v1` (`server_online=True`, `is_mock=False`)
- **Total Cases:** `33` (`CIVIL_INHERIT=18`, `CRIMINAL_AGE=15`)
- **json_valid_rate:** `1.0000` (`33/33`)
- **schema_valid_rate:** `0.9394` (`31/33`)
- **solver_exact_match_rate:** `0.6970` (`23/33`)
- **Latency p50 / p95 (ms):** `36833.21` / `126599.72`

## Per-Mode Breakdown

| Mode | Cases | json_valid_rate | schema_valid_rate | solver_exact_match_rate |
| :--- | :---: | :---: | :---: | :---: |
| `CIVIL_INHERIT` | 18 | 1.0000 (18/18) | 0.8889 (16/18) | 0.4444 (8/18) |
| `CRIMINAL_AGE` | 15 | 1.0000 (15/15) | 1.0000 (15/15) | 1.0000 (15/15) |

## Failures

- `W4_INH_01` (CIVIL_INHERIT): fractions_sorted=['1'] != ['1/3', '1/3', '1/3']; amounts_sorted=[1550000000] != [516666666, 516666667, 516666667]
- `W4_INH_02` (CIVIL_INHERIT): art_644_applied=False != True; fractions_sorted=['0', '0', '0', '1'] != ['0', '2/9', '2/9', '5/9']; amounts_sorted=[0, 0, 0, 1200000000] != [0, 266666667, 266666667, 666666666]; fractions_by_role={'SPOUSE': '0', 'CHILD_ADULT': '0', 'GRANDCHILD_REPRESENTATION': '0', 'OTHER_WILL_BENEFICIARY': '1'} != {'SPOUSE': '2/9', 'CHILD_MINOR': '2/9', 'CHILD_ADULT': '0', 'OTHER_WILL_BENEFICIARY': '5/9'}; Missing citation 'Điều 644 BLDS 2015' in ['Điều 612 BLDS 2015', 'Điều 615 BLDS 2015', 'Điều 658 BLDS 2015', 'Điều 651 BLDS 2015', 'Điều 626 BLDS 2015', 'Điều 659 BLDS 2015']
- `W4_INH_04` (CIVIL_INHERIT): fractions_sorted=['0', '1/3', '2/3'] != ['2/9', '2/9', '5/9']; amounts_sorted=[0, 300000000, 600000000] != [200000000, 200000000, 500000000]
- `W4_INH_05` (CIVIL_INHERIT): fractions_sorted=['0', '0', '0', '1'] != ['1/6', '1/6', '1/3', '1/3']; amounts_sorted=[0, 0, 0, 1200000000] != [200000000, 200000000, 400000000, 400000000]; Missing citation 'Điều 652 BLDS 2015' in ['Điều 612 BLDS 2015', 'Điều 615 BLDS 2015', 'Điều 658 BLDS 2015', 'Điều 651 BLDS 2015', 'Điều 650 BLDS 2015', 'Điều 660 BLDS 2015']
- `W4_INH_10` (CIVIL_INHERIT): fractions_sorted=['1/3', '2/3'] != ['1/4', '1/3', '5/12']; amounts_sorted=[400000000, 800000000] != [300000000, 400000000, 500000000]
- `V3_INH_02` (CIVIL_INHERIT): Schema ValidationError: [{'type': 'bool_type', 'loc': ('heirs', 1, 'children', 0, 'is_minor'), 'msg': 'Input should be a valid boolean', 'input': None, 'url': 'https://errors.pydantic.dev/2.14/v/bool_type'}, {'type': 'bool_type', 'loc': ('heirs', 1, 'children', 0, 'is_incapable_of_work'), 'msg': 'Input should be a valid boolean', 'input': None, 'url': 'https://errors.pydantic.dev/2.14/v/bool_type'}, {'type': 'bool_type', 'loc': ('heirs', 1, 'children', 1, 'is_minor'), 'msg': 'Input should be a valid boolean', 'input': None, 'url': 'https://errors.pydantic.dev/2.14/v/bool_type'}]
- `V3_INH_04` (CIVIL_INHERIT): Schema ValidationError: [{'type': 'enum', 'loc': ('heirs', 1, 'relation'), 'msg': "Input should be 'SPOUSE', 'CHILD', 'FATHER', 'MOTHER', 'PATERNAL_GRANDFATHER', 'PATERNAL_GRANDMOTHER', 'MATERNAL_GRANDFATHER', 'MATERNAL_GRANDMOTHER', 'SIBLING', 'GRANDCHILD_DIRECT', 'GREAT_GRANDPARENT', 'UNCLE_AUNT', 'NEPHEW_NIECE', 'GRANDCHILD_REPRESENTATION' or 'OTHER_WILL_BENEFICIARY'", 'input': 'DISINHERITED', 'ctx': {'expected': "'SPOUSE', 'CHILD', 'FATHER', 'MOTHER', 'PATERNAL_GRANDFATHER', 'PATERNAL_GRANDMOTHER', 'MATERNAL_GRANDFATHER', 'MATERNAL_GRANDMOTHER', 'SIBLING', 'GRANDCHILD_DIRECT', 'GREAT_GRANDPARENT', 'UNCLE_AUNT', 'NEPHEW_NIECE', 'GRANDCHILD_REPRESENTATION' or 'OTHER_WILL_BENEFICIARY'"}, 'url': 'https://errors.pydantic.dev/2.14/v/enum'}]
- `V3_INH_05` (CIVIL_INHERIT): art_644_applied=False != True; fractions_sorted=['1/3', '1/3', '1/3'] != ['1/6', '1/6', '2/9', '4/9']; amounts_sorted=[400000000, 400000000, 400000000] != [200000000, 200000000, 266666667, 533333333]; Missing citation 'Điều 644 BLDS 2015' in ['Điều 612 BLDS 2015', 'Điều 615 BLDS 2015', 'Điều 658 BLDS 2015', 'Điều 651 BLDS 2015', 'Điều 626 BLDS 2015', 'Điều 659 BLDS 2015', 'Điều 650 BLDS 2015', 'Điều 660 BLDS 2015']
- `V3_INH_06` (CIVIL_INHERIT): fractions_sorted=['0', '1'] != ['0', '1/2', '1/2']; amounts_sorted=[0, 1200000000] != [0, 600000000, 600000000]; Missing citation 'Điều 643 BLDS 2015' in ['Điều 612 BLDS 2015', 'Điều 615 BLDS 2015', 'Điều 658 BLDS 2015', 'Điều 651 BLDS 2015', 'Điều 626 BLDS 2015', 'Điều 659 BLDS 2015']
- `HOLD_V2_INHERIT_001` (CIVIL_INHERIT): fractions_sorted=['0', '1/3', '1/3', '1/3'] != ['1/4', '1/4', '1/4', '1/4']; amounts_sorted=[0, 200000000, 200000000, 200000000] != [150000000, 150000000, 150000000, 150000000]
