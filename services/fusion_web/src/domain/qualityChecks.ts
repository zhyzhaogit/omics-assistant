const CHECK_NAME_LABELS: Record<string, { zh: string; en: string }> = {
  modality_specific_input_validation: {
    zh: '输入数据模态与格式校验',
    en: 'Modality Input Validation',
  },
  dual_engine_consensus_concordance: {
    zh: '双引擎一致性核验',
    en: 'Dual-Engine Consensus Check',
  },
  dual_engine_result_integrity: { zh: '双引擎结果完整性', en: 'Dual-engine result integrity' },
  valid_smiles: { zh: 'SMILES 格式检查', en: 'SMILES validity' },
  contrast_validity: { zh: '比较组有效性', en: 'Contrast validity' },
  non_empty_matrix: { zh: '矩阵非空检查', en: 'Matrix contents' },
  non_empty_metadata: { zh: '元数据非空检查', en: 'Metadata contents' },
  abundance_matrix_integrity: { zh: '丰度矩阵完整性', en: 'Abundance matrix integrity' },
  multiple_testing_control: {
    zh: '多重检验校正核查',
    en: 'Multiple Testing Control',
  },
  biological_replication: {
    zh: '生物学重复数核查',
    en: 'Biological Replication Check',
  },
  count_matrix_integrity: {
    zh: '计数矩阵完整性校验',
    en: 'Count Matrix Integrity',
  },
  design_matrix_full_rank: {
    zh: '实验设计矩阵满秩检验',
    en: 'Design Matrix Full-Rank Check',
  },
  sample_metadata_match: {
    zh: '样本与元数据对齐校验',
    en: 'Sample-Metadata Alignment',
  },
  scrna_mitochondrial_qc: {
    zh: '单细胞线粒体读段质控',
    en: 'scRNA-seq Mitochondrial QC',
  },
  scrna_doublet_qc: {
    zh: '单细胞多胞体 (Doublet) 筛查',
    en: 'scRNA-seq Doublet QC',
  },
  scrna_donor_pseudoreplication: {
    zh: '供体生物学重复与伪重复核查',
    en: 'Donor Pseudoreplication Guard',
  },
  survival_time_event_integrity: {
    zh: '生存随访时间与终点事件校验',
    en: 'Survival Time & Event Integrity',
  },
  survival_events_per_variable: {
    zh: '每变量事件数 (EPV) 功效核查',
    en: 'Events-Per-Variable (EPV) Check',
  },
  survival_ph_assumption: {
    zh: '等比例风险 (PH) 假设趋势核查',
    en: 'Proportional Hazards Trend Check',
  },
  survival_covariate_adjustment: {
    zh: '生存混杂协变量调整核查',
    en: 'Survival Covariate Adjustment',
  },
  omics_missingness_qc: {
    zh: '组学丰度矩阵缺失率与 MNAR 质控',
    en: 'Omics Missingness & MNAR QC',
  },
  omics_intensity_scale_qc: {
    zh: '定量强度对数尺度核查',
    en: 'Quantitative Scale Consistency',
  },
  abundance_scale_check: {
    zh: '定量强度对数尺度核查',
    en: 'Quantitative Scale Consistency',
  },
  confounded_batch_design: {
    zh: '批次混杂平衡检验',
    en: 'Batch Confounding Balance',
  },
};

export function formatCheckName(name: string, isZh: boolean): string {
  const mapped = CHECK_NAME_LABELS[name];
  if (mapped) return isZh ? mapped.zh : mapped.en;
  return name.replace(/_/g, ' ');
}
