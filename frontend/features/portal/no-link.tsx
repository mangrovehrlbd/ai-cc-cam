import { UserX } from "lucide-react";
import { EmptyState } from "@/components/common/states";

export function NoEmployeeLink() {
  return (
    <div className="rounded-md border bg-card">
      <EmptyState
        icon={UserX}
        title="Your account is not linked to an employee record"
        description="Ask an administrator to link your user account to your employee profile to see your movements and submit requests."
      />
    </div>
  );
}
