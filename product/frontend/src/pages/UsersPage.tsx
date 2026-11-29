import type { FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type User } from "../api/client";
import { Alert, Field, Panel, useSecured, value } from "../components/common";
import { DataTable, type TableColumn } from "../components/DataTable";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import { useLocale } from "../i18n";

export function UsersPage() {
  const { t } = useLocale();
  const secure = useSecured();
  const notify = useToast();
  const cache = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: api.users });

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = {
      email: value(form, "email"),
      password: value(form, "password"),
      role: value(form, "role"),
    };
    form.reset();
    secure(async () => {
      await api.createUser(body);
      await cache.invalidateQueries({ queryKey: ["users"] });
      notify(t("saved"));
    });
  }

  const columns: TableColumn<User>[] = [
    {
      key: "email",
      header: t("email"),
      render: (user) => user.email,
    },
    {
      key: "role",
      header: t("role"),
      render: (user) => <StatusBadge value={user.role} />,
    },
    {
      key: "status",
      header: t("status"),
      render: (user) => (
        <StatusBadge value={user.enabled ? "enabled" : "disabled"} />
      ),
    },
    {
      key: "confirm",
      header: t("confirm"),
      className: "actions",
      render: (user) => (
        <>
          <button
            type="button"
            onClick={() =>
              secure(async () => {
                await api.accountAction(
                  user.id,
                  user.version,
                  user.enabled ? "disable" : "enable",
                );
                await users.refetch();
                notify(t("saved"));
              })
            }
          >
            {t(user.enabled ? "disable" : "enable")}
          </button>
          <button
            type="button"
            onClick={() =>
              secure(async () => {
                await api.accountAction(
                  user.id,
                  user.version,
                  "revoke-sessions",
                );
                await users.refetch();
                notify(t("saved"));
              })
            }
          >
            {t("revoke")}
          </button>
        </>
      ),
    },
  ];

  return (
    <Panel title="users">
      <form className="filters" onSubmit={create}>
        <Field label="email">
          <input
            name="email"
            type="email"
            autoComplete="off"
            required
            maxLength={254}
          />
        </Field>
        <Field label="password">
          <input
            name="password"
            type="password"
            autoComplete="new-password"
            required
            minLength={12}
            maxLength={128}
          />
        </Field>
        <Field label="role">
          <select name="role">
            <option value="reviewer">{t("reviewer")}</option>
            <option value="admin">{t("admin")}</option>
          </select>
        </Field>
        <button className="primary">{t("create")}</button>
      </form>
      <Alert error={users.error} />
      <DataTable
        columns={columns}
        rows={users.data?.items}
        getKey={(u) => u.id}
        loading={users.isPending}
      />
    </Panel>
  );
}
