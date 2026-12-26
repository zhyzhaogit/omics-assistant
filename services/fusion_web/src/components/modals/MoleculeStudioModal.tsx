import { useEffect, useRef, useState } from 'react';
import { AlertCircle, FlaskConical, Loader2, Plus, Sparkles, X } from 'lucide-react';
import { fusionClient, type ApiChemInspection } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';

const MOLECULE_PRESETS: Array<{ name: string; target: string; smiles: string }> = [
  {
    name: 'Osimertinib',
    target: 'EGFR T790M',
    smiles: 'COc1cc(N(C)CCN(C)C)c(NC(=O)C=C)cc1Nc2nccc(n2)c3cn(C)c4ccccc34',
  },
  {
    name: 'Dexamethasone',
    target: 'NR3C1',
    smiles: 'C[C@@H]1C[C@H]2[C@@H]3CCC4=CC(=O)C=C[C@]4(C)[C@@]3(F)[C@@H](O)C[C@]2(C)[C@@]1(O)C(=O)CO',
  },
  {
    name: 'Erastin',
    target: 'SLC7A11',
    smiles: 'CCOc1ccccc1-n2c(=O)c3ccccc3n(CCN4CCN(C(=O)Cc5ccc(Cl)cc5)CC4)c2=O',
  },
  {
    name: 'Gefitinib',
    target: 'EGFR',
    smiles: 'COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN4CCOCC4',
  },
];

export function MoleculeStudioModal() {
  const { t, locale } = useI18n();
  const isZh = locale === 'zh';

  const open = useUiStore((state) => state.moleculeStudioOpen);
  const setOpen = useUiStore((state) => state.setMoleculeStudioOpen);
  const pushToast = useUiStore((state) => state.pushToast);

  const draft = useOmicsStore((state) => state.composerDraft);
  const setDraft = useOmicsStore((state) => state.setComposerDraft);
  const addArtifactAnchor = useOmicsStore((state) => state.addArtifactAnchor);

  const [smiles, setSmiles] = useState(MOLECULE_PRESETS[0].smiles);
  const [name, setName] = useState(MOLECULE_PRESETS[0].name);
  const inspectionId = useRef(0);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<ApiChemInspection | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, setOpen]);

  const invalidateInspection = () => {
    inspectionId.current += 1;
    setResult(null);
    setError(null);
    setLoading(false);
  };

  const handleInspect = async (overrideSmiles?: string, overrideName?: string) => {
    const targetSmiles = (overrideSmiles ?? smiles).trim();
    const targetName = (overrideName ?? name).trim();
    if (!targetSmiles) return;
    const requestId = ++inspectionId.current;
    setResult(null);
    setLoading(true);
    setError(null);
    try {
      const inspected = await fusionClient.inspectMolecule(targetSmiles, targetName || undefined);
      if (requestId !== inspectionId.current) return;
      setResult(inspected);
      if (!inspected.valid) {
        setError(inspected.error || (isZh ? '无法解析分子结构。' : 'Could not parse this structure.'));
      }
    } catch (err) {
      if (requestId === inspectionId.current) setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (requestId === inspectionId.current) setLoading(false);
    }
  };

  useEffect(() => {
    if (open && !result && !loading) {
      void handleInspect();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const handleAttachMolecule = () => {
    if (!result || !result.valid) return;
    const label = (result.name || name || result.molecular_formula || 'Molecule').trim();
    const canonical = result.canonical_smiles || result.smiles;
    addArtifactAnchor({
      id: `chem:${canonical.slice(0, 24)}`,
      name: `${label} (${result.molecular_formula ?? 'SMILES'})`,
      path: `SMILES:${canonical}`,
      kind: 'molecule',
    });
    const summarySnippet = `[Molecule: ${label} | Formula: ${result.molecular_formula ?? 'N/A'} | SMILES: ${canonical} | MW (Da)=${result.mw ?? 'N/A'}, cLogP=${result.clogp ?? 'N/A'}, QED=${result.qed ?? 'N/A'}, Lipinski violations=${result.lipinski_violations ?? 'N/A'}]`;
    const nextDraft = draft.trim() ? `${draft.trim()}\n${summarySnippet}\n` : `${summarySnippet}\n`;
    setDraft(nextDraft);
    pushToast(isZh ? `已将分子 ${label} 附加至提问框` : `Attached ${label} to prompt composer`, 'success');
    setOpen(false);
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      data-testid="molecule-studio-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-xs"
      onClick={() => setOpen(false)}
    >
      <div
        className="oa-box flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-card text-foreground shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-start justify-between gap-3 border-b border-hairline bg-sidebar/70 px-5 py-4">
          <div>
            <div className="oa-seal-badge mb-1.5 inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-mono text-[10px] font-semibold">
              <FlaskConical className="h-3 w-3" />
              <span>RDKit · Lipinski · QED</span>
            </div>
            <h2 className="font-serif text-[19px] font-semibold text-foreground">{t('moleculeModalTitle')}</h2>
            <p className="mt-0.5 text-[12px] text-muted-foreground">{t('moleculeModalSubtitle')}</p>
          </div>
          <button
            type="button"
            aria-label={t('close')}
            onClick={() => setOpen(false)}
            className="rounded-lg p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5">
          {/* Quick Presets */}
          <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
            <span className="text-muted-foreground">{t('moleculePresetsLabel')}</span>
            {MOLECULE_PRESETS.map((preset) => (
              <button
                key={preset.name}
                type="button"
                onClick={() => {
                  setName(preset.name);
                  setSmiles(preset.smiles);
                  void handleInspect(preset.smiles, preset.name);
                }}
                className="inline-flex items-center gap-1 rounded-full border border-border/25 bg-sidebar px-2.5 py-0.5 font-mono text-[11px] text-foreground transition hover:bg-sidebar-accent cursor-pointer"
              >
                <span>{preset.name}</span>
                <span className="text-muted-foreground">({preset.target})</span>
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="block space-y-1 text-[12px] sm:col-span-2">
              <span className="font-medium text-foreground">{t('moleculeSmilesLabel')}</span>
              <input
                data-testid="molecule-smiles-input"
                type="text"
                value={smiles}
                onChange={(e) => {
                  invalidateInspection();
                  setSmiles(e.target.value);
                  setName('');
                }}
                placeholder="CCOc1ccccc1..."
                className="h-9 w-full rounded-lg border border-border/30 bg-background px-3 font-mono text-[12px] text-foreground outline-none focus:border-border"
              />
            </label>
            <label className="block space-y-1 text-[12px]">
              <span className="font-medium text-foreground">{t('moleculeNameLabel')}</span>
              <input
                data-testid="molecule-name-input"
                type="text"
                value={name}
                onChange={(e) => {
                  invalidateInspection();
                  setName(e.target.value);
                }}
                placeholder="e.g. Osimertinib"
                className="h-9 w-full rounded-lg border border-border/30 bg-background px-3 text-[12px] text-foreground outline-none focus:border-border"
              />
            </label>
          </div>

          <div className="flex items-center justify-end">
            <button
              type="button"
              data-testid="molecule-inspect-btn"
              disabled={!smiles.trim() || loading}
              onClick={() => void handleInspect()}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border/30 bg-sidebar px-3.5 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50 cursor-pointer"
            >
              {loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5 text-primary-text" />
              )}
              <span>{loading ? t('moleculeInspecting') : t('moleculeInspectBtn')}</span>
            </button>
          </div>

          {error ? (
            <div
              data-testid="molecule-error-banner"
              className="flex items-center gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2.5 text-[12px] text-rose-700 dark:text-rose-300"
            >
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          ) : null}

          {result && result.valid ? (
            <div
              data-testid="molecule-result-card"
              className="grid grid-cols-1 gap-4 rounded-xl border border-border/25 bg-sidebar/40 p-4 sm:grid-cols-2"
            >
              <div className="flex flex-col items-center justify-center rounded-xl border border-border/20 bg-white p-3 text-slate-900">
                {result.svg ? (
                  <img
                    data-testid="molecule-2d-svg"
                    src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(result.svg)}`}
                    alt={result.name || name || '2D Chemical Structure'}
                    className="max-h-[210px] w-auto object-contain"
                  />
                ) : (
                  <span className="font-mono text-[11px] text-slate-500">
                    {isZh ? '暂无二维结构图' : '2D depiction unavailable'}
                  </span>
                )}
                {result.molecular_formula ? (
                  <span className="mt-1 font-mono text-[11px] font-semibold text-slate-700">
                    {result.molecular_formula}
                  </span>
                ) : null}
              </div>

              <div className="space-y-3 text-[12px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-foreground">
                    {result.name || name || (isZh ? '分子' : 'Molecule')}
                  </span>
                  <span className="rounded-full bg-muted px-2.5 py-0.5 font-mono text-[10.5px] text-foreground">
                    {isZh ? 'Lipinski 违例数' : 'Lipinski violations'} {result.lipinski_violations ?? '—'}
                  </span>
                </div>

                <dl className="grid grid-cols-2 gap-2">
                  <div className="rounded-lg border border-border/15 bg-card px-2.5 py-1.5">
                    <dt className="text-[10.5px] text-muted-foreground">MW (Da)</dt>
                    <dd className="font-mono font-semibold text-foreground">{result.mw ?? '—'}</dd>
                  </div>
                  <div className="rounded-lg border border-border/15 bg-card px-2.5 py-1.5">
                    <dt className="text-[10.5px] text-muted-foreground">QED Score</dt>
                    <dd className="font-mono font-semibold text-primary-text">{result.qed ?? '—'}</dd>
                  </div>
                  <div className="rounded-lg border border-border/15 bg-card px-2.5 py-1.5">
                    <dt className="text-[10.5px] text-muted-foreground">cLogP</dt>
                    <dd className="font-mono font-semibold text-foreground">{result.clogp ?? '—'}</dd>
                  </div>
                  <div className="rounded-lg border border-border/15 bg-card px-2.5 py-1.5">
                    <dt className="text-[10.5px] text-muted-foreground">TPSA (Å²)</dt>
                    <dd className="font-mono font-semibold text-foreground">{result.tpsa ?? '—'}</dd>
                  </div>
                  <div className="rounded-lg border border-border/15 bg-card px-2.5 py-1.5">
                    <dt className="text-[10.5px] text-muted-foreground">HBD / HBA</dt>
                    <dd className="font-mono font-semibold text-foreground">
                      {result.hbd ?? '—'} / {result.hba ?? '—'}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-border/15 bg-card px-2.5 py-1.5">
                    <dt className="text-[10.5px] text-muted-foreground">Rotatable Bonds</dt>
                    <dd className="font-mono font-semibold text-foreground">{result.rotatable_bonds ?? '—'}</dd>
                  </div>
                </dl>
              </div>
            </div>
          ) : null}
        </div>

        <footer className="flex items-center justify-end gap-2 border-t border-hairline bg-sidebar/50 px-5 py-3">
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="h-8 rounded-lg border border-border/25 bg-card px-3 text-[12px] font-medium text-foreground hover:bg-sidebar-accent cursor-pointer"
          >
            {t('close')}
          </button>
          <button
            type="button"
            data-testid="molecule-attach-btn"
            disabled={!result || !result.valid}
            onClick={handleAttachMolecule}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-primary px-3.5 text-[12px] font-medium text-primary-foreground transition hover:brightness-95 disabled:opacity-50 cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>{t('moleculeAttachBtn')}</span>
          </button>
        </footer>
      </div>
    </div>
  );
}
