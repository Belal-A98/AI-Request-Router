import type { ReactNode } from "react";
import { useLocale } from "../i18n";
import { Loading } from "./common";

export interface TableColumn<T> {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  className?: string;
}

export function DataTable<T>({
  columns,
  rows,
  getKey,
  loading = false,
  emptyKey = "empty",
  rowClassName,
  onRowClick,
}: {
  columns: TableColumn<T>[];
  rows: T[] | undefined;
  getKey: (row: T, index: number) => string;
  loading?: boolean;
  emptyKey?: string;
  rowClassName?: (row: T) => string;
  onRowClick?: (row: T) => void;
}) {
  const { t } = useLocale();
  if (loading) return <Loading />;
  const items = rows ?? [];
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col.key} className={col.className}>
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((row, idx) => (
            <tr
              key={getKey(row, idx)}
              className={rowClassName?.(row)}
              tabIndex={onRowClick ? 0 : undefined}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              onKeyDown={
                onRowClick
                  ? (event) => {
                      if (
                        event.target !== event.currentTarget ||
                        (event.key !== "Enter" && event.key !== " ")
                      )
                        return;
                      event.preventDefault();
                      onRowClick(row);
                    }
                  : undefined
              }
            >
              {columns.map((col) => (
                <td key={col.key} className={col.className}>
                  {col.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {items.length === 0 && <p className="empty-state">{t(emptyKey)}</p>}
    </div>
  );
}
