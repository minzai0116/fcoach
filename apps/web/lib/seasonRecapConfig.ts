export const SEASON_RECAP_ENABLED = (process.env.NEXT_PUBLIC_ENABLE_SEASON_RECAP ??
  (process.env.VERCEL_ENV === "production" ? "1" : "0")) === "1";
