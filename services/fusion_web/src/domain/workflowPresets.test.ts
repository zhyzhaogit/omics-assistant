import { describe, expect, it } from 'vitest';
import { WORKFLOW_PRESETS } from './workflowPresets';

describe('single-cell workflow preset', () => {
  const preset = WORKFLOW_PRESETS.find(({ id }) => id === 'scrna-seq');

  it('delivers QC and UMAP independently of Leiden in both languages', () => {
    expect(preset?.promptZh).toMatch(/先交付质控摘要和 UMAP 图.*仅当.*导入 igraph 和 leidenalg.*才运行 Leiden/);
    expect(preset?.promptEn).toMatch(
      /QC summary and UMAP plot first.*Leiden.*only if both igraph and leidenalg import/,
    );
  });

  it('requires explicit consent and reports skipped work when imports fail', () => {
    expect(preset?.promptZh).toMatch(/包名和原因.*跳过聚类和 Marker 鉴定.*安装依赖或改用其他聚类算法.*明确同意/);
    expect(preset?.promptEn).toMatch(/affected package.*clustering and marker detection were skipped/);
    expect(preset?.promptEn).toContain(
      'explicit approval before installing packages or switching clustering algorithms',
    );
  });
});
