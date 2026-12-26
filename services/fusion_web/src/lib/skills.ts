import type { ApiSkillCatalog, ApiSkillItem } from '../api/fusionClient';

export const MAX_SELECTED_SKILLS = 20;

export function customSkillId(slug: string) {
  return `custom:${slug}`;
}

export function skillChoices(catalog: ApiSkillCatalog) {
  return [
    ...catalog.user_skills.map((skill) => ({ ...skill, id: customSkillId(skill.slug), customId: skill.id })),
    ...catalog.builtin_skills.map((skill) => ({ ...skill, customId: undefined })),
  ];
}

type SearchItem = Pick<ApiSkillItem, 'id' | 'name' | 'description' | 'category' | 'aliases'> & {
  rawId?: string;
  slug?: string;
  content?: string;
  prompt?: string;
};

export function searchSkills<T extends SearchItem>(items: T[], query: string) {
  const q = query.trim().toLowerCase();
  if (!q) return items;
  const exact: T[] = [];
  const matches: T[] = [];
  for (const item of items) {
    const ids = [item.id, item.rawId, item.slug];
    if (ids.some((id) => id?.toLowerCase() === q)) {
      exact.push(item);
      continue;
    }
    const fields = [
      ...ids,
      item.name,
      item.description,
      item.category,
      ...(item.aliases ?? []),
      item.content,
      item.prompt,
    ];
    if (fields.some((field) => field?.toLowerCase().includes(q))) matches.push(item);
  }
  return [...exact, ...matches];
}

export function selectionIssue(
  id: string,
  choice: ReturnType<typeof skillChoices>[number] | undefined,
  customIds: Record<string, string>,
  catalogError?: string,
) {
  if (!choice) {
    if (catalogError && !id.startsWith('custom:')) return 'skillsCatalogError';
    return 'skillsUnavailable';
  }
  if (customIds[id] && customIds[id] !== choice.customId) return 'skillsReplaced';
  if (!choice.enabled) return 'skillsDisabledLabel';
}

export function provenanceIssue(skill: Pick<ApiSkillItem, 'provenance_status' | 'provenance'>) {
  if (skill.provenance_status === 'content_changed') return 'skillsContentChanged';
  if (skill.provenance_status !== 'recorded') return 'skillsUnrecorded';
  if (!skill.provenance?.trim()) return 'skillsOriginMissing';
}

export function parseBuiltinGuide(content: string, title: string) {
  const text = content.replace(/\r\n/g, '\n');
  const body = text.replace(/^---\n[\s\S]*?\n---(?:\n|$)/, '').trim();
  const heading = /^#\s+([^\n]+)(?:\n|$)/.exec(body);
  return heading && heading[1].trim() === title ? body.slice(heading[0].length).trimStart() : body;
}
