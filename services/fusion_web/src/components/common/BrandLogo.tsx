import { cn } from '../../lib/utils';
import { useI18n } from '../../i18n';

export interface BrandLogoProps {
  size?: number;
  className?: string;
}

/**
 * Crisp geometric Omics Assistant mark using the semantic lime accent & crisp border aesthetic.
 */
export function BrandLogo({ size = 28, className }: BrandLogoProps) {
  const { t } = useI18n();
  return (
    <svg
      viewBox="0 0 36 36"
      width={size}
      height={size}
      role="img"
      aria-label={t('brandName')}
      className={cn('shrink-0', className)}
    >
      <rect
        x="1.5"
        y="1.5"
        width="33"
        height="33"
        rx="8"
        fill="hsl(var(--primary))"
        stroke="hsl(var(--border))"
        strokeWidth="1.5"
      />
      <path
        d="M10.5 9.5C15.8 9.5 21 13.5 21 18C21 22.5 15.8 26.5 10.5 26.5"
        fill="none"
        stroke="hsl(var(--primary-foreground))"
        strokeWidth="2.1"
        strokeLinecap="round"
      />
      <path
        d="M25.5 9.5C20.2 9.5 15 13.5 15 18C15 22.5 20.2 26.5 25.5 26.5"
        fill="none"
        stroke="hsl(var(--primary-foreground))"
        strokeWidth="2.1"
        strokeLinecap="round"
      />
      <line
        x1="12.5"
        y1="13.5"
        x2="23.5"
        y2="13.5"
        stroke="hsl(var(--primary-foreground))"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <line
        x1="12.5"
        y1="22.5"
        x2="23.5"
        y2="22.5"
        stroke="hsl(var(--primary-foreground))"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="18" cy="18" r="2.2" fill="hsl(var(--primary-foreground))" />
    </svg>
  );
}
