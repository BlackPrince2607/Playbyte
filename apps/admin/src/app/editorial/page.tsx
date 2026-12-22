import { redirect } from "next/navigation";

export default async function EditorialRedirect({
  searchParams,
}: {
  searchParams: Promise<{ tab?: string }>;
}) {
  const { tab } = await searchParams;
  if (tab === "reports") redirect("/review?tab=moderation");
  if (tab === "windows") redirect("/library?tab=windows");
  redirect("/library?tab=moments");
}
