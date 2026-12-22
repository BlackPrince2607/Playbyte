import { redirect } from "next/navigation";

export default function AuditsRedirect() {
  redirect("/insights?tab=audits");
}
