# Rota Segura — data snapshot

The three ZIP files in `raw/` are an unmodified snapshot of the PRF open data
used by the notebook, `train.py` and the API. They are committed so the project
reproduces offline; `common.ensure_data()` downloads them again if missing and
checks every byte against the SHA-256 values pinned in `common.py`.

## Source

- Publisher: Polícia Rodoviária Federal (PRF), Brazil.
- Dataset: **Acidentes agrupados por ocorrência** (BAT), one file per year.
- Landing page: <https://www.gov.br/prf/pt-br/acesso-a-informacao/dados-abertos/dados-abertos-da-prf>
- Page reviewed: **2026-12-26**.
- License: the PRF data page states that the data are open and free to use,
  reuse and redistribute, "sem restrição de licenças, patentes ou mecanismos de
  controle". The site itself carries CC BY-ND 3.0 for its own content; the data
  are separately declared open. This project is independent and not endorsed
  by the PRF.

## Files and checksums

| Year | Committed file | Raw CSV inside ZIP | ZIP SHA-256 | CSV SHA-256 |
| --- | --- | --- | --- | --- |
| 2023 | `raw/datatran2023.zip` | `datatran2023.csv` | `b233c47d16b3980a6692472f9fe1bbab57698700fbb918d22628a5c0a382d985` | `2e6a9eac714524822fc3150be4d0614e27c7f14aa674520c94e5d2e4089356dd` |
| 2024 | `raw/datatran2024.zip` | `datatran2024.csv` | `905dac836867297b261e4edefff6cdb470809814e7e1796b3f2f57517099d165` | `7d26e6f4528c2ca2636a8fea2c5bc8755a0ff6a182d82c238a8793b016e4366d` |
| 2025 | `raw/datatran2025.zip` | `datatran2025.csv` | `52c8a631ac9d428bf845e2fa996b8c61f66b219f7014a61d292f9d95d186bb0f` | `bb844d45a07b5b50f5f76011e28f47e370fa6742e9211edac5510dcbe72ce4d8` |

`raw/` contains exactly these files; each ZIP contains a single CSV in Latin-1
encoding separated by semicolons.

## Download links and a source-page quirk

The landing page links to Google Drive file IDs. At review time the row labelled
2025 pointed to the 2024 file, while the actual 2025 CSV was linked from the 2026
row. The IDs used by `common.py` are the ones that serve the files whose hashes
appear above:

| Year | Google Drive file ID |
| --- | --- |
| 2023 | `1-WO3SfNrwwZ5_l7fRTiwBKRw7mi1-HUq` |
| 2024 | `14lB0vqMFkaZj8HZ44b0njYgxs9nAN8KO` |
| 2025 | `1-G3MdmHBt6CprDwcW99xxC4BZ2DU5ryR` |

The SHA-256 pins are the source of truth: if the publisher replaces a file, the
download fails loudly instead of silently training on different data.

## Dictionary and schema

The PRF data dictionary ("Dicionário de dados") describes the columns. The files
contain 30 columns; only the ex-ante fields used by the model and the outcome
needed to build the label are read:

- `data_inversa` → `mes`, `ano` (date of the crash)
- `horario` → `hora` (hour of the crash)
- `dia_semana`, `uf`, `br`, `fase_dia`, `condicao_metereologica`, `tipo_pista`,
  `tracado_via` → grouped `tracado` (8 groups), `uso_solo`, `sentido_via`
- `classificacao_acidente` → target `fatal_accident` (`Com Vítimas Fatais` = 1)

Not used as inputs: `causa_acidente`, `tipo_acidente`, `pessoas`, `mortos`,
`feridos`, `feridos_leves`, `feridos_graves`, `ilesos`, `ignorados`, `veiculos`,
`municipio`, `km`, `latitude`, `longitude`, `regional`, `delegacia`,
`uop`, `id`. Some describe the outcome or only exist after the crash; others
are location details that do not generalise across years and are absent from
the simulator.

In the raw `uso_solo` column, `Sim` means the crash was in an urban area and
`Não` means rural; the cleaned data use `Urbano` and `Rural`.

## Cleaning summary

- One row per year has a missing `classificacao_acidente` and is dropped.
- Every remaining row has all eleven features populated.
- `br` is normalised to an integer string; `0` marks a crash where the highway
  number was not informed.
- `hora` comes from the first two characters of `horario`; `mes` from the date.
- The 2023→2024 data contain all categories shown in the UI; 2025 introduces
  two unseen highway numbers (`431` and `484`), which the one-hot encoder maps
  to all-zero indicators, as specified (`handle_unknown="ignore"`).

| Year | Raw rows | Modelled rows | Fatal rows | Fatal rate |
| --- | ---: | ---: | ---: | ---: |
| 2023 | 67,766 | 67,765 | 4,858 | 7.17% |
| 2024 | 73,202 | 73,201 | 5,225 | 7.14% |
| 2025 | 72,529 | 72,528 | 5,209 | 7.18% |

Counts are verified by the notebook and `train.py`.
