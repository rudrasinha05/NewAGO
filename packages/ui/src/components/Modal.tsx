'use client';

import React, { useEffect, useId, useRef } from 'react';

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  id?: string;
}

/**
 * Accessible Dialog Modal (WCAG 2.1 AA / ACC-138 / VIS-009):
 * - Traps Tab / Shift+Tab focus within the dialog
 * - Closes on Escape
 * - Restores focus to the trigger element on close
 */
export function Modal({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  id,
}: ModalProps) {
  const autoId = useId();
  const dialogId = id ?? autoId;
  const titleId = `${dialogId}-title`;
  const descId = subtitle ? `${dialogId}-desc` : undefined;
  const containerRef = useRef<HTMLDivElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;

    previousFocusRef.current = document.activeElement as HTMLElement | null;

    const focusTimer = window.setTimeout(() => {
      const firstFocusable = containerRef.current?.querySelector<HTMLElement>(
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      if (firstFocusable) {
        firstFocusable.focus();
      } else {
        containerRef.current?.focus();
      }
    }, 10);

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
        return;
      }

      if (event.key === 'Tab' && containerRef.current) {
        const focusables = Array.from(
          containerRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
          )
        );
        if (focusables.length === 0) return;

        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener('keydown', handleKeyDown);
      previousFocusRef.current?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="ago-modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={containerRef}
        id={dialogId}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        tabIndex={-1}
        className="ago-modal-dialog"
      >
        <header className="ago-modal-header">
          <div>
            <h2 id={titleId} className="ago-modal-title">
              {title}
            </h2>
            {subtitle && (
              <p id={descId} className="ago-modal-subtitle">
                {subtitle}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="ago-btn ago-btn-ghost ago-btn-sm"
          >
            Close (Esc)
          </button>
        </header>
        <div className="ago-modal-body">{children}</div>
        {footer && <footer className="ago-modal-footer">{footer}</footer>}
      </div>
    </div>
  );
}
