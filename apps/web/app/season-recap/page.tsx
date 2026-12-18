import { notFound } from "next/navigation";
import { SeasonRecapView } from "./SeasonRecapView";
import { SEASON_RECAP_ENABLED } from "../../lib/seasonRecapConfig";
import { ANALYSIS_SCREENS } from "../../lib/uiConstants";

export const metadata = {title:"월말 결산", robots:{index:false, follow:false}};

export default async function SeasonRecapPage({ searchParams }: { searchParams: Promise<{ club?: string | string[]; from?: string | string[] }> }) {
  if (!SEASON_RECAP_ENABLED) notFound();
  const { club, from } = await searchParams;
  const name = typeof club === "string" ? club.trim().slice(0, 32) : "";
  const returnScreen = ANALYSIS_SCREENS.find(screen => screen === from) ?? "diagnosis";
  return <SeasonRecapView club={name.length >= 2 ? name : ""} returnScreen={returnScreen} />;
}
