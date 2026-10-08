# Public-data acceptance fixtures

These are bounded test fixtures, not a general omics ingestion framework. Never
commit downloads, credentials, independent reference results or browser profiles.
Preparation uses existing Python and the existing R-base image; installs are not
required. Model uploads contain only the matrices and necessary metadata.

## Sources and scientific limits

- **RNA:** Bioconductor [airway 1.32.0](https://bioconductor.org/packages/release/data/experiment/html/airway.html),
  [GSE52778](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE52778),
  [Himes et al. 2014](https://doi.org/10.1371/journal.pone.0099625). Integer counts;
  four human airway smooth-muscle donors, each untreated and exposed to 1 µM
  dexamethasone for 18 hours. Block on donor. Before analysis, retain the 2,000
  greatest total-count genes across all eight samples (ties by Ensembl ID).
  This group-blind subset defines the FDR universe; it is not the full transcriptome.
  The package declares LGPL; this is local public-data acceptance, not a
  commercial data-license assessment.
- **Metabolomics:** [Workbench ST000001 / AN000001](https://www.metabolomicsworkbench.org/data/DRCCMetadata.php?Mode=Study&StudyID=ST000001),
  public Arabidopsis data, official summary CC BY 4.0. GC-TOF/EI positive-mode
  peak heights, all 102 metabolites and 24 samples retained without imputation
  or transformation. Two genotypes × two wounding conditions, six reported
  samples/cell. Biological-unit independence is **unverified**, not six confirmed
  biological replicates. Within-Ws wounded/control summaries are descriptive;
  do not infer significance, p/FDR or causation from this fixture alone.

## Acquire into a fresh ignored directory

Run from the repository root. Do not reuse or overwrite an existing raw directory.
Endpoints may change: a hash mismatch requires source review, not silent updating.

```bash
REPO="$PWD"
BASE="$(mktemp -d "$REPO/.runtime/public-fixtures-XXXXXX")"
mkdir -p "$BASE"/{raw,inputs/rna,inputs/metabolomics,reference}
curl -LfsS https://bioconductor.org/packages/release/data/experiment/src/contrib/airway_1.32.0.tar.gz \
  -o "$BASE/raw/airway_1.32.0.tar.gz"
tar -xOzf "$BASE/raw/airway_1.32.0.tar.gz" airway/data/airway.RData \
  > "$BASE/raw/airway_1.32.0_airway.RData"
for kind in summary factors analysis data mwtab; do
  name="ST000001_${kind}.json"
  case "$kind" in analysis|data|mwtab) name="ST000001_AN000001_${kind}.json";; esac
  curl -LfsS "https://www.metabolomicsworkbench.org/rest/study/study_id/ST000001/$kind" \
    -o "$BASE/raw/$name" || exit 1
done
(cd "$BASE/raw" && sha256sum -c "$REPO/scripts/acceptance/raw-sha256sums.txt") || exit 1
chmod a-w "$BASE/raw"/*
```

## Prepare and validate

The R script deliberately reads this pinned serialized assay using base R; it
fails on unexpected storage/dimensions rather than installing Bioconductor.

```bash
docker run --rm --pull never --network none \
  -v "$BASE/raw/airway_1.32.0_airway.RData:/data/airway.RData:ro" \
  -v "$PWD/scripts/acceptance/prepare_airway_subset.R:/work/prepare.R:ro" \
  -v "$BASE/inputs/rna:/output" --entrypoint Rscript \
  local/biomni-executor-r-base:latest /work/prepare.R /data/airway.RData /output
python3 scripts/acceptance/prepare_metabolomics.py "$BASE/raw" "$BASE/inputs/metabolomics"
python3 scripts/acceptance/verify_public_fixtures.py "$BASE"
```

The checker validates shape, numeric values, unique IDs, alignment and design,
then writes exact raw/input hashes to private `reference/fixture_integrity.json`.
Hash and independently inspect model outputs; reproduce delivered scripts in a
fresh directory, leaving the original results frozen. Successful execution is
not independent proof of scientific correctness.

## Independently check delivered results

The result checkers are argument-driven and contain no account, project,
session or workspace paths. Run them in the existing executor image; do not
install host packages. Inputs and delivered results are mounted read-only.

```bash
RNA_RESULTS=/absolute/path/to/downloaded/rna-results
docker run --rm --pull never --network none \
  -v "$BASE/inputs/rna:/inputs:ro" \
  -v "$RNA_RESULTS:/results:ro" \
  -v "$PWD/scripts/acceptance/check_rna_results.py:/check.py:ro" \
  --entrypoint python3 local/biomni-executor:latest \
  /check.py --inputs /inputs --results /results

METABOLOMICS_RESULTS=/absolute/path/to/downloaded/metabolomics-results
docker run --rm --pull never --network none \
  -v "$BASE/inputs/metabolomics:/inputs:ro" \
  -v "$METABOLOMICS_RESULTS:/results:ro" \
  -v "$PWD/scripts/acceptance/check_metabolomics_results.py:/check.py:ro" \
  --entrypoint python3 local/biomni-executor:latest \
  /check.py --inputs /inputs --results /results
```

`check_rna_results.py` verifies paired-design rank and direction, Wald
identities, normal-tail p-values, BH adjustment over the 2,000-gene universe,
gene-by-sample orientation, summaries and an independent label-free
median-ratio/within-donor effect estimate. It does not present another
PyDESeq2 run as independent evidence.

`check_metabolomics_results.py` independently recomputes all 102 WT-only
means, fold changes and log2 fold changes, rejects fatb-ko leakage and rejects
inferential columns. `analysis_manifest.json` is checked when present but is
optional so that the script can also check a fresh reproduction of the three
core outputs.

To test rerunnability, copy the frozen input CSVs and the delivered analysis
script into a new ignored temporary directory, run that script there in the
same executor image, and point the corresponding checker at the new output
directory. Compare hashes only after the checker passes. Expected warnings or
differences in invocation-relative paths must be recorded rather than hidden.
