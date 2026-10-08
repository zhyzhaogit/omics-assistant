import { describe, it, expect } from 'vitest';
import { summarizeTaskTitle } from './taskTitler';

describe('summarizeTaskTitle', () => {
  it('summarizes bulk RNA-seq DESeq2 prompts cleanly without conversational noise', () => {
    const prompt = '请完成一次 Bulk RNA-seq 的 DESeq2 差异表达分析。使用模拟表达矩阵，对比 Tumor 和 Normal 两组，找出差异表达基因并绘制火山图。';
    expect(summarizeTaskTitle(prompt)).toBe('Bulk RNA-seq DESeq2 差异表达分析');
  });

  it('summarizes single-cell RNA-seq Scanpy clustering prompts', () => {
    const prompt = '帮我运行单细胞转录组测序分析，使用 scanpy 进行高变基因筛选和 UMAP 聚类分析。';
    expect(summarizeTaskTitle(prompt)).toBe('单细胞 RNA-seq 降维聚类分析');
  });

  it('summarizes survival analysis prompts', () => {
    const prompt = '分析临床队列的 Kaplan-Meier 生存曲线并进行 log-rank 检验。';
    expect(summarizeTaskTitle(prompt)).toBe('临床队列 Kaplan-Meier 生存分析');
  });

  it('summarizes CRISPR target design prompts', () => {
    const prompt = '针对 TP53 外显子区域进行 CRISPR 靶点扫描与特异性引物设计';
    expect(summarizeTaskTitle(prompt)).toBe('CRISPR 靶点识别与引物设计');
  });

  it('does not classify negated RNA tools as the task domain', () => {
    const prompt = '比较 treated 与 control 的代谢组丰度，只做描述性分析；不要使用 RNA-seq、DESeq2 或 edgeR。';
    expect(summarizeTaskTitle(prompt)).toBe('代谢组丰度比较分析');
  });

  it('does not match ASCII keywords embedded inside longer identifiers', () => {
    const prompt = 'Create started_marker.txt, print STARTED, then sleep for 30 seconds.';
    expect(summarizeTaskTitle(prompt)).not.toBe('高通量测序数据质控与序列比对');
  });

  it.each([
    ['Run STAR alignment for the uploaded reads.'],
    ['Run FastQC on the uploaded FASTQ files.'],
  ])('still recognizes standalone sequencing tool keywords: %s', (prompt) => {
    expect(summarizeTaskTitle(prompt)).toBe('高通量测序数据质控与序列比对');
  });

  it('cleans leading prefixes and extracts concise general title when no domain pattern matches', () => {
    const prompt = '请帮我写一个 Python 脚本来解析 FASTA 文件。';
    expect(summarizeTaskTitle(prompt)).toBe('写一个 Python 脚本来解析 FASTA 文件');
  });

  it('handles empty or whitespace prompts with fallback', () => {
    expect(summarizeTaskTitle('')).toBe('未命名分析任务');
    expect(summarizeTaskTitle('   ', 'Custom Fallback')).toBe('Custom Fallback');
  });
});
