import { priceText } from "./formatScoutPrice";

export type ShopLine = { name: string; quantity: number; url?: string; unit_price?: number; channel?: "pc" };

export type BlackFesta = {
  coins: number; prior_entries: number; entries: number; bonus_fc: number; minimum_fc: number; expected_fc: number;
  milestones: { entries: number; fc: number }[]; next_bonus: { entries: number; fc: number; remaining: number } | null;
  url: string; exchange_until: string; fc_until: string;
};

export type Plan = {
  remaining_amount?: number; spent_amount?: number; spent_fc?: number; guaranteed_bp: string; expected_bp: string | null;
  paid_won?: number; spent_cash?: number; direct_cash?: number;
  reference_terms?: boolean;
  estimated?: boolean; incomplete?: boolean; items: ShopLine[]; black_festa?: BlackFesta;
};

export type PachinkoSettings = { reset_label?: string; festa: boolean; festa_available: boolean; progress: number };

export type PachinkoReceipt = {
  coins: number; earned_fc: number; used_fc: number; prior_entries: number; url: string;
  steps: Array<{ name: string; quantity: number; unit_fc: number; earned_fc: number }>;
};

export type PlanDetail = { label: string; text?: string; bp?: string };

export type BonusPurchase = {
  strategy: keyof typeof PACHINKO_MODES; expected_bp: string; estimated: boolean; spent_fc: number; normal_draws: number; special_draws: number;
  special_tickets: number; bonus_coins: number; ss_upgrades: number; sss_upgrades: number; items: ShopLine[];
};

export type BonusComparison = {
  item: BonusPurchase; coin: BonusPurchase;
  coin_alternatives: (BonusPurchase & { exchange_chances: { name: string; cost: number; reach_pct: number }[] })[];
  exchange_chances: { name: string; cost: number; item_pct: number; coin_pct: number }[];
  ticket_swap?: { upgraded: BonusPurchase; opened: BonusPurchase;
    exchange_chances: { name: string; cost: number; upgraded_pct: number; opened_pct: number }[] };
};

export const PACHINKO_MODES = { normal: "일반만", special: "스페셜만", mixed: "혼합" };

export type PachinkoStrategy = {
  strategy: keyof typeof PACHINKO_MODES; expected_bp: string; estimated: boolean; spent_fc: number;
  normal_draws: number; special_draws: number; items: ShopLine[]; details?: PlanDetail[]; optimized_bonus?: BonusComparison; festa?: PachinkoReceipt;
};

export type ExchangeBox = {
  name: string; cost: number; quantity: number; limit: number | null; expected_bp: string | null; incomplete: boolean;
  mean_budget: number; budget_unit: "KRW" | "CASH" | "FC"; reach_pct?: number;
  budget_50?: number; budget_90?: number; expected_first_bp?: string;
  coin_bonus_quote?: { reach_pct?: number; budget_50: number; budget_90: number; expected_first_bp?: string };
  nearby?: { extra_won: number; total_won: number; reach_pct: number; expected_box_gain_bp: string | null };
};

export type Special = {
  kind: "keys" | "pachinko"; label: string; url: string;
  exchange_boxes?: ExchangeBox[]; exchange_note?: string; bonus_rules_url?: string;
  plan: { expected_bp: string; estimated: boolean; spent_fc: number; items: ShopLine[]; note: string;
    strategy?: PachinkoStrategy["strategy"]; strategies?: PachinkoStrategy[];
    details: PlanDetail[]; optimized_bonus?: BonusComparison; festa?: PachinkoReceipt } | null;
};

export type ItemEstimate = { name: string; url: string; price?: number; price_fc?: number; expected_bp: string; estimated: boolean; incomplete: boolean };

export type InGame = { notice_url?: string; pending: string[]; expected: Plan | null; guaranteed: Plan | null;
  items: { name: string; price: number; limit: number; end: string; components: [string, number][];
    expected_bp: string | null; incomplete: boolean; reference_url?: string | null; within_budget?: boolean;
    terms_source?: string | null; price_source?: string | null }[] };

export type ShopTarget = {
  target_bp: string; search_limit_won: number; festa_progress?: number | null;
  reinvestment?: CheckoutPlan[];
  options: { kind: string; label: string; paid_won: number; reaches_target: boolean; url: string;
    plan: { expected_bp: string; spent_fc?: number; guaranteed_bp?: string; incomplete?: boolean;
      estimated?: boolean; items: ShopLine[]; strategy?: PachinkoStrategy["strategy"]; black_festa?: BlackFesta } }[];
};

export type CartProduct = { code: string; name: string; price: number; currency: "FC" | "CASH"; limit: number | null; coins: number };

export type CartPlan = {
  paid_won: number; baseline_won: number | null; charged_won: number; initial_fc: number; reused_fc: number;
  pc_cash: number; pc_fc: number; reference_terms: boolean; pc_items: ShopLine[];
  topups: Array<ShopLine & { unit_won: number }>;
  steps: Array<ShopLine & { id: number; unit_fc: number; earned_fc: number; used_fc: number; balance_fc: number }>;
  ticket_steps?: { kind: "keys" | "pachinko"; strategy?: PachinkoStrategy["strategy"]; spent_fc: number;
    items: ShopLine[]; used_fc: number; balance_fc: number }[];
};

export type CheckoutPlan = CartPlan & { kind: string; expected_bp: string; reaches_target: boolean };

export type ShopRecommendation = {
  kind: string; label?: string; expected_bp: string; spent: number; paid_won: number;
  items?: ShopLine[]; checkout?: CheckoutPlan; incomplete?: boolean; reference_terms?: boolean;
};

export type ShopCart = {
  plan: CartPlan | null; active: boolean; progress: number | null; error?: string; requested_cash?: number | null;
  products?: CartProduct[]; items?: Record<string, number>;
};

export type MembershipTier = "none" | "silver" | "gold";

export type MembershipUpdate = { tier: MembershipTier; error?: string };

export type ShopComparison = {
  status: "ready" | "maintenance" | "unavailable" | "no_topup" | "no_products";
  budget_won?: number; checked_at: string; fc_budget?: number;
  budget_amount?: number; budget_unit?: "KRW" | "FC" | "MC" | "MP" | "CASH";
  spend_budget?: number; spend_unit?: "FC" | "MC" | "MP";
  guaranteed: Plan | null; expected: Plan | null; partial: boolean;
  purchase_history?: Array<{ name: string; purchased: number; remaining: number | null }>;
  unpriced?: { name: string; url: string }[];
  item_estimates?: ItemEstimate[];
  special?: Special[];
  retail_scope?: "web"; retail_scope_url?: string;
  ingame?: InGame;
  membership?: { tier: MembershipTier; available: boolean; url: string;
    used?: { fc: number; price: number; url: string }[] };
  exchange_only?: boolean;
  exchange_target?: number;
  scope?: "pachinko";
  pachinko_settings?: PachinkoSettings;
  target?: ShopTarget;
  cart?: ShopCart;
  recommendation?: ShopRecommendation;
  festa_progress?: number | null;
};

export const number = new Intl.NumberFormat("ko-KR");

export const percentText = (value: number | undefined) => value === undefined ? "—" : `${number.format(value)}%`;

export const wonText = (value: number) => `${number.format(value)}원`;

export const checkedAt = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });

export function expectedText(result: { expected_bp: string | null; estimated?: boolean }) {
  if (result.expected_bp === null) return "산정 불가";
  if (!result.estimated) return priceText(result.expected_bp);
  const amount = BigInt(result.expected_bp);
  const unit = amount >= 1_000_000_000n ? 10_000_000n : amount >= 1_000_000n ? 10_000n : amount >= 100_000n ? 1_000n : 1n;
  return "약 " + priceText(String(((amount + unit / 2n) / unit) * unit));
}

export function meanBudgetText(box: ExchangeBox) {
  const step = box.budget_unit === "FC" ? 10 : 1000;
  return "약 " + exchangeBudgetText(box, Math.round(box.mean_budget / step) * step);
}

export function exchangeBudgetText(box: ExchangeBox, amount: number) {
  const suffix = { KRW: "원", CASH: "캐시", FC: " FC" }[box.budget_unit];
  return number.format(amount) + suffix;
}

export const eventDate = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric" });
