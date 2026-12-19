"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PageHeader, Section } from "@/components/common/page-header";
import { useAuth } from "@/lib/auth/auth-provider";
import { P, type Permission } from "@/lib/auth/permissions";
import { fmtDateTime, humanize } from "@/lib/format";
import { ChangePasswordForm } from "@/features/account/change-password";
import { AiEngineSettings } from "@/features/settings/ai-engine";
import { DepartmentsSettings } from "@/features/settings/departments";
import { ThresholdSettings } from "@/features/settings/thresholds";
import { RolesSettings, UsersSettings } from "@/features/settings/users";

function Profile() {
  const { user } = useAuth();
  if (!user) return null;
  const rows: [string, string][] = [
    ["Name", user.full_name],
    ["Email", user.email],
    ["Role", humanize(user.role)],
    ["Linked employee record", user.employee_id ? "Yes" : "No"],
    ["Last sign-in", user.last_login_at ? fmtDateTime(user.last_login_at) : "—"],
  ];
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Section title="Account">
        <dl className="divide-y text-sm">
          {rows.map(([k, v]) => (
            <div key={k} className="grid grid-cols-[180px_1fr] gap-2 px-4 py-2.5">
              <dt className="text-muted-foreground">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      </Section>
      <Section title="Change password">
        <div className="p-4">
          <ChangePasswordForm />
        </div>
      </Section>
    </div>
  );
}

const TABS: { value: string; label: string; perm?: Permission; render: () => React.ReactNode }[] = [
  { value: "profile", label: "Profile", render: () => <Profile /> },
  { value: "thresholds", label: "Thresholds & retention", perm: P.SETTINGS_READ, render: () => <ThresholdSettings /> },
  { value: "users", label: "Users", perm: P.USERS_MANAGE, render: () => <UsersSettings /> },
  { value: "roles", label: "Roles & permissions", perm: P.ROLES_READ, render: () => <RolesSettings /> },
  { value: "departments", label: "Departments", perm: P.DEPARTMENTS_READ, render: () => <DepartmentsSettings /> },
  { value: "ai-engine", label: "AI engine", perm: P.CAMERAS_READ, render: () => <AiEngineSettings /> },
];

export default function SettingsPage() {
  const { can } = useAuth();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tabs = TABS.filter((t) => !t.perm || can(t.perm));
  const tab = tabs.find((t) => t.value === params.get("tab"))?.value ?? tabs[0].value;

  return (
    <>
      <PageHeader title="Settings" description="Account, monitoring thresholds, access control and AI engine credentials." />
      <Tabs value={tab} onValueChange={(v) => router.replace(`${pathname}?tab=${v}`, { scroll: false })}>
        <TabsList className="h-auto flex-wrap">
          {tabs.map((t) => (
            <TabsTrigger key={t.value} value={t.value}>
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>
        {tabs.map((t) => (
          <TabsContent key={t.value} value={t.value} className="mt-4">
            {t.render()}
          </TabsContent>
        ))}
      </Tabs>
    </>
  );
}
