import { useLocale } from "../i18n";

export function PaginationBar({
  hasPrevious,
  hasNext,
  onPrevious,
  onNext,
}: {
  hasPrevious: boolean;
  hasNext: boolean;
  onPrevious: () => void;
  onNext: () => void;
}) {
  const { t } = useLocale();
  return (
    <div className="actions pagination-bar">
      <button type="button" disabled={!hasPrevious} onClick={onPrevious}>
        {t("previous")}
      </button>
      <button type="button" disabled={!hasNext} onClick={onNext}>
        {t("next")}
      </button>
    </div>
  );
}
