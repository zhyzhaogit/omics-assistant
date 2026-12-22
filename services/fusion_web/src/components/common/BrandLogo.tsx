import { cn } from '../../lib/utils';
import { useI18n } from '../../i18n';

export interface BrandLogoProps {
  size?: number;
  className?: string;
}

/**
 * Original Omics Assistant (组学助手) emblem:
 * Clinical Botanical Teal crest, dual multi-omics trajectory strands in warm mineral paper,
 * and an Amber Seal provenance node at the central nexus.
 */
export function BrandLogo({ size = 28, className }: BrandLogoProps) {
  const { t } = useI18n();
  return (
    <svg
      viewBox="0 0 64 64"
      width={size}
      height={size}
      role="img"
      aria-label={t('brandName')}
      className={cn('shrink-0', className)}
    >
      <rect
        x="3"
        y="3"
        width="58"
        height="58"
        rx="15"
        fill="hsl(var(--primary))"
        stroke="hsl(var(--hairline))"
        strokeWidth="1.5"
      />
      <rect
        x="8.5"
        y="8.5"
        width="47"
        height="47"
        rx="11"
        fill="none"
        stroke="hsl(var(--primary-foreground))"
        strokeOpacity="0.22"
        strokeWidth="1.2"
      />
      <path
        d="M19 18C29 18 37 24.5 37 32C37 39.5 29 46 19 46"
        fill="none"
        stroke="hsl(var(--primary-foreground))"
        strokeWidth="3.8"
        strokeLinecap="round"
      />
      <path
        d="M45 18C35 18 27 24.5 27 32C27 39.5 35 46 45 46"
        fill="none"
        stroke="hsl(var(--primary-foreground))"
        strokeOpacity="0.78"
        strokeWidth="3.3"
        strokeLinecap="round"
      />
      <line
        x1="22.5"
        y1="24.5"
        x2="41.5"
        y2="24.5"
        stroke="hsl(var(--primary-foreground))"
        strokeOpacity="0.7"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <line
        x1="22.5"
        y1="39.5"
        x2="41.5"
        y2="39.5"
        stroke="hsl(var(--primary-foreground))"
        strokeOpacity="0.7"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <circle
        cx="32"
        cy="32"
        r="5.2"
        fill="hsl(var(--seal))"
        stroke="hsl(var(--primary-foreground))"
        strokeWidth="2"
      />
    </svg>
  );
}
