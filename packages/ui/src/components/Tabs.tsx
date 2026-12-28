'use client';

import React, { useId, useRef } from 'react';

export interface TabDefinition {
  id: string;
  label: string;
  count?: number | string;
}

export interface TabsProps {
  tabs: TabDefinition[];
  activeTab: string;
  onTabChange: (tabId: string) => void;
  ariaLabel: string;
  children: React.ReactNode;
  className?: string;
  idPrefix?: string;
}

/**
 * WAI-ARIA Authoring Practices compliant Tablist with ArrowLeft, ArrowRight,
 * Home, and End keyboard navigation (WCAG 2.1 AA / VIS-016).
 */
export function Tabs({
  tabs,
  activeTab,
  onTabChange,
  ariaLabel,
  children,
  className = '',
  idPrefix,
}: TabsProps) {
  const autoPrefix = useId();
  const prefix = idPrefix ?? autoPrefix;
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const handleKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (tabs.length === 0) return;
    let nextIndex: number | null = null;

    if (event.key === 'ArrowRight') {
      nextIndex = (index + 1) % tabs.length;
    } else if (event.key === 'ArrowLeft') {
      nextIndex = (index - 1 + tabs.length) % tabs.length;
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = tabs.length - 1;
    }

    if (nextIndex !== null) {
      event.preventDefault();
      const targetTab = tabs[nextIndex];
      if (targetTab) {
        onTabChange(targetTab.id);
        tabRefs.current[nextIndex]?.focus();
      }
    }
  };

  const activeIndex = Math.max(
    0,
    tabs.findIndex((t) => t.id === activeTab)
  );
  const currentTabId = tabs[activeIndex]?.id ?? activeTab;

  return (
    <div className={`ago-tabs-root ${className}`.trim()}>
      <div role="tablist" aria-label={ariaLabel} className="ago-tablist">
        {tabs.map((tab, idx) => {
          const isSelected = tab.id === currentTabId;
          return (
            <button
              key={tab.id}
              ref={(el) => {
                tabRefs.current[idx] = el;
              }}
              id={`${prefix}-tab-${tab.id}`}
              role="tab"
              type="button"
              aria-selected={isSelected}
              aria-controls={`${prefix}-panel-${tab.id}`}
              tabIndex={isSelected ? 0 : -1}
              onClick={() => onTabChange(tab.id)}
              onKeyDown={(e) => handleKeyDown(e, idx)}
              className={`ago-tab ${isSelected ? 'ago-tab-active' : ''}`.trim()}
            >
              <span>{tab.label}</span>
              {tab.count !== undefined && (
                <span className="ago-tab-count" aria-label={`${tab.count} items`}>
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>
      <div
        id={`${prefix}-panel-${currentTabId}`}
        role="tabpanel"
        aria-labelledby={`${prefix}-tab-${currentTabId}`}
        tabIndex={0}
        className="ago-tabpanel"
      >
        {children}
      </div>
    </div>
  );
}
