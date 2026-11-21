import type { Role } from "@/lib/api/types";

/** Display names for the company-wide roles (AUTH-4). */
export const ROLE_LABELS: Record<Role, string> = {
  admin: "Admin",
  team_member: "Team Member",
  observer: "Observer",
};
