'use client';

import React, { forwardRef } from 'react';

export type AgoButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type AgoButtonSize = 'sm' | 'md' | 'lg';

export interface AgoButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: AgoButtonVariant;
  size?: AgoButtonSize;
  loading?: boolean;
  leftIcon?: React.ReactNode;
  rightIcon?: React.ReactNode;
}

export const Button = forwardRef<HTMLButtonElement, AgoButtonProps>(function Button(
  {
    variant = 'secondary',
    size = 'md',
    loading = false,
    leftIcon,
    rightIcon,
    disabled,
    className = '',
    children,
    type = 'button',
    ...rest
  },
  ref
) {
  const isDisabled = disabled || loading;

  return (
    <button
      ref={ref}
      type={type}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      className={`ago-btn ago-btn-${variant} ago-btn-${size} ${className}`.trim()}
      {...rest}
    >
      {loading ? (
        <span className="ago-spinner" aria-hidden="true" />
      ) : (
        leftIcon && (
          <span className="ago-btn-icon" aria-hidden="true">
            {leftIcon}
          </span>
        )
      )}
      <span>{children}</span>
      {!loading && rightIcon && (
        <span className="ago-btn-icon" aria-hidden="true">
          {rightIcon}
        </span>
      )}
    </button>
  );
});
