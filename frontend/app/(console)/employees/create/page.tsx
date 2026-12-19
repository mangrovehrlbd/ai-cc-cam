"use client";

import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { PageHeader, Section } from "@/components/common/page-header";
import { EmployeeForm } from "@/features/employees/employee-form";
import { api, errorMessage } from "@/lib/api/client";
import type { Employee, EmployeeCreate } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { P } from "@/lib/auth/permissions";
import { nullifyEmpty } from "@/lib/hooks";
import { useQueryClient } from "@tanstack/react-query";

export default function CreateEmployeePage() {
  const router = useRouter();
  const qc = useQueryClient();
  return (
    <RequirePermission perms={[P.EMPLOYEES_WRITE]}>
      <PageHeader title="Add employee" description="Create the record first; photo and face enrolment are on the profile." />
      <Section title="Employee details">
        <div className="p-4">
          <EmployeeForm
            submitLabel="Create employee"
            onCancel={() => router.back()}
            onSubmit={async (values) => {
              try {
                const created = await api<Employee>("/employees", {
                  method: "POST",
                  body: nullifyEmpty(values) as EmployeeCreate,
                });
                qc.invalidateQueries({ queryKey: ["employees"] });
                toast.success(`${created.full_name} added`);
                router.replace(`/employees/${created.id}`);
              } catch (e) {
                toast.error(errorMessage(e));
                throw e;
              }
            }}
          />
        </div>
      </Section>
    </RequirePermission>
  );
}
