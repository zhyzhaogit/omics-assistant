import { beforeEach, describe, expect, it } from 'vitest';
import { previewToState } from './storeHelpers';
import { useOmicsStore } from './useOmicsStore';

describe('previewToState (P1-5 scientific artifact normalization)', () => {
  it('maps HTML report previews with html_content and content_url without falling into plain text', () => {
    const state = previewToState({
      kind: 'html',
      name: 'multiqc_report.html',
      content_url: '/api/v1/sessions/s1/artifacts/a1/content',
      html_content: '<html><body><h1>MultiQC</h1></body></html>',
      content: '<html><body><h1>MultiQC</h1></body></html>',
      truncated: false,
    });

    expect(state).toMatchObject({
      kind: 'html',
      name: 'multiqc_report.html',
      content: '<html><body><h1>MultiQC</h1></body></html>',
      contentUrl: '/api/v1/sessions/s1/artifacts/a1/content',
      truncated: false,
    });
  });

  it('maps PDF previews with inline content_url and separate download_url', () => {
    const backendShape = previewToState({
      kind: 'pdf',
      name: 'figure1.pdf',
      content_url: '/api/v1/sessions/s1/artifacts/a2/content?inline=1',
      download_url: '/api/v1/sessions/s1/artifacts/a2/content',
    });

    expect(backendShape).toMatchObject({
      kind: 'pdf',
      name: 'figure1.pdf',
      inlineUrl: '/api/v1/sessions/s1/artifacts/a2/content?inline=1',
      downloadUrl: '/api/v1/sessions/s1/artifacts/a2/content',
    });

    // Fallback when download_url is omitted and content_url has no inline query
    const fallbackShape = previewToState({
      kind: 'pdf',
      name: 'supplement.pdf',
      content_url: '/api/v1/sessions/s1/artifacts/a3/content',
    });
    expect(fallbackShape.inlineUrl).toBe('/api/v1/sessions/s1/artifacts/a3/content?inline=1');
    expect(fallbackShape.downloadUrl).toBe('/api/v1/sessions/s1/artifacts/a3/content');
  });

  it('maps structured notebook previews matching backend P1-5 contract', () => {
    const state = previewToState({
      kind: 'notebook',
      name: 'qc_pipeline.ipynb',
      content_url: '/api/v1/sessions/s1/artifacts/a4/content',
      language: 'python',
      nbformat: 4,
      cell_count: 5,
      truncated: true,
      cells: [
        { index: 0, cell_type: 'markdown', source: '# QC Report' },
        {
          index: 1,
          cell_type: 'code',
          execution_count: 2,
          source: 'print("ok")',
          outputs: [{ output_type: 'stream', name: 'stdout', text: 'ok\n' }],
        },
      ],
    });

    expect(state.kind).toBe('notebook');
    expect(state.language).toBe('python');
    expect(state.totalCells).toBe(5);
    expect(state.truncated).toBe(true);
    expect(state.cells).toHaveLength(2);
    expect(state.cells?.[1]).toMatchObject({
      cellType: 'code',
      executionCount: 2,
      source: 'print("ok")',
    });
    expect(state.cells?.[1].outputs?.[0]).toMatchObject({
      outputType: 'stream',
      streamName: 'stdout',
      text: 'ok\n',
    });
  });

  it('maps code previews from explicit kind="code" and filename extensions', () => {
    const rCode = previewToState({
      kind: 'code',
      name: 'deseq2.R',
      language: 'r',
      extension: '.R',
      content: 'library(DESeq2)\n',
      truncated: false,
    });
    expect(rCode).toMatchObject({
      kind: 'code',
      name: 'deseq2.R',
      language: 'r',
      content: 'library(DESeq2)\n',
    });

    const jsonFallback = previewToState({
      kind: 'text',
      name: 'metrics.json',
      content: '{"ok": true}',
    });
    expect(jsonFallback).toMatchObject({
      kind: 'code',
      name: 'metrics.json',
      language: 'json',
    });
  });
});

describe('artifactSlice artifact anchor contract', () => {
  beforeEach(() => {
    useOmicsStore.setState({
      artifactAnchors: [],
      inputFocusNonce: 0,
    });
  });

  it('adds anchors, deduplicates by path, increments inputFocusNonce, removes, and clears', () => {
    const store = useOmicsStore.getState();
    store.addArtifactAnchor({
      id: 'artifact-1',
      name: 'volcano.png',
      path: 'results/volcano.png',
      kind: 'image',
    });

    expect(useOmicsStore.getState().artifactAnchors).toEqual([
      { id: 'artifact-1', name: 'volcano.png', path: 'results/volcano.png', kind: 'image' },
    ]);
    expect(useOmicsStore.getState().inputFocusNonce).toBe(1);

    // Re-adding same path deduplicates but still bumps focus nonce
    useOmicsStore.getState().addArtifactAnchor({
      id: 'artifact-1',
      name: 'volcano.png',
      path: 'results/volcano.png',
      kind: 'image',
    });
    expect(useOmicsStore.getState().artifactAnchors).toHaveLength(1);
    expect(useOmicsStore.getState().inputFocusNonce).toBe(2);

    // Adding second distinct path appends
    useOmicsStore.getState().addArtifactAnchor({
      id: 'artifact-2',
      name: 'de.csv',
      path: 'results/de.csv',
      kind: 'table',
    });
    expect(useOmicsStore.getState().artifactAnchors).toHaveLength(2);
    expect(useOmicsStore.getState().inputFocusNonce).toBe(3);

    // Remove by path
    useOmicsStore.getState().removeArtifactAnchor('results/volcano.png');
    expect(useOmicsStore.getState().artifactAnchors).toEqual([
      { id: 'artifact-2', name: 'de.csv', path: 'results/de.csv', kind: 'table' },
    ]);

    // Clear all
    useOmicsStore.getState().clearArtifactAnchors();
    expect(useOmicsStore.getState().artifactAnchors).toEqual([]);
  });
});
