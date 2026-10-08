import { describe, it, expect } from 'vitest';
import { parseSampleMatrixContent } from './matrixParser';

describe('parseSampleMatrixContent', () => {
  it('parses counts matrix with comma delimiter and auto-detects condition', () => {
    const csv = `gene_id,Sample_Donor1_ctrl,Sample_Donor1_treated,Sample_Donor2_ctrl,Sample_Donor2_treated
ENSG00000000003,120,450,110,480
ENSG00000000005,0,2,0,1`;

    const result = parseSampleMatrixContent(csv);
    expect(result.success).toBe(true);
    expect(result.matrixType).toBe('counts_matrix');
    expect(result.samples).toHaveLength(4);

    expect(result.samples[0]).toEqual({
      sampleId: 'Sample_Donor1_ctrl',
      donor: 'DONOR1',
      condition: 'control',
    });
    expect(result.samples[1]).toEqual({
      sampleId: 'Sample_Donor1_treated',
      donor: 'DONOR1',
      condition: 'treated',
    });
    expect(result.samples[2]).toEqual({
      sampleId: 'Sample_Donor2_ctrl',
      donor: 'DONOR2',
      condition: 'control',
    });
    expect(result.samples[3]).toEqual({
      sampleId: 'Sample_Donor2_treated',
      donor: 'DONOR2',
      condition: 'treated',
    });
  });

  it('parses tab-delimited counts matrix', () => {
    const tsv = `gene\tGSM123_dex\tGSM124_untreat\nENSG1\t10\t20`;
    const result = parseSampleMatrixContent(tsv);
    expect(result.success).toBe(true);
    expect(result.matrixType).toBe('counts_matrix');
    expect(result.samples).toHaveLength(2);
    expect(result.samples[0].condition).toBe('treated');
    expect(result.samples[1].condition).toBe('control');
  });

  it('parses sample sheet metadata table', () => {
    const sampleSheet = `sample_id,condition,donor,cell_type
S1,control,Donor_A,ASM
S2,treated,Donor_A,ASM
S3,control,Donor_B,ASM
S4,treated,Donor_B,ASM`;

    const result = parseSampleMatrixContent(sampleSheet);
    expect(result.success).toBe(true);
    expect(result.matrixType).toBe('sample_sheet');
    expect(result.samples).toHaveLength(4);
    expect(result.samples[0]).toEqual({
      sampleId: 'S1',
      condition: 'control',
      donor: 'Donor_A',
    });
    expect(result.samples[1]).toEqual({
      sampleId: 'S2',
      condition: 'treated',
      donor: 'Donor_A',
    });
  });

  it('handles empty or malformed input gracefully', () => {
    expect(parseSampleMatrixContent('').success).toBe(false);
    expect(parseSampleMatrixContent('only_one_col\n1').success).toBe(false);
  });
});
