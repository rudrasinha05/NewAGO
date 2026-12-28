'use client';

import React from 'react';

export interface DataColumn<T> {
  key: string;
  header: string;
  render: (row: T) => React.ReactNode;
  align?: 'left' | 'right' | 'center';
  mono?: boolean;
}

export interface DataTableProps<T> {
  caption: string;
  columns: DataColumn<T>[];
  rows: T[];
  getRowKey: (row: T) => string;
  onRowSelect?: (row: T) => void;
  selectedRowKey?: string | null;
  emptyMessage?: string;
  id?: string;
}

export function DataTable<T>({
  caption,
  columns,
  rows,
  getRowKey,
  onRowSelect,
  selectedRowKey,
  emptyMessage = 'No recorded entries.',
  id,
}: DataTableProps<T>) {
  return (
    <div className="ago-table-wrapper">
      <table id={id} className="ago-table">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {columns.map((col) => (
              <th
                key={col.key}
                scope="col"
                className={`ago-th ${col.align === 'right' ? 'text-right' : col.align === 'center' ? 'text-center' : 'text-left'}`}
              >
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="ago-td-empty">
                {emptyMessage}
              </td>
            </tr>
          ) : (
            rows.map((row) => {
              const rowKey = getRowKey(row);
              const isSelected = selectedRowKey === rowKey;
              const interactive = Boolean(onRowSelect);

              return (
                <tr
                  key={rowKey}
                  tabIndex={interactive ? 0 : undefined}
                  aria-selected={interactive ? isSelected : undefined}
                  onClick={interactive ? () => onRowSelect?.(row) : undefined}
                  onKeyDown={
                    interactive
                      ? (e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            onRowSelect?.(row);
                          }
                        }
                      : undefined
                  }
                  className={`ago-tr ${interactive ? 'ago-tr-interactive' : ''} ${isSelected ? 'ago-tr-selected' : ''}`.trim()}
                >
                  {columns.map((col) => (
                    <td
                      key={col.key}
                      className={`ago-td ${col.mono ? 'ago-mono' : ''} ${
                        col.align === 'right'
                          ? 'text-right'
                          : col.align === 'center'
                          ? 'text-center'
                          : 'text-left'
                      }`.trim()}
                    >
                      {col.render(row)}
                    </td>
                  ))}
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </div>
  );
}
