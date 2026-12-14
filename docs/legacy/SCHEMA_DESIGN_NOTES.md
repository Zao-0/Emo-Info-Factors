# FinLM schema contracts — 1.0.0-rc1

RC1 的新增与迁移规则以 [FINALIZATION.md](FINALIZATION.md) 为准。以下保留既有存储、时点和训练数据约束。

Implemented against the complete `00_PROJECT_SPEC.md` v0.1 and the schema-finalization task. This RC1 release contains sixteen schemas including common, snapshots, economic_action, event_episode and exposure. The exact delivered paths are in [SCHEMA_FILES.md](SCHEMA_FILES.md). The source specification and existing task prompts are unchanged.

## Boundaries and identity

| Contract | Stored record |
| --- | --- |
| `raw_news` | One immutable source-document content revision, including permitted content and collection metadata |
| `structured_event` | One extraction revision of a pinned raw document, with zero or more source assertions/events and local evidence ledgers |
| `entity` | One economic entity profile state, including parent IDs and business scope |
| `relationship` | One directed, scoped economic edge state |
| `security_mapping` | One issuer/security mapping state; no mapping record is required for private entities |
| `snapshot` | Exact membership of a quarterly or current entity, relationship, or mapping snapshot |
| `event_cluster` | Exactly one economic action, constituent event assertions and report ledger |
| `event_asset` | One deterministic justification linking a pinned event to a security at a decision cutoff |
| `market_context` | Instrument definition, natural denomination and continuous-futures construction metadata |
| `factor_definition` | Versioned definition and operational meaning, without historical value matrices |
| `impact_output` | Stock-day semantic measurements, information state, and optional supervised forecasts |
| `quant_dataset` | Discriminated `manifest` or `row`; definitions and policies live once in the manifest |
| `common` | Reused types, provenance, timestamps, units, targets and references; not a record validator |

Stable IDs have type prefixes (`doc_`, `evt_`, `epi_`, `ent_`, `rel_`, `sec_`, etc.) followed by 3–96 lowercase letters, digits, underscores or hyphens. Producers should use UUID/hash tokens after prefixes for data objects; readable, registry-managed names suit factors. Synthetic fixtures use readable tokens. Tickers are attributes, never global identifiers. Renames preserve entity/security IDs; distinct share classes get distinct security IDs.

Every concrete record has an immutable `rec_` ID, exact `schema_version`, and `recorded_at`. Foreign references pin both the stable ID and the record ID. An event reference pins its containing extraction record as well as its event ID. Stable IDs do not depend on array position. A new extraction correction can retain event IDs and append a new document/extraction record; each genuinely new lifecycle assertion gets a new event ID and shares an episode ID. Cross-source reports are reconciled by clusters rather than global ticker or headline matching.

`asset_id` from conceptual examples is standardized to `decision.security.security_id`; `event.schema.json` and `factor.schema.json` in the illustrative project tree become the requested `structured_event.schema.json` and `factor_definition.schema.json`. This is a representation clarification, not an architectural change.

## Time and immutable history

All comparison timestamps are RFC 3339 UTC strings ending in `Z`, with at most six fractional digits. Economic time points carry explicit `year`, `month`, `date`, or `instant` precision, so October 2023 is not falsely asserted to mean October 1 at midnight. Economic intervals are half-open `[valid_from, valid_to)`. Null bounds mean unknown start or unknown/open end, not missing knowledge timestamps. Omitted optional fields mean no assertion was supplied.

`known_from` is the earliest defensible public availability of this exact assertion, including any dependencies. `available_at` is when this representation was ready in the pipeline; it cannot precede its public knowledge time. `recorded_at` is the immutable write/export time. Raw records additionally retain first receipt, retrieval, original timestamp text/timezone, UTC, New York and Shanghai timestamps. A late-discovered relationship can have `valid_from = 2023-10`, `known_from = 2024-03`, and a much later backfill `available_at`.

Datasets explicitly choose one replay mode:

- `public_information_replay`: filter by `known_from`. This permits source-grounded historical reconstruction performed later. It models public information, and does not claim the pipeline actually produced outputs then.
- `operational_replay`: filter by `available_at`, including snapshot creation time. This replays actual pipeline availability.

Never fabricate early processing timestamps to make backfills pass operational replay. Fitted normalization, supervised models, and model-generated features still require training cutoffs before the decision in either mode. Source publication does not justify backdating an external enrichment or a later correction. Public replay of retrospectively selected hotspots remains potentially biased; scope selection time and hotspot rule version are retained for the research admission policy.

Append revisions with `supersedes_record_id`; never close an earlier record by writing a future `known_to` into it. Knowledge end is derived from eligible successors at replay time. Corrections preserve stable identity. Snapshots contain one selected state per identity and reject a superseded state when its replacement was known by the snapshot cutoff. The profile/edge `snapshot_version` identifies its originating export; unchanged records can be carried into later manifests without copying or rewriting them. The manifest's own version identifies current membership.

Quarterly snapshots pin members and a SHA-256 digest of the sorted record-ID array; membership can be empty when coverage is genuinely empty. Their knowledge cutoff precedes the quarter's declared first decision. Current updates use `mode=latest`. A historical release can build quarterly manifests back to 2020Q1 without changing these contracts; this task does not create historical market data. Storage must enforce record-ID immutability and frozen-artifact write protection; JSON Schema cannot enforce database permissions.

Economic-bound comparisons use the beginning of the stated period. This convention selects reported calendar periods without converting stored precision into an exact source assertion; intraperiod uncertainty remains explicit. Unknown economic bounds do not override the public-knowledge filter. Relationships/mappings known to be expired or not yet effective cannot be used in links.

## Facts, inferences, measurements and missingness

Assertions and numerical/categorical measurements carry provenance. derived explicitly records a mathematical operation and ordered measurement inputs; it is not semantic inference. `observed` requires local evidence IDs. `inferred` requires local evidence IDs plus a method. Neither may use an external source disguised as supplied-document evidence. `enriched` requires a separately named and versioned external source, its reference, disclosure time and retrieval time. Evidence pins raw content hashes and records, with text/table/page/document locators. Quotes are optional so a locator can be retained when content retention is restricted.

Taxonomy, roles, actions, event status, lifecycle, conditions, semantic channels, interpretations and measurements all preserve provenance. A source-grounded extraction is rejected by the semantic validator if any enrichment appears. Provenance validates traceability, not the truth of the underlying claim or whether a quotation entails an interpretation; those remain extraction quality checks.

Numerical evidence stores metric, a value cell, unit, value type, reference period, scope and provenance. `percent` stores 23.3 for 23.3%; `ratio` stores 0.233; `basis_point` stores 25 for 25 bp. Currency amounts require a currency; currency-per-unit also requires its denominator. Counts must be nonnegative integers. Unclear units use `unit_unknown` and `unit_ambiguous` missingness, not a guessed numeric scale. Raw measurements remain distinct from normalized factors.

Value cells are either `{"status":"present","value":0}` or `{"status":"missing","reason":"feed_missing"}` (with other explicit reasons). Missing cells cannot also contain values. Supported reasons distinguish unreported/not-applicable data, feed coverage, link failure, ambiguous units, no event, insufficient history, unobserved labels and unavailable models. A complete count with no matching events may legitimately be present zero; a missing feed cannot be encoded as that zero. An empty numerical-evidence array on textual guidance makes no numerical claim. Extraction coverage distinguishes complete, partial and no-events documents. Expected feature columns must still appear in a dataset row as reason-coded cells when absent.

## Episodes, hierarchy and clustering

An episode groups different economic actions; a cluster groups repeated accounts of exactly one action. Neither implicitly rewrites the other. Guidance and decisions may carry an expected effective date; neither may carry an actual realization or resolution. Later implementation/resolution records can reference earlier stages, provided episode IDs agree and times are causal. An actual effective date after the new record's knowledge time is rejected.

Hierarchy stores parent links only; children are derived to prevent inconsistent reciprocal arrays. Relations point from the named source to target according to the versioned directional vocabulary. `supplier_of` means source supplies target; `customer_of` is its directed converse. For symmetric relations, producers should canonicalize the entity pair, rather than creating duplicate economic edges. Business-unit/product/technology/geographic scope is explicit. Linking checks the pinned profile/graph snapshots and prevents the Ascend fixture from using Automotive relationships.

Clusters preserve pinned event members and explicit action IDs, plus report IDs, outlet IDs and provenance roots. Action IDs resolve to formal economic_action records; independent_action_count counts resolved identities only. Counts are recomputed separately. The supplier episode has two reports from one synthetic outlet, one reporting root, and four canonical actions in separate clusters: the controversy assertion plus three customer investigations. Filtering to investigations yields three customer actions; another article repeating the allegation creates no new action. Action/root reconciliation is a clustering decision whose evidence must be retained, not a number invented by the validator.

Event–Asset links default to one graph edge and require an explicit limit. More than one requires an override reason. An edge stores both its canonical relationship reference and actual traversal direction. Direct mentions use distance zero; hierarchy uses the profile parent reference; exposure links use the pinned profile and a rule/explanation. No learned relevance score is present. Semantic economic relevance for broad macro/industry/policy links still belongs to the versioned deterministic linking rules; structural validity alone is not evidence that a link is economically sensible.

## Market context, factors, impact and labels

Context instruments have `universe_role=market_context` and separate IDs. They retain natural currency, quote unit, provider symbol and calendar. Continuous futures require a roll rule/version, lag, adjustment method, immutable-vintage policy and documented row fields for active contract, raw price, roll event and continuous return. This metadata does not calculate prices or silently revise pre-roll history.

Traditional factor definitions permit only open/high/low/close/volume/amount/turnover dependencies. The initial pool's approximately 100 factors are a later factor-engine deliverable, not 100 definitions fabricated in this schema task. `validate_initial_factor_pool` enforces the specification's **≤30%** window-derived limit across a supplied library. Four representative definitions demonstrate traditional, event-semantic, information-state and context classes. Formulas are documented expressions, not executable untrusted code. Learned and latent classes remain separately tagged.

Impact records separate `semantic_measurements`, `information_state` and `learned_predictions`. Rule outputs use explicit unavailable/not-applicable status and null predictions. Learned output pins a model artifact/version, training cutoff, prediction protocol and target. A learned feature cell must identify its generating model and be out of sample for research ingestion. Latent representation coordinates are not semantic measurements. The target contract accepts unique integer horizons 1–20 trading sessions; [1,3,5] is the default experiment configuration, not a schema constant. Prediction/label collections may be subsets of configured horizons.

The manifest pins feature definitions, context definitions, schema/registry versions, market-universe membership/version, source dataset version, target convention, cutoff policy, chronological splits, preprocessing and immutable shard references. Rows pin the manifest, profile/graph/mapping snapshots, stock-day decisions, impact outputs, input artifacts, features and labels. Price artifacts carry their own knowledge/availability times; foreign closes after the target cutoff are rejected.

`local-eod-v1` means 23:59:59.999999 on local calendar day t, with strictly earlier information eligible. Different cutoffs need different versioned policies/datasets. Labels use `close[t+1+h]/close[t+1]-1`; entry is next trading-session close and h is 1, 3 or 5. The validator requires a versioned ordered session calendar for realized labels and verifies the formula, including optional benchmark/residual adjustments. Future label observations live only in the labels section and cannot be feature lineage. Missing future labels are permitted without inventing prices. Training and evaluation must still purge overlapping target/sequence windows as appropriate; defining model splits and evaluation procedures is outside this schema task.

Residual mode is optional; it requires a separately versioned out-of-sample baseline. The target always records adjusted-close/total-return methodology. The schema does not select vendor corporate-action data or implement returns. Current-survivor and point-in-time universes are explicit; the surviving-stock fixture is engineering data, not an unbiased backtest. Nasdaq scope, stock-age rules, instrument lists, normalization and model configuration remain the configuration items already reserved by the specification.

## Validation and versioning

Structural validation uses [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12). Objects are closed, optional fields are genuinely optional, and record schema versions are exact. Python must enable `FormatChecker`: `format` is otherwise not an assertion by default. The validator uses a local `referencing.Registry`, with no network reference retrieval. This follows the [Python jsonschema validation API](https://python-jsonschema.readthedocs.io/en/stable/validate/) and [referencing API](https://referencing.readthedocs.io/en/stable/api/).

Three immutable JSON registries separate sources, hierarchical event taxonomy, and other controlled vocabularies. JSON was chosen over YAML to avoid a second parser and permit reproducible tooling. Schema keywords enforce structural categories, not evolving event/relationship/entity/channel/family names. Vocabulary membership, taxonomy parentage, local evidence resolution, timestamps, reference joins, snapshot membership, graph traversal, counts and target arithmetic are checked by `schema_validation.validate`.

`https://schemas.finlm.example/1.0.0/` is an identifier namespace, not a hosted service. All `$ref` targets resolve locally. Future releases must preserve these files and IDs under an immutable version directory/artifact. Vocabulary additions require a new registry version; structural additive releases use new exact schema IDs/versions. Old consumers are not promised to accept unknown fields. v1.x preserves field meanings, IDs and time/unit conventions; renamed fields, changed numerical scale, changed targets or time meanings require a major version and an explicit migration. Never relabel a frozen artifact to a new schema without validation and a new dataset release.

These checks deliberately do not authenticate sources, verify the factual meaning of prose, download holiday calendars, enforce legal retention permissions, evaluate every factor expression, inspect model training samples, or access external artifacts. Callers must supply complete dependency bundles and authoritative versioned calendars, verify external artifact bytes against hashes, and enforce immutable storage. Fixture artifact URNs are illustrative except for the local market-input and row-shard bytes checked in tests. Those are interface boundaries, not unfinished schema decisions.

No project-owner approval is needed to use this v1 contract. No material deviation from the authoritative project architecture was introduced.

## Run and consume

With Python 3.10+ (tested with Python 3.12):

```sh
python -m pip install -r requirements-schema.txt
python -m unittest discover -s tests -v
python -m schema_validation.validate
```

`SchemaSuite.validate(schema_name, record)` checks a single record structurally. `SchemaSuite.semantic(schema_name, record)` adds local semantic checks. `validate_bundle([(schema_name, record), ...], calendars)` runs all checks against a closed dependency set; calendars map `(calendar_id, calendar_version)` to ordered ISO session dates. Reject a batch when validation raises `ContractError`. These are validation utilities, not a pipeline implementation.

The checked-in schemas can be used directly without the authoring scripts. To regenerate this development release deterministically, run `python tools/build_schema_assets.py` then `python tools/build_schema_examples.py`; rerun tests before accepting changes. Do not regenerate into a previously published immutable release directory.

All valid/invalid fixtures are indexed by `examples/manifest.json`. Named company profiles and product scenarios are explicitly synthetic and are not historical financial claims. The five requested extraction scenarios plus a later implementation, revised entity profile, licensed-content restriction and learned-output example are included. See [SCHEMA_VALIDATION_REPORT.md](SCHEMA_VALIDATION_REPORT.md) for the final executed checks.
