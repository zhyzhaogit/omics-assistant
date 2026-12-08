import { describe, it, expect } from 'vitest';
import { summarizeTaskTitle } from './taskTitler';

describe('summarizeTaskTitle', () => {
  it('strips conversational prefixes and preserves specific prompt entities instead of flattening into generic templates', () => {
    const prompt = '请直接调用 cBioPortal 公开 API，获取 TCGA 肺腺癌队列中 EGFR、KRAS、TP53 突变与生存数据。';
    const title = summarizeTaskTitle(prompt);
    expect(title).toContain('cBioPortal');
    expect(title).not.toBe('临床队列 Kaplan-Meier 生存分析');
    expect(title.length).toBeLessThanOrEqual(36);
  });

  it('cleans leading Chinese prefixes and keeps concise first clause intact', () => {
    const prompt = '请帮我写一个 Python 脚本来解析 FASTA 文件。';
    expect(summarizeTaskTitle(prompt)).toBe('写一个 Python 脚本来解析 FASTA 文件');
  });

  it('cleans leading English prefixes and preserves concise prompts', () => {
    const prompt = 'Please help me analyze TCGA-LUAD TP53 survival outcomes.';
    expect(summarizeTaskTitle(prompt)).toBe('TCGA-LUAD TP53 survival outcomes');
  });

  it('handles empty or whitespace prompts with fallback', () => {
    expect(summarizeTaskTitle('')).toBe('未命名分析任务');
    expect(summarizeTaskTitle('   ', 'Custom Fallback')).toBe('Custom Fallback');
  });
});
