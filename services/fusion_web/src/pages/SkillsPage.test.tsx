import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { fusionClient, type ApiSkillItem } from '../api/fusionClient';
import { PromptComposer } from '../components/composer/PromptComposer';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { SkillsPage } from './SkillsPage';

const analysis: ApiSkillItem = {
  id: 'survival',
  slug: 'survival',
  name: 'Survival summary',
  description: '核对随访表',
  category: 'Statistics',
  aliases: ['生存曲线'],
  scope: 'analysis',
  requirements: '需要时间与事件列',
  version: '1.2',
  provenance_status: 'recorded',
  provenance: 'original',
  test_status: 'offline-catalog-tested',
  enabled: true,
  source: 'builtin',
};
const review = {
  ...analysis,
  id: 'review',
  slug: 'review',
  name: '结果复核',
  description: 'Review',
  aliases: [],
  scope: 'review',
  category: 'Evidence',
  requirements: '',
  enabled: false,
};
const custom: ApiSkillItem = {
  id: 'row-1',
  name: '我的表格',
  description: '自定义核对',
  category: 'Custom',
  slug: 'table',
  source: 'custom',
  enabled: true,
};

function openPicker() {
  fireEvent.click(screen.getByLabelText('添加到消息'));
  fireEvent.click(screen.getByText('附加技能'));
}

describe('Skills Hub and chat skill selection', () => {
  beforeEach(() => {
    useOmicsStore.setState({
      locale: 'zh',
      activeProjectId: 'project',
      templates: [],
      loadTemplates: vi.fn(),
      composerPrefill: null,
      composerDraft: '',
      isStreaming: false,
    });
    useUiStore.setState({ composerPrefill: '', toasts: [] });
    useUiStore.getState().clearSelectedSkills();
    vi.spyOn(fusionClient, 'listSkills').mockResolvedValue({
      builtin_skills: [analysis, review],
      user_skills: [custom],
    });
  });

  afterEach(() => vi.restoreAllMocks());

  it.each([
    ['zh', '查看历史能力对账表', /组学助手团队.*仅提供结果核验指南/],
    ['en', 'Compare coverage with legacy skills', /Omics Assistant team.*only verification steps/],
  ] as const)('explains built-in guide scope and links to historical coverage in %s', async (locale, name, scope) => {
    useOmicsStore.setState({ locale });
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    await screen.findByText(analysis.name);
    expect(screen.getByText(scope)).toBeTruthy();
    expect(screen.getByRole('link', { name }).getAttribute('href')).toBe(
      'https://github.com/zhyzhaogit/omics-assistant/blob/main/docs/skill-coverage.tsv',
    );
  });

  it('renders a built-in guide once with attribution, conditions and only relative file labels', async () => {
    vi.spyOn(fusionClient, 'getBuiltinSkill').mockResolvedValue({
      ...analysis,
      skill_dir: '/opt/omics-assistant/library/private',
      references: ['references/risk-table.md', '/opt/private.md', 'references/../private.md'],
      license: { declaration: 'Apache-2.0', status: 'declared' },
      author: 'Omics Assistant',
      provenance: 'original',
      content: [
        '---',
        'name: survival',
        'license: Apache-2.0',
        'version: 1.2',
        'provenance: Omics Assistant original',
        'aliases: keyword',
        '---',
        '# Survival summary',
        '',
        '## 核验说明',
        '',
        '- **附表** [风险表](references/risk-table.md)',
        '- `summary.csv`',
        '',
        '[原始论文](https://doi.org/10.1234/test)',
      ].join('\r\n'),
    });
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText(analysis.name));
    const modal = screen.getByRole('dialog');
    const detail = within(modal);
    await detail.findByRole('heading', { name: '核验说明' });
    expect(detail.getAllByText(analysis.name)).toHaveLength(1);
    expect(modal.textContent).not.toMatch(/aliases:|name: survival|---|private|##/);
    expect(detail.getByText('作者 · Omics Assistant')).toBeTruthy();
    expect(detail.getByText('来源 · 项目原创')).toBeTruthy();
    expect(detail.getByText('许可证 · Apache-2.0')).toBeTruthy();
    expect(detail.getByText(/版本 1.2/)).toBeTruthy();
    expect(detail.getByText('使用条件：需要时间与事件列')).toBeTruthy();
    expect(detail.getByText('附表').tagName).toBe('STRONG');
    expect(detail.getByText('summary.csv').tagName).toBe('CODE');
    expect(detail.getByText('references/risk-table.md').tagName).toBe('CODE');
    expect(detail.getByRole('link').textContent).toBe('原始论文');
    expect(detail.getByRole('button', { name: '停用技能' })).toBeTruthy();
  });

  it.each([
    ['content_changed', '内容已改'],
    ['unrecorded', '来源未登记'],
    [undefined, '来源未登记'],
    ['recorded', '未注明原始来源'],
  ] as const)('drops catalog attribution when the detail has %s and no origin', async (status, label) => {
    vi.mocked(fusionClient.listSkills).mockResolvedValue({
      builtin_skills: [
        {
          ...analysis,
          provenance_status: 'recorded',
          provenance: 'original',
          author: 'Catalog team',
          license: { declaration: 'Apache-2.0' },
        },
      ],
      user_skills: [],
    });
    vi.spyOn(fusionClient, 'getBuiltinSkill').mockResolvedValue({
      ...analysis,
      provenance_status: status,
      provenance: null,
      license: { declaration: 'MIT', status: 'declared' },
      version: null,
      test_status: 'unknown',
      content: [
        '---',
        'author: Omics Assistant',
        'provenance: Omics Assistant original',
        'version: 1.2',
        'license: MIT',
        '---',
        '更换后的正文',
      ].join('\n'),
    });
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText(analysis.name));
    const modal = screen.getByRole('dialog');
    await within(modal).findByText('更换后的正文');
    expect(modal.textContent).toContain(label);
    expect(modal.textContent).toContain('声明许可 · MIT');
    expect(modal.textContent).not.toMatch(/Catalog team|Omics Assistant|项目原创|版本 1\.2|校验通过|Apache/);
  });

  it('uses the recorded attribution even when the document claims a different origin', async () => {
    useOmicsStore.setState({ locale: 'en' });
    vi.spyOn(fusionClient, 'getBuiltinSkill').mockResolvedValue({
      ...analysis,
      provenance_status: 'recorded',
      provenance: 'original',
      author: 'Catalog team',
      content: '---\nauthor: Other\nprovenance: Other\nversion: 9.9\n---\nGuide text',
    });
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText(analysis.name));
    const modal = screen.getByRole('dialog');
    await within(modal).findByText('Guide text');
    expect(modal.textContent).toContain('Author · Catalog team');
    expect(modal.textContent).toContain('Original project guide');
    expect(modal.textContent).toContain('Version 1.2');
    expect(modal.textContent).not.toMatch(/Other|9\.9/);
  });

  it('keeps an explicit contributor and a different body heading in a built-in guide', async () => {
    vi.mocked(fusionClient.listSkills).mockResolvedValue({
      builtin_skills: [
        {
          ...analysis,
          author: 'Guide team',
          license: { declaration: 'MIT', status: 'declared' },
          provenance: 'Lab archive',
          content: '---\nauthor: "Guide team"\nlicense: MIT\nprovenance: Lab archive\n---\n# 附加说明\n\n正文',
        },
      ],
      user_skills: [],
    });
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText(analysis.name));
    const detail = within(screen.getByRole('dialog'));
    expect(detail.getByText('作者 · Guide team')).toBeTruthy();
    expect(detail.getByText('来源 · Lab archive')).toBeTruthy();
    expect(detail.getByText('许可证 · MIT')).toBeTruthy();
    expect(detail.getByRole('heading', { name: '附加说明' })).toBeTruthy();
  });

  it('preserves the complete custom skill input as literal text', async () => {
    const content = '---\nname: mine\n---\n# 我的表格\n\n**正文** [说明](notes.md)\n';
    vi.mocked(fusionClient.listSkills).mockResolvedValue({
      builtin_skills: [],
      user_skills: [{ ...custom, content }],
    });
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText(custom.name));
    const modal = screen.getByRole('dialog');
    expect(modal.querySelector('pre')?.textContent).toBe(content);
    expect(modal.querySelector('strong, a')).toBeNull();
  });

  it('filters categories and Chinese names, descriptions and aliases, and shows validation scope', async () => {
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    await screen.findByText(analysis.name);
    expect(screen.getByText(/分析已上传的数据/).textContent).toContain('版本 1.2 · 离线目录校验通过');
    expect(screen.getByText('使用条件：需要时间与事件列')).toBeTruthy();
    expect(screen.getByText(/结果与证据复核/)).toBeTruthy();
    const category = screen.getByRole('combobox');
    fireEvent.change(category, { target: { value: 'Evidence' } });
    expect(screen.queryByText(analysis.name)).toBeNull();
    expect((screen.getByText('请先启用此技能').closest('button') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(category, { target: { value: '__all__' } });
    const search = screen.getByRole('textbox');
    for (const term of ['结果复核', '随访表', '生存曲线']) {
      fireEvent.change(search, { target: { value: term } });
      expect(screen.getByText(term === '结果复核' ? review.name : analysis.name)).toBeTruthy();
      expect(screen.getAllByRole('heading', { level: 3 })).toHaveLength(1);
    }
    fireEvent.click(screen.getByText('立即使用'));
    expect(useUiStore.getState().selectedSkills).toEqual(['survival']);
  });

  it('warns on disabling a pending skill and preserves its selection when it returns', async () => {
    useUiStore.getState().addSelectedSkill(analysis.id);
    vi.mocked(fusionClient.listSkills).mockResolvedValue({ builtin_skills: [analysis], user_skills: [] });
    vi.spyOn(fusionClient, 'toggleBuiltinSkill').mockImplementation(async (id, enabled) => ({ id, enabled }));
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText('已启用'));
    await screen.findByText('请先启用此技能');
    expect(useUiStore.getState().toasts.some((toast) => toast.message.includes('survival 已失效'))).toBe(true);
    fireEvent.click(screen.getByText('已停用'));
    fireEvent.click(await screen.findByText('立即使用'));
    expect(useUiStore.getState().selectedSkills).toEqual(['survival']);
  });

  it('renders reference and platform scopes in English and omits empty requirements', async () => {
    useOmicsStore.setState({ locale: 'en' });
    vi.mocked(fusionClient.listSkills).mockResolvedValue({
      builtin_skills: [
        { ...analysis, scope: 'reference', requirements: '' },
        { ...review, scope: 'platform', test_status: 'unknown' },
      ],
      user_skills: [],
    });
    render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    await screen.findByText(/References and external sources/);
    expect(screen.getByText(/Workbench use/).textContent).toContain('Validation scope unspecified');
    expect(screen.queryByText(/Requirements:/)).toBeNull();
  });

  it('keeps custom skills usable on catalog errors in both entry points', async () => {
    vi.mocked(fusionClient.listSkills).mockResolvedValue({
      catalog_error: 'duplicate id',
      builtin_skills: [],
      user_skills: [custom],
    });
    const hub = render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    await screen.findByText(/内置技能目录异常：duplicate id/);
    fireEvent.click(screen.getByText('立即使用'));
    expect(useUiStore.getState().selectedSkills).toEqual(['custom:table']);
    expect(useUiStore.getState().selectedCustomIds).toEqual({ 'custom:table': 'row-1' });
    hub.unmount();
    render(
      <MemoryRouter>
        <PromptComposer />
      </MemoryRouter>,
    );
    openPicker();
    await screen.findByText(/内置技能目录异常：duplicate id/);
    const choice = within(screen.getByRole('menu')).getByRole('button', { name: /我的表格/ });
    expect(choice.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(choice);
    expect(useUiStore.getState().selectedSkills).toEqual([]);
    fireEvent.click(choice);
    expect(useUiStore.getState().selectedSkills).toEqual(['custom:table']);
  });

  it('searches enabled skills in chat and marks stale chips without discarding IDs', async () => {
    useUiStore.setState({ selectedSkills: ['review', 'custom:old'] });
    render(
      <MemoryRouter>
        <PromptComposer />
      </MemoryRouter>,
    );
    openPicker();
    const bar = within(screen.getByTestId('selected-skills-bar'));
    await bar.findByText(/结果复核 · 已停用/);
    expect(bar.getByText(/custom:old · 可能已删除、改名/)).toBeTruthy();
    expect(within(screen.getByRole('menu')).queryByRole('button', { name: /结果复核/ })).toBeNull();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: '生存曲线' } });
    expect(screen.queryByText(custom.name)).toBeNull();
    fireEvent.click(screen.getByText(analysis.name));
    expect(useUiStore.getState().selectedSkills).toEqual(['review', 'custom:old', 'survival']);
  });

  it('warns about a reused slug and keeps the original binding until explicitly reselected', async () => {
    useUiStore.getState().addSelectedSkill('custom:table', 'old-row');
    render(
      <MemoryRouter>
        <PromptComposer />
      </MemoryRouter>,
    );
    await screen.findByText(/该标识已由其他技能使用/);
    expect(useUiStore.getState().selectedCustomIds).toEqual({ 'custom:table': 'old-row' });
    fireEvent.click(screen.getByRole('button', { name: '移除技能「custom:table」' }));
    openPicker();
    fireEvent.click(await screen.findByText(custom.name));
    expect(useUiStore.getState().selectedCustomIds).toEqual({ 'custom:table': 'row-1' });
  });

  it('resets the list position on search and reuses the picker response for selected chips', async () => {
    const items = Array.from({ length: 60 }, (_, i) => ({
      ...analysis,
      id: 'skill-' + i,
      slug: 'skill-' + i,
      name: 'Report ' + i,
    }));
    vi.mocked(fusionClient.listSkills).mockResolvedValue({ builtin_skills: items, user_skills: [] });
    render(
      <MemoryRouter>
        <PromptComposer />
      </MemoryRouter>,
    );
    openPicker();
    await screen.findByText('Report 59');
    const search = screen.getByRole('searchbox');
    const list = search.parentElement!.parentElement!;
    list.scrollTop = 600;
    fireEvent.change(search, { target: { value: 'Report 59' } });
    expect(list.scrollTop).toBe(0);
    fireEvent.click(screen.getByText('Report 59'));
    fireEvent.click(screen.getByText('附加技能'));
    expect(screen.getByText('Report 59')).toBeTruthy();
    expect(fusionClient.listSkills).toHaveBeenCalledTimes(1);
  });

  it('deduplicates choices and reports the 20-item limit before prefilling or navigating', async () => {
    const ui = useUiStore.getState();
    for (let i = 0; i < 20; i++) ui.addSelectedSkill('s' + i);
    expect(ui.addSelectedSkill('s1')).toBe(true);
    const hub = render(
      <MemoryRouter>
        <SkillsPage />
      </MemoryRouter>,
    );
    await screen.findByText(analysis.name);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '生存曲线' } });
    fireEvent.click(screen.getByText('立即使用'));
    expect(useUiStore.getState().toasts[0].message).toContain('最多可选 20');
    expect(useUiStore.getState().composerPrefill).toBe('');
    expect(useUiStore.getState().selectedSkills).toHaveLength(20);
    hub.unmount();
    render(
      <MemoryRouter>
        <PromptComposer />
      </MemoryRouter>,
    );
    openPicker();
    await screen.findByText(/最多可选 20/);
    const choice = await screen.findByRole('button', { name: /Survival summary/ });
    expect((choice as HTMLButtonElement).disabled).toBe(true);
  });
});
