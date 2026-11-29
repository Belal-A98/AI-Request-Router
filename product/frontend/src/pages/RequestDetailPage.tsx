import { Panel } from "../components/common";
import { RequestInspection } from "../components/RequestInspection";
import { useLocale } from "../i18n";

export function RequestDetailPage({
  id,
  navigate,
}: {
  id: string;
  navigate: (path: string) => void;
}) {
  const { t } = useLocale();
  return (
    <>
      <div className="actions">
        <button type="button" onClick={() => navigate("/requests")}>
          {t("back")}
        </button>
      </div>
      <Panel title="requests">
        <RequestInspection id={id} onCompleted={() => navigate("/requests")} />
      </Panel>
    </>
  );
}
