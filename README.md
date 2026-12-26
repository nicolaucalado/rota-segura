# Rota Segura — fatal-crash risk prioritisation on Brazilian federal highways

Capstone 2 of the [Machine Learning Zoomcamp 2026](https://github.com/DataTalksClub/machine-learning-zoomcamp) (DataTalks.Club).

Rota Segura is a decision-support service for road-safety teams. Given the conditions of a **crash already recorded** on a Brazilian federal highway, it estimates the probability that the crash outcome is fatal and ranks the case for human review. The same probabilities are aggregated to a priority list of highway segments. It is delivered as a bilingual web page (Portuguese and English), a JSON API, a Docker image and Kubernetes manifests, and it is trained, validated and tested on consecutive years of open data from the Polícia Rodoviária Federal (PRF).

> **Resumo em português.** O Rota Segura estima a probabilidade de um acidente **já registrado** em rodovia federal evoluir para vítima fatal usando apenas informações conhecidas antes do desfecho (estado, rodovia, mês, dia da semana, hora, fase do dia, clima, tipo de pista, traçado, uso do solo e sentido). O objetivo é apoiar a triagem de ocorrências e a priorização de trechos, não prever onde acidentes vão acontecer nem atribuir causalidade. Os dados são os microdados abertos de acidentes da PRF (2023–2025). O modelo final é um XGBoost com explicabilidade TreeSHAP; no teste de 2025, apresenta ROC-AUC 0,708, PR-AUC 0,167 e, no limiar de 0,12 (cerca de 15% da fila), precisão de 17,7% e recall de 35,2% para acidentes fatais. A interface é bilíngue (PT/EN), há API FastAPI, Docker e Kubernetes local (kind). O notebook, os scripts e os testes são reprodutíveis a partir do repositório.

**Status:** v0.1.0. Public repository: <https://github.com/nicolaucalado/rota-segura>. Public cloud URL: not published; deployment is verified locally with Docker and a kind Kubernetes cluster, with commands, complete logs and screenshots in sections 5, 6 and 8. The pages of the PRF portal and the data were fact-checked on **26 December 2026**.

---

## Como abrir o site no navegador (guia rápido em português)

**O GitHub guarda o código; ele não executa o site.** Ao abrir este repositório no GitHub você vê a documentação, não o Rota Segura. O site é uma aplicação FastAPI e precisa rodar na sua máquina (ou em um servidor). Para testar localmente, escolha uma das opções abaixo.

### Opção 1 — Python + uv (recomendada, sem Docker)

Você precisa de Python 3.13 e [uv](https://docs.astral.sh/uv/). Não precisa de Docker nem de Kubernetes. Se `uv` não estiver instalado, rode `pip install uv`.

1. Baixe o repositório (**Code → Download ZIP**) ou clone com `git clone https://github.com/nicolaucalado/rota-segura.git` e abra a pasta no terminal.
2. Instale as dependências e inicie o servidor:

   ```powershell
   uv sync
   uv run uvicorn app:app --host 127.0.0.1 --port 9696
   ```

3. Abra no navegador: **<http://127.0.0.1:9696/>**
4. Para parar o servidor, pressione `Ctrl+C` no terminal.

No Windows, se o `uv sync` reclamar de hardlink (comum em pastas do OneDrive), rode antes `$env:UV_LINK_MODE = "copy"` no PowerShell. No macOS ou Linux, use `export UV_LINK_MODE=copy`.

### Opção 2 — Docker (opcional)

O Docker Desktop não mostra nenhum container do Rota Segura só porque você abriu o repositório: o projeto traz o `Dockerfile`, mas **não publica uma imagem pronta no Docker Hub**. Uma imagem só aparece depois do `docker build`; um container só existe depois do `docker run`.

1. Na pasta do projeto, crie a imagem e inicie o container:

   ```powershell
   docker build -t rota-segura:v0.1.0 .
   docker run --rm --name rota-segura -p 9697:9696 rota-segura:v0.1.0
   ```

2. Abra no navegador: **<http://localhost:9697/>**
3. O container aparece no Docker Desktop com o nome `rota-segura`. Para parar, pressione `Ctrl+C` no terminal (ou rode `docker stop rota-segura` em outro terminal).

O primeiro número da opção `-p 9697:9696` é a porta do seu navegador; o segundo é a porta interna do container. Se a 9697 estiver ocupada, use outra, por exemplo `-p 9698:9696`, e abra `http://localhost:9698/`. A primeira construção da imagem pode levar alguns minutos; as seguintes usam cache.

> **English quick start:** clone the repository, run `uv sync` and `uv run uvicorn app:app --host 127.0.0.1 --port 9696`, then open <http://127.0.0.1:9696/>. Docker is optional (section 5); the image is not published to Docker Hub and must be built locally.

---

## 1. Problem

Road crashes on Brazilian federal highways are recorded one by one by the PRF. Each record contains the context of the crash and its outcome (for example, whether there were fatal victims, injuries, or no victims). Reviewing every record with the same attention is expensive, and some combinations of road type, time of day, land use and alignment concentrate a much larger share of fatal outcomes than others.

**The decision.** A safety analyst has a queue of recorded crashes. Which ones should be reviewed first, and which highway segments deserve inspection or investment first?

**The product.** Rota Segura returns `P(fatal outcome | ex-ante context)` for one crash context and a priority flag using a fixed operating threshold. It also shows the factors that pushed the estimate up or down (TreeSHAP contributions) and a table of segments ranked by mean predicted risk. A team can:

1. score newly recorded crashes and sort them by probability;
2. review the top of the list first, where a case is flagged when the probability is at or above **0.12**;
3. use the segment list as a starting point for field inspection, never as a final investment decision.

**What the model predicts — and what it does not.**

| The model does | The model does not |
| --- | --- |
| Estimate the probability that a **recorded crash** has a fatal outcome, given 11 ex-ante fields | Forecast whether a crash will happen (no traffic volume or exposure denominator exists in the data) |
| Rank crashes for human triage and aggregate probabilities by state/highway | Score individual drivers, vehicles or people; support enforcement, insurance or automated sanctions |
| Show associations learned from 2023–2025 PRF records | Prove causes or estimate the effect of an intervention |

**Ex-ante boundary.** The label is `classificacao_acidente == "Com Vítimas Fatais"`. Post-outcome columns (`causa_acidente`, `tipo_acidente`, `pessoas`, `mortos`, `feridos`, `feridos_leves`, `feridos_graves`, `ilesos`, `ignorados`, `veiculos`, and the label column itself) are dropped before any feature is built. Identifiers and location/admin fields (`id`, `municipio`, `km`, `latitude`, `longitude`, `regional`, `delegacia`, `uop`) are also excluded: they are unavailable when scoring a new context or do not generalise across years. Date and time are reduced to `mes` and `hora`; the raw composite alignment string is grouped into eight stable categories. See `common.py`, `data/README.md` and the leakage audit in `notebook.ipynb`.

---

## 2. Data

**Source.** Polícia Rodoviária Federal (PRF), *Acidentes agrupados por ocorrência* (BAT), one file per year:

- Landing page: <https://www.gov.br/prf/pt-br/acesso-a-informacao/dados-abertos/dados-abertos-da-prf>
- License: the PRF data page states that the data are open and free to use, reuse and redistribute, "sem restrição de licenças, patentes ou mecanismos de controle". The portal's own pages carry CC BY-ND 3.0 for site content; the data are separately declared open. This project is independent and is not endorsed by the PRF.
- Snapshot: 2023, 2024 and 2025 ZIPs are committed under `data/raw/` (~10.9 MB) and pinned by SHA-256 in `common.py`. If a file is removed, `common.ensure_data()` downloads it and verifies the hash. `data/README.md` lists checksums, the Google Drive file IDs linked by the PRF page for the 2023–2025 occurrence files (checked on 26 December 2026), the schema and cleaning notes.

**Cleaning and split.** Each raw file is a semicolon-separated, Latin-1 CSV with 30 columns. Cleaning keeps the label and the 11 ex-ante fields, normalises the highway number (`br`), maps `uso_solo` (`Sim` → `Urbano`, `Não` → `Rural`), groups the composite trace into eight categories, derives `mes` and `hora`, and drops the single row per year with a missing label.

| Year | Raw rows | Modelled rows | Fatal rows | Fatal rate | Role |
| --- | ---: | ---: | ---: | ---: | --- |
| 2023 | 67,766 | 67,765 | 4,858 | 7.17% | Training (model selection) |
| 2024 | 73,202 | 73,201 | 5,225 | 7.14% | Validation: model, threshold, importance, segment panel |
| 2025 | 72,529 | 72,528 | 5,209 | 7.18% | Test: scored once, after refitting on 2023 + 2024 |
| **Total** | **213,497** | **213,494** | **15,292** | **7.16%** | |

**Temporal protocol.** Train on 2023, validate on 2024. Use 2024 only to choose features, hyperparameters, the threshold, the global importance and the segment panel. Refit the selected configuration on 2023 + 2024 (140,966 rows) and score 2025 **once**. No 2025 value is used for selection. This mimics real use: a model trained on past years is applied to a future year.

**Unseen categories.** All categories in 2023–2024 are offered by the simulator. 2025 contains two highway numbers absent from 2023–2024 (`431`, `484`); the one-hot encoder uses `handle_unknown="ignore"`, so they become all-zero indicators instead of failing. Unknown categories are rejected with HTTP 422 at the API boundary.

---

## 3. Repository

| File | What it is |
| --- | --- |
| `notebook.ipynb` | Research notebook (executed, with outputs): data audit, EDA, leakage boundary, baselines, four model families with tuning, threshold, calibration, bootstrap, test, TreeSHAP importance, segment panel and error analysis |
| `common.py` | Shared data loading/checksum, cleaning, features, temporal split, options, risk bands, calibration and metrics |
| `train.py` | Runs the validation fit, the final refit, the single test evaluation and the segment panel; writes `model.bin` and `model_metadata.json` |
| `predict.py` | Core FastAPI JSON service (`/health`, `/predict`) with checksum-validated model loading and grouped TreeSHAP contributions |
| `app.py` | Extends the same FastAPI app with the web page (`/`), `/explain`, `/ui/options`, `/ui/insights` and `/static` |
| `static/` | Bilingual page: `index.html`, `styles.css`, `i18n.js` (PT/EN dictionary) and `app.js` |
| `data/raw/` + `data/README.md` | Pinned PRF ZIPs, source, license, schema, download IDs and cleaning notes |
| `model.bin`, `model_metadata.json` | Final model (0.61 MB), its SHA-256, metrics, options, history, segment panel and importance |
| `pyproject.toml`, `uv.lock`, `.python-version` | Locked dependencies and Python version |
| `Dockerfile`, `.dockerignore` | Non-root serving image built from locked dependencies |
| `k8s/deployment.yaml`, `k8s/service.yaml` | Two-replica Deployment with probes, resources and security context; ClusterIP Service |
| `scripts/test_service.py` | Live HTTP smoke test: page, health, options, prediction, explanation, validation |
| `scripts/test_ui.py` | Live UI/API contract test: page assets, options, examples, bands, SHAP consistency, metrics |
| `scripts/check_ui_browser.py` | Optional Playwright browser check: examples, priority filters, language switch, skip link, mobile overflow |
| `scripts/run_kind.sh` | Builds the image, creates a kind cluster, deploys the manifests, port-forwards and runs both live tests |
| `tests/` | `pytest` suite for the shared helpers and the API/page contract |
| `images/` | UI screenshots (PT/EN, desktop/mobile) and Docker/kind deployment evidence |
| `deployment/` | Complete command output captured while running the container and the kind deployment |

---

## 4. How to run

Requirements: Python 3.13 and [uv](https://docs.astral.sh/uv/). Docker is needed for section 5; kind, kubectl and a POSIX shell (Git Bash or WSL on Windows) for section 6.

### Environment

```bash
uv sync
source .venv/bin/activate        # Linux/macOS/Git Bash; Windows: .venv\Scripts\activate
```

`uv run ...` also works without activation. On OneDrive or some network drives, set `UV_LINK_MODE=copy` if uv reports a hardlink error.

### Notebook

```bash
uv run jupyter lab notebook.ipynb
```

The notebook uses the committed data. A full execution takes about ten minutes on an 8-core machine; most of the time is spent in the random-forest, histogram gradient-boosting and XGBoost tuning (12 XGBoost configurations, up to 700 trees each with early stopping on 2024).

### Train the final model

```bash
uv run python train.py
```

About 30–60 seconds. It prints validation and test metrics and writes `model.bin` and `model_metadata.json` (threshold, parameters, metrics, rows, options, history, segment panel, importance, library versions and the SHA-256 of the data and model).

### Tests

```bash
uv run pytest -q                          # unit + API contract tests (16 tests)
uv run python scripts/test_service.py     # live HTTP smoke test (default http://localhost:9696)
uv run python scripts/test_ui.py          # live page/API contract test
```

With the service running, the optional browser check exercises the real page (examples covering all four bands, phase auto-fill, priority filters, "Simular" prefill, PT↔EN switching, skip link and mobile layout) and prints any console or page error:

```bash
uv run --with playwright python scripts/check_ui_browser.py http://127.0.0.1:9696
```

### Serve locally

```bash
uv run uvicorn app:app --host 0.0.0.0 --port 9696
```

- Web page: <http://localhost:9696/> (`?lang=en` opens English directly; the button in the header switches and remembers the choice).
- Interactive API docs: <http://localhost:9696/docs>.
- If only the core JSON API is needed, `uv run uvicorn predict:app --host 0.0.0.0 --port 9696` works too.

### Web page

- **Simulator.** Choose one of four example contexts or set any of the 11 fields (each one maps to a valid PRF value; hour-of-day can auto-fill the phase of day). The page calls `/explain` and shows the estimated probability, a plain-language risk band, whether the case enters the priority queue at the 12% threshold, how the estimate compares with the 2023–2024 historical fatal rate, and the factors that raised or lowered it. All 11 factors are available: the six largest are shown, the rest behind "Show the other 5 factors".
- **Bands.** Baixo/Baixo (`< 6%`), Moderado/Moderate (`6% to < 10%`), Alto/High (`10% to < 12%`), Muito alto/Very high (`≥ 12%`). The bands are a reading aid aligned with the operating threshold and the observed risk distribution; they are not separately calibrated models.
- **Priorities.** The 40 segments from 2024 (at least 40 crashes each) ranked by the 2023 model's mean predicted risk, with crashes, fatal count, observed fatal rate and 95% Wilson interval. The table filters by state, expands to all 40 rows, and its "Simular" button fills only state and highway in the simulator (the other context fields must be chosen by the analyst).
- **Overview.** Descriptive fatal rates by road type, time of day, land use and weather (2023–2025, rates with sample size), plus 2025 test metrics.
- **Model.** Temporal validation protocol, excluded post-outcome fields, global TreeSHAP importance, limitations, API summary and data source. Everything is translated; canonical values sent to the API stay in Portuguese.
- **Accessibility.** Semantic landmarks, skip link to the main content, labelled form controls, visible focus styles, text alternatives for charts and the gauge, `aria-live` announcements of results, no horizontal page overflow at 390 px (the wide priority table scrolls inside its wrapper). The site does not depend on external CDNs or fonts.

### JSON API

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/` | GET | Bilingual web page |
| `/health` | GET | Liveness/readiness: status, model name, model SHA-256, threshold |
| `/predict` | POST | Probability, priority flag, risk band, threshold, model |
| `/explain` | POST | Everything from `/predict` plus base rate, ratio to base rate, base log-odds and the 11 grouped TreeSHAP contributions |
| `/ui/options` | GET | Valid values for the 11 fields, phase by hour, examples, threshold, bands |
| `/ui/insights` | GET | Global importance, segment panel, descriptive history, test metrics, excluded fields, data source |
| `/docs` | GET | OpenAPI UI |

Request body for `/predict` and `/explain` (all 11 fields required, extra fields rejected with 422):

```bash
curl -s -X POST http://localhost:9696/predict \
  -H "Content-Type: application/json" \
  -d '{"uf":"MG","br":"381","mes":7,"dia_semana":"domingo","hora":6,"fase_dia":"Amanhecer","condicao_metereologica":"Céu Claro","tipo_pista":"Simples","tracado":"Curva","uso_solo":"Rural","sentido_via":"Crescente"}'
```

Example response:

```json
{"priority": true, "probability": 0.142806, "threshold": 0.12, "risk_band": "very_high", "model": "xgboost"}
```

`/explain` returns the same fields plus `base_rate`, `vs_base_rate`, `base_value_log_odds` and `factors` (feature, canonical value, contribution in log-odds, direction), sorted by absolute contribution. `base_value_log_odds + sum(contributions)` equals `logit(probability)` up to rounding; the tests verify this.

Validation rules: canonical Portuguese category values from `/ui/options` (e.g. `fase_dia="Amanhecer"`, `uso_solo="Rural"`); `mes` 1–12; `hora` 0–23; `br` as a known highway string or integer (e.g. `"381"` or `381`). `predict.py` refuses to load `model.bin` if its SHA-256 differs from `model_metadata.json`, because loading a pickle/model file can run code.

---

## 5. Docker

The image is not published to Docker Hub. `docker build` creates a local image; `docker run` creates and starts a container, which then appears in Docker Desktop. If the local Python server is already using port 9696, keep the host port 9697 as shown.

The image copies the committed `model.bin` and `model_metadata.json`. If you retrain, run `uv run python train.py` before building so the image picks up the new artifacts.

```bash
docker build -t rota-segura:v0.1.0 .
docker run --rm --name rota-segura -p 9697:9696 rota-segura:v0.1.0
```

Open <http://localhost:9697/> and run the tests against that port:

```bash
uv run python scripts/test_service.py --url http://localhost:9697
uv run python scripts/test_ui.py http://localhost:9697
```

The image is based on `python:3.13-slim-bookworm`, installs only the serving dependencies from `uv.lock` (`uv sync --locked --no-dev`), runs as a non-root user (uid 10001) and starts `uvicorn app:app` on port 9696. `.dockerignore` keeps the notebook, data, tests, images and virtual environment out of the build context.

---

## 6. Kubernetes (local, with kind)

One command builds the image, creates a kind cluster, loads the image, applies the two manifests, waits for the rollout, port-forwards the Service to `localhost:8080` and runs both live test scripts:

```bash
bash scripts/run_kind.sh
```

Step by step:

```bash
docker build -t rota-segura:v0.1.0 .
kind create cluster --name rota-segura
kind load docker-image rota-segura:v0.1.0 --name rota-segura
kubectl apply -f k8s/deployment.yaml -f k8s/service.yaml
kubectl rollout status deployment/rota-segura
kubectl get pods,svc -l app=rota-segura

kubectl port-forward svc/rota-segura 8080:80
# in another terminal
uv run python scripts/test_service.py --url http://localhost:8080
uv run python scripts/test_ui.py http://localhost:8080
```

The Deployment runs 2 replicas with CPU/memory requests and limits, readiness and liveness probes on `/health`, a non-root security context with all capabilities dropped, and `allowPrivilegeEscalation: false`. The Service exposes port 80 inside the cluster and forwards to port 9696 on the pods. Delete the cluster with `kind delete cluster --name rota-segura`.

**Deployment evidence.** The complete command output from this machine is saved in `deployment/`:

- `deployment/docker-build.log` — full image build log (locked serving dependencies, non-root user, 1.36 GB image).
- `deployment/docker-session.log` — `docker run`, `docker ps`, `id` of the process inside the container (`uid=10001`), `/health`, the two live test scripts and `docker logs`.
- `deployment/kind-create.log` — creation of the `rota-segura` kind cluster.
- `deployment/kind-apply.log` — `kubectl apply`, rollout status and `kubectl get pods,svc -o wide`.
- `deployment/kind-session.log` — context switch, `kind load docker-image`, apply, rollout, the two running pods and the Service, port-forward to `localhost:8080`, `/health` and both live test scripts.

Screenshots: the web page served by the container (Docker) and through the kind Service, in section 8, plus the terminal transcripts `images/docker-terminal.png` and `images/kind-terminal.png` (rendered directly from `deployment/docker-session.log` and `deployment/kind-session.log`, with no text changed apart from terminal line wrapping).

---

## 7. Model and results

### 7.1 Explanatory analysis in one screen

All numbers below are descriptive (2023–2025) and describe **crashes**, not crash frequency per kilometre or per vehicle. EDA details, plots and sample sizes are in `notebook.ipynb`.

- The target is rare and stable: 7.17% (2023), 7.14% (2024), 7.18% (2025) of recorded crashes were fatal. Accuracy is misleading (always saying "non-fatal" is 92.8% right); the work uses ROC-AUC, PR-AUC, Brier score and precision/recall at a fixed review capacity.
- **Road type:** single carriageway 9.9% fatal vs dual 4.6% and multiple 4.2%.
- **Land use:** rural 9.1% vs urban 4.5%.
- **Time of day:** dawn 11.4%, night 10.0%, dusk 6.8%, full day 5.0%.
- **Alignment:** downhill 10.0%, uphill 8.7%, curve 8.2%, straight 7.2%, intersection 3.5%, roundabout 2.0%.
- **Weather:** fog/mist 12.2% on 1,241 crashes, clear sky 7.5%, rain 6.1%. Weather is coarse and self-reported.
- These are associations. Single carriageways may be deadlier because of speed, head-on exposure, emergency-response time or reporting, not because of the label itself.

### 7.2 Model selection (train 2023 → validation 2024)

The same one-hot design matrix (11 features, categories learned on 2023) is used for every learned model. Selection metric: validation PR-AUC, with ROC-AUC, Brier, precision@top-10% and recall@top-15% as secondary checks. All tuning is on 2024.

The same protocol and seed are used in `notebook.ipynb`. Family champions are shown; the notebook also prints all 29 candidate rows.

| Model | Tuned on 2024 | Validation ROC-AUC | Validation PR-AUC | Validation Brier | Precision@top 10% | Recall@top 15% |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Prior (2023 fatal rate) | none | 0.5000 | 0.0714 | 0.0663 | 12.0% | 26.0% |
| Rule score (hand weights, ranking only) | none | 0.6613 | 0.1190 | — | 16.1% | 31.4% |
| Logistic regression | L2 `alpha` (7 values) | 0.7028 | 0.1643 | 0.0635 | 19.3% | 35.5% |
| Random forest | leaf size × features (4 combos; 200 trees) | 0.7071 | 0.1653 | 0.0635 | 19.4% | 35.9% |
| HistGradientBoosting | leaves × min leaf (4 combos; 300 iterations) | 0.7080 | 0.1665 | 0.0633 | 19.8% | 36.4% |
| **XGBoost (selected)** | depth × min child weight × column sample (12 combos; early stopping) | **0.7094** | **0.1681** | **0.0633** | 19.7% | 36.3% |

The three top learned families are separated by less than 0.002 PR-AUC. XGBoost leads on PR-AUC and ROC-AUC and gives exact native TreeSHAP contributions for the explanations. The ranking signal is modest: all learned models are far above the prior baseline but far from perfect, and the hand rule already captures part of the ordering.

**Selected configuration:** XGBoost (`binary:logistic`, `tree_method="hist"`, learning rate 0.03, max depth 4, min child weight 5, subsample 0.8, column sample 0.8, L2 = 1.0, `nthread=8`, seed 42). Early stopping on 2024 chose 391 trees; the final refit uses a fixed 400 trees, a round number close to the validation choice. XGBoost was also chosen because its native `pred_contribs` provides exact TreeSHAP values per record for the local explanations. The notebook searches the same 12 XGBoost configurations with a 700-tree cap (the selected one stops at tree 391, well below the cap); `train.py` independently repeats the 2023 → 2024 validation fit with up to 2,000 rounds and reaches the same 391-tree model.

### 7.3 Operating threshold

The intended workflow is a human review queue with capacity for roughly **15% of recorded crashes**. On 2024, a threshold of **0.12** flags 14.99% of records, with precision 17.30% and recall 36.33% (1,898 true positives, 9,076 false positives, 3,327 false negatives). A capacity of 15% would imply a threshold of about 0.119 and essentially the same queue. The threshold is a policy choice, not a property of the model; all bands, flags and API responses share `common.THRESHOLD = 0.12`.

### 7.4 Final model, scored once on 2025

Refit on 2023 + 2024 (140,966 rows, 10,083 fatal) with a fixed 400 trees, then scored on 72,528 crashes from 2025.

| Metric | Validation 2024 (2023 model, early stopped) | Test 2025 (2023+2024 refit, scored once) |
| --- | ---: | ---: |
| Rows / fatal | 73,201 / 5,225 (7.14%) | 72,528 / 5,209 (7.18%) |
| ROC-AUC | 0.7094 | **0.7082** |
| PR-AUC | 0.1681 | **0.1667** (2.3× base rate) |
| Brier / base-rate Brier | 0.0633 / 0.0663 | **0.0637** / 0.0667 |
| Recall in top 15% by score | 36.3% | **36.2%** |
| At threshold 0.12: flag rate | 14.99% | **14.30%** |
| At threshold 0.12: precision | 17.30% | **17.71%** |
| At threshold 0.12: recall | 36.33% | **35.25%** |
| At threshold 0.12: TP / FP / FN / TN | 1,898 / 9,076 / 3,327 / 58,900 | **1,836 / 8,533 / 3,373 / 58,786** |

Paired bootstrap 95% intervals on the 2025 records (200 resamples, percentile method) confirm the precision of the test-year estimate: ROC-AUC 0.7082 [0.7015–0.7158], PR-AUC 0.1667 [0.1593–0.1748], Brier 0.0637 [0.0624–0.0650], recall@top-15% 0.3617 [0.3496–0.3747]. The interval reflects sampling variation in the 2025 crashes only; it does not include model-refit or future-drift uncertainty. The year-to-year result is stable across validation and test, and ten-bin calibration curves for both years plus the validation calibration table are in the notebook. On validation, the top risk decile has a mean predicted risk of 19.0% versus 19.7% observed; probabilities should still be read as triage estimates, not precise forecasts.

**Global importance (TreeSHAP, mean absolute log-odds contribution on validation, normalised).** Time of day 19.5%, road type 18.1%, state 18.1%, land use 12.7%, alignment 9.4%, hour 6.3%, highway number 5.9%, weather 3.9%, month 3.2%, weekday 2.5%, direction 0.4%. It shows what the model relies on, not what causes fatalities; `fase_dia` and `hora` partly duplicate each other, and state absorbs geography, enforcement, fleet and reporting differences.

**Priority segments (2024 crashes scored by the 2023 model).** A segment is a `(uf, br)` pair with at least 40 crashes in 2024; 40 top segments are stored in the model metadata. The top three are MA BR-226 (76 crashes, 24 fatal = 31.6% observed, 95% CI 22.2–42.7%, mean predicted risk 25.6%), MA BR-316 (228 crashes, 57 fatal = 25.0%, predicted 23.5%) and PA BR-10 (140 crashes, 28 fatal = 20.0%, predicted 22.2%). The predicted risk is a model average over the crash mix; the observed rate is noisy and comes with the Wilson interval. Segments should be combined with traffic volume, road inventory, speed and local knowledge before investment.

---

## 8. Screenshots

**Web page (desktop, Portuguese).** Hero, simulator and result state after calculating the default example.

![Rota Segura — desktop hero and simulator, Portuguese](images/ui-desktop-top.png)

![Rota Segura — simulator with result and local factors, Portuguese](images/ui-desktop-simulator.png)

**Web page (English).** The whole interface switches language; canonical values sent to the API do not change.

![Rota Segura — simulator and result, English](images/ui-desktop-en.png)

**Mobile (390 px).** The page has no horizontal overflow; the wide priority table scrolls inside its wrapper.

![Rota Segura — mobile top](images/ui-mobile-top.png)
![Rota Segura — mobile simulator and result](images/ui-mobile-simulator.png)
![Rota Segura — mobile priority table](images/ui-mobile-priorities.png)

**Full page (long screenshots).** The complete page in Portuguese and English: simulator, priorities, overview, model, limitations and API.

- [Full page, Portuguese](images/ui-full-pt.png)
- [Full page, English](images/ui-full-en.png)

**Deployment proof.**

![Rota Segura served by the Docker container](images/docker-desktop-top.png)

![Rota Segura served through the kind Service on port 8080](images/kind-desktop-top.png)

![Terminal transcript: Docker build and container tests](images/docker-terminal.png)

![Terminal transcript: kind rollout and Service tests](images/kind-terminal.png)

The raw logs behind the terminal transcripts are in `deployment/`.

---

## 9. Limitations and responsible use

- **Conditional on a crash.** Rota Segura estimates the probability of a fatal outcome **given that a crash was recorded**. It is not a forecast of where crashes will occur; there is no exposure data (traffic volume, vehicle-kilometres, population) in the dataset.
- **Association, not causation.** The features are contextual and coarse. Speed, vehicle type, lighting quality, seat-belt use, alcohol, driver behaviour, road surface and emergency-response time are not observed.
- **Incomplete coverage.** Only crashes recorded by the PRF on federal highways are included. Under-reporting, reporting changes and state/municipal roads are outside the data.
- **Modest discrimination.** ROC-AUC ≈ 0.71 and PR-AUC ≈ 0.17 mean the ranking is useful but far from deterministic. At the 0.12 threshold about one in six flagged crashes is fatal and about two in three fatal crashes are not flagged. The error analysis in the notebook shows missed fatal crashes are over-represented in urban, daytime and dual-carriageway contexts, which are common and individually lower-risk. A low score is not a guarantee.
- **Threshold is a policy choice.** 0.12 assumes a review capacity near 15% of crashes. A different queue or team needs its own threshold, and bands should be reviewed together.
- **Not for individual decisions.** It scores crash contexts and segments, never people, drivers or vehicles, and must not be used for enforcement, insurance or automated sanctions.
- **Temporal drift and fairness.** Learned from 2023–2024 and tested on 2025; fleet, enforcement, weather, reporting and road works can shift the relationship. Rare highways and states have little data; subgroup performance by state or region was not used to set the threshold and should be reviewed before operational use.
- **Local deployment evidence.** Docker and kind ran on the author's machine (Windows + Docker Desktop + kind). No public cloud URL was provisioned for this submission; the image and manifests are portable to any container host or Kubernetes cluster.

Next steps that would add real value: join exposure and road-inventory data (traffic, lanes, speed limits, lighting, curvature, response time); add a separate crash-frequency model; evaluate rolling-origin temporal validation and calibration drift once more years are available; co-design the threshold and review workflow with PRF analysts; test fairness by state and region; publish a model card and a data sheet with versioned data and models.

---

## 10. Reproducibility and consistency

- **Data pinned:** three committed ZIPs with SHA-256 checks in `common.ensure_data()`; the notebook, `train.py` and tests call the same loader. Raw files are unmodified PRF snapshots.
- **Environment pinned:** `pyproject.toml`, `uv.lock` and `.python-version`; the Docker image installs the lock with `uv sync --locked --no-dev`.
- **Single source of truth:** `common.py` defines features, target, split years, threshold, bands, options and metrics for the notebook, training and serving. `train.py` imports `common`; `predict.py` and `app.py` read only the metadata produced by `train.py` and verify the model SHA-256 before unpickling.
- **Protocol:** fixed seed (42), temporal split, selection on 2024 only, refit on 2023 + 2024, 2025 scored once. The notebook repeats the production fit and fails loudly if its 2025 metrics or segment top-1 disagree with `model_metadata.json`.
- **Consistency checks:** `tests/test_common.py`, `tests/test_api.py` (16 tests), `scripts/test_service.py`, `scripts/test_ui.py` and `scripts/check_ui_browser.py`. The notebook also asserts in code that its SHAP importance equals `train.global_importance` to 1e-9, and fails loudly if its 2025 metrics, row counts, threshold or top segment disagree with `model_metadata.json` (all checks passed in the committed execution).
- **Known non-determinism:** a clean re-run of `train.py` into a temporary output directory on 26 December 2026 reproduced the same metrics, metadata and `model.bin` SHA-256 (`806c27b6…`). The artifact is deterministic for the pinned lock and this machine, but a different library version or CPU can change floating-point details. Always compare `model_metadata.json` and restart the service after retraining.
- **Source links documented:** `data/README.md` records the PRF landing page, the exact Google Drive file IDs linked by its 2023–2025 occurrence rows on 26 December 2026 and the SHA-256 pins, so a reviewer can verify the snapshot even if the page changes.

### Capstone 2 checklist

| Criterion | Where it is addressed |
| --- | --- |
| Problem description (2) | Section 1; hero and simulator on the page; task, decision, users and non-goals are explicit |
| EDA (2) | Section 7.1; notebook §3 with rate plots, hourly curve, state ranking, sample sizes and caveats |
| Model training (3) | Section 7.2–7.4; notebook §5–§7: prior and rule baselines, logistic regression, random forest, HistGradientBoosting, XGBoost tuning with early stopping, threshold, calibration, bootstrap, test, SHAP |
| Notebook to script (1) | `train.py` fits the selected pipeline, evaluates test once and writes artifacts; the notebook asserts consistency with its metadata |
| Reproducibility (1) | Pinned data, lockfile, seed, shared `common.py`, notebook-to-script checks, tests and logs in this README |
| Model deployment (1) | `predict.py` + `app.py` FastAPI service with `/predict`, `/explain`, `/health`; served locally at <http://localhost:9696/> with the command in section 4 |
| Dependencies (2) | `pyproject.toml`, `uv.lock`, `.python-version`; serving image installs locked dependencies only |
| Containerization (2) | `Dockerfile`, `.dockerignore`, non-root image; build log and tests in `deployment/docker-*.log` |
| Cloud / remote deployment (2) | `k8s/deployment.yaml`, `k8s/service.yaml`, `scripts/run_kind.sh`; 2 replicas, probes, resources, security context; kind rollout and live tests in `deployment/kind-*.log` and screenshots in section 8 (local cluster; no public cloud URL) |

---

## 11. Credits

- Data: Polícia Rodoviária Federal (Brazil), *Acidentes agrupados por ocorrência* (BAT), 2023–2025, open data. This project is independent and not endorsed by the PRF.
- Course: [DataTalks.Club Machine Learning Zoomcamp](https://github.com/DataTalksClub/machine-learning-zoomcamp).
- Libraries: scikit-learn, XGBoost, pandas, NumPy, FastAPI, uvicorn, Pydantic, matplotlib, Jupyter, pytest and Playwright (optional browser check).
- This is a new, standalone project for Capstone 2. It does not reuse the dataset or code of the author's Capstone 1 (B2W review triage) or midterm (Ames housing).
