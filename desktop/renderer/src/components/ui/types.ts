export interface SegmentOption {
  value: string;
  label: string;
  id?: string;
  ariaControls?: string;
  icon?: string;
  badge?: string | number;
  badgeTone?: 'muted' | 'danger' | 'warn' | 'accent';
  badgeClass?: string;
  disabled?: boolean;
  title?: string;
}
