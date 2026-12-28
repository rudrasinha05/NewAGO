import React, { useId } from 'react';

export interface SurfacePanelProps {
  title?: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  id?: string;
  /**
   * VIS-002: Only set activePersistedRun=true when a durable running task record exists.
   * Applies the Signal Crimson active-execution border strictly for persisted running work.
   */
  activePersistedRun?: boolean;
  as?: 'section' | 'article' | 'div';
}

export function SurfacePanel({
  title,
  subtitle,
  actions,
  children,
  className = '',
  id,
  activePersistedRun = false,
  as: Tag = 'section',
}: SurfacePanelProps) {
  const autoHeadingId = useId();
  const headingId = title ? `${id ?? autoHeadingId}-heading` : undefined;

  return (
    <Tag
      id={id}
      aria-labelledby={headingId}
      data-persisted-running={activePersistedRun ? 'true' : undefined}
      className={`ago-panel ${activePersistedRun ? 'ago-panel-running' : ''} ${className}`.trim()}
    >
      {(title || actions) && (
        <header className="ago-panel-header">
          <div className="ago-panel-heading-group">
            {title && (
              <h2 id={headingId} className="ago-panel-title">
                {title}
              </h2>
            )}
            {subtitle && <p className="ago-panel-subtitle">{subtitle}</p>}
          </div>
          {actions && <div className="ago-panel-actions">{actions}</div>}
        </header>
      )}
      <div className="ago-panel-body">{children}</div>
    </Tag>
  );
}

export interface MetricItem {
  id: string;
  label: string;
  value: React.ReactNode;
  detail?: React.ReactNode;
}

export interface MetricStripProps {
  items: MetricItem[];
  ariaLabel?: string;
  className?: string;
}

export function MetricStrip({
  items,
  ariaLabel = 'Key operational telemetry',
  className = '',
}: MetricStripProps) {
  return (
    <dl aria-label={ariaLabel} className={`ago-metric-strip ${className}`.trim()}>
      {items.map((item) => (
        <div key={item.id} id={item.id} className="ago-metric-cell">
          <dt className="ago-metric-label">{item.label}</dt>
          <dd className="ago-metric-value">{item.value}</dd>
          {item.detail && <dd className="ago-metric-detail">{item.detail}</dd>}
        </div>
      ))}
    </dl>
  );
}
