import { notFound } from "next/navigation";

import { HabitLabWireframe } from "../../components/HabitLabWireframe";
import { ANALYSIS_SCREENS, screenFromPath } from "../../lib/uiConstants";
import { SEASON_RECAP_ENABLED } from "../../lib/seasonRecapConfig";

type ScreenPageProps = {
  params: Promise<{ screen: string }>;
  searchParams: Promise<{ club?: string; recap?: string }>;
};

export default async function ScreenPage({ params, searchParams }: ScreenPageProps) {
  const { screen } = await params;
  const initialScreen = screenFromPath(`/${screen}`);

  if (!initialScreen || (initialScreen === "coach" && process.env.NEXT_PUBLIC_ENABLE_SQUAD_SCOUT !== "1")) {
    notFound();
  }

  const query = SEASON_RECAP_ENABLED && ANALYSIS_SCREENS.some(screen => screen === initialScreen) ? await searchParams : {};
  const club = typeof query.club === "string" ? query.club.trim().slice(0, 32) : "";
  const focus = query.recap === "goals" && initialScreen === "diagnosis" ? query.recap
    : (query.recap === "players" || query.recap === "combo") && initialScreen === "players" ? query.recap
    : query.recap === "analysis" ? "analysis" : undefined;
  return <HabitLabWireframe initialScreen={initialScreen} recapEnabled={SEASON_RECAP_ENABLED}
    recapLanding={club.length >= 2 && focus ? { club, focus } : undefined} />;
}
