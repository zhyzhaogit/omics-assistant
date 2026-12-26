import type { ApiSkillItem } from '../../api/fusionClient';
import { type I18nKey, useI18n } from '../../i18n';
import { provenanceIssue } from '../../lib/skills';

const scopeLabels = new Map<string, I18nKey>([
  ['analysis', 'skillsScopeAnalysis'],
  ['review', 'skillsScopeReview'],
  ['reference', 'skillsScopeReference'],
  ['platform', 'skillsScopePlatform'],
]);

type Metadata = Pick<
  ApiSkillItem,
  'scope' | 'requirements' | 'version' | 'test_status' | 'provenance_status' | 'provenance'
>;

export function SkillMetadata({ skill }: { skill: Metadata }) {
  const { t } = useI18n();
  const scope = scopeLabels.get(skill.scope ?? '');
  const issue = provenanceIssue(skill);
  const status = issue ? undefined : skill.test_status;
  const summary = [
    scope ? t(scope) : skill.scope,
    issue && t(issue),
    !issue && skill.version && t('skillsVersion', { version: skill.version }),
    status === 'offline-catalog-tested'
      ? t('skillsCatalogOnly')
      : status && status !== 'unknown'
        ? t('skillsTestStatus', { status })
        : t('skillsStatusUnknown'),
  ];
  return (
    <span className="mt-1 block break-words text-[11.5px] leading-relaxed text-muted-foreground">
      {summary.filter(Boolean).join(' · ')}
      {skill.requirements?.trim() && (
        <span className="block">{t('skillsRequirements', { text: skill.requirements })}</span>
      )}
    </span>
  );
}
