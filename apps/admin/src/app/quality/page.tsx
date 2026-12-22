import { redirect } from "next/navigation";

export default function QualityRedirect() {
  redirect("/insights?tab=quality");
}
