import type { ScoutSquad } from "../components/coaching/ScoutSquadPitch";

export type SquadDraft = {
  version: 1;
  settings: {
    formation: string; team: string; color_id?: number | null; budget: number; salary: number;
    style: string; min_grade: number; max_grade: number;
    pins: Array<{ name: string; player: number; sp_id?: number; grade?: number; slot?: string }>;
    excluded_players?: Array<{ name: string; player: number }>;
    [key: string]: unknown;
  };
  slots: Array<{ position: string; sp_id?: number; grade?: number; locked?: boolean }>;
};
export type SquadReply = { squad?: ScoutSquad; squad_draft?: SquadDraft; conversation?: string | null; answer?: string };
export type SquadDocument = { id: string; name: string; squad: ScoutSquad; draft: SquadDraft; conversation?: string; question?: string };
export type SavedSquad = SquadDocument & { savedAt: string };

const collectionKey = "fcoach:saved-squads:v1";
const draftKey = "fcoach:squad-workspace:v1";
const maxSquads = 50;
const maxBytes = 2_000_000;
const object = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === "object" && !Array.isArray(value);
const text = (value: unknown, max = 100): value is string => typeof value === "string" && value.length > 0 && value.length <= max;
const integer = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value);

export function validSquadDocument(value: unknown): value is SquadDocument {
  if (!object(value) || !text(value.id, 64) || !/^[a-zA-Z0-9-]+$/.test(value.id) || !text(value.name, 60)
    || !object(value.squad) || !object(value.draft) || value.draft.version !== 1) return false;
  const squad = value.squad, draft = value.draft;
  if (!object(draft.settings) || !Array.isArray(draft.slots) || draft.slots.length !== 11
    || !Array.isArray(squad.rows) || !squad.rows.length || squad.rows.length > 7
    || !text(squad.formation, 16) || !text(squad.team, 80) || squad.formation !== draft.settings.formation
    || !integer(draft.settings.budget) || draft.settings.budget <= 0
    || !integer(squad.total_salary) || !integer(squad.salary_cap) || !integer(squad.min_grade) || !integer(squad.max_grade)
    || !text(squad.total_bp, 24) || !/^\d+$/.test(squad.total_bp) || !text(squad.budget, 24) || !/^\d+$/.test(squad.budget)
    || !text(squad.checked_at, 50) || !Number.isFinite(Date.parse(squad.checked_at))) return false;
  if (!squad.rows.every(row => Array.isArray(row) && row.length > 0 && row.length <= 5)) return false;
  const slots = squad.rows.flat();
  if (slots.length !== 11 || new Set(slots.map(slot => object(slot) ? slot.position : null)).size !== 11) return false;
  const choices = new Map(draft.slots.filter(object).map(slot => [slot.position, slot]));
  return slots.every(slot => {
    if (!object(slot) || !text(slot.position, 3) || !/^[A-Z]{2,3}$/.test(slot.position)) return false;
    const choice = choices.get(slot.position);
    if (!choice || choice.sp_id !== slot.sp_id || choice.grade !== slot.grade) return false;
    if (slot.sp_id === undefined) return true;
    return integer(slot.sp_id) && slot.sp_id >= 100_000_000 && slot.sp_id <= 999_999_999
      && integer(slot.grade) && slot.grade >= 8 && slot.grade <= 11 && text(slot.name, 80) && text(slot.season, 24)
      && text(slot.bp, 24) && /^\d+$/.test(slot.bp) && integer(slot.salary) && integer(slot.ovr)
      && typeof slot.locked === "boolean" && Array.isArray(slot.style_stats) && slot.style_stats.length <= 30
      && slot.style_stats.every(stat => object(stat) && text(stat.label) && typeof stat.value === "number" && Number.isFinite(stat.value))
      && (slot.attributes === undefined || object(slot.attributes) && Object.keys(slot.attributes).length <= 100
        && Object.entries(slot.attributes).every(([label, value]) => text(label) && integer(value) && value >= 0 && value <= 999))
      && (slot.new_traits === undefined || object(slot.new_traits) && Array.isArray(slot.new_traits.intrinsic)
        && slot.new_traits.intrinsic.length <= 10 && slot.new_traits.intrinsic.every(name => text(name))
        && (slot.new_traits.additional === null || text(slot.new_traits.additional))
        && (slot.new_traits.icons === undefined || Array.isArray(slot.new_traits.icons) && slot.new_traits.icons.length <= 10
          && slot.new_traits.icons.every(icon => object(icon) && integer(icon.code) && text(icon.label)
            && ["intrinsic", "additional"].includes(String(icon.source))
            && (icon.icon_url == null || text(icon.icon_url, 500)))));
  });
}

function portable(document: SquadDocument) {
  const { conversation: _conversation, ...saved } = document;
  return saved;
}

export function documentFromReply(reply: SquadReply, question?: string): SquadDocument | undefined {
  if (!reply.squad || !reply.squad_draft) return undefined;
  return { id: crypto.randomUUID(), name: `${reply.squad.team} ${reply.squad.formation}`,
    squad: reply.squad, draft: reply.squad_draft, conversation: reply.conversation ?? undefined, question };
}

export function readSavedSquads(storage: Pick<Storage, "getItem">): { items: SavedSquad[]; warning: string } {
  try {
    const raw = storage.getItem(collectionKey);
    if (!raw) return { items: [], warning: "" };
    if (raw.length > maxBytes) throw new Error();
    const parsed: unknown = JSON.parse(raw);
    if (!object(parsed) || parsed.version !== 1 || !Array.isArray(parsed.items) || parsed.items.length > maxSquads) throw new Error();
    const items = parsed.items.filter((item): item is SavedSquad => object(item)
      && typeof item.savedAt === "string" && Number.isFinite(Date.parse(item.savedAt)) && validSquadDocument(item))
      .map(item => ({ ...portable(item), savedAt: item.savedAt }));
    const unique = [...new Map(items.map(item => [item.id, item])).values()];
    return { items: unique, warning: unique.length === parsed.items.length ? "" : "일부 저장 자료를 읽지 못했어요. 정상 스쿼드는 불러왔어요." };
  } catch { return { items: [], warning: "저장된 스쿼드를 읽지 못했어요. 브라우저의 기존 자료는 변경하지 않았어요." }; }
}

export function writeSavedSquads(storage: Pick<Storage, "setItem">, items: SavedSquad[]) {
  if (items.length > maxSquads) throw new Error("스쿼드는 최대 50개까지 저장할 수 있어요.");
  const encoded = JSON.stringify({ version: 1, items: items.map(item => ({ ...portable(item), savedAt: item.savedAt })) });
  if (encoded.length > maxBytes) throw new Error("저장 공간이 부족해요. 사용하지 않는 스쿼드를 정리해주세요.");
  try { storage.setItem(collectionKey, encoded); }
  catch { throw new Error("브라우저에 저장하지 못했어요. 저장 공간이나 브라우저 설정을 확인해주세요."); }
}

export function readSquadDraft(storage: Pick<Storage, "getItem">): SquadDocument | undefined {
  try {
    const raw = storage.getItem(draftKey);
    if (!raw || raw.length > maxBytes) return undefined;
    const parsed: unknown = JSON.parse(raw);
    return validSquadDocument(parsed) ? portable(parsed) : undefined;
  } catch { return undefined; }
}

export function writeSquadDraft(storage: Pick<Storage, "setItem" | "removeItem">, document?: SquadDocument) {
  if (document) storage.setItem(draftKey, JSON.stringify(portable(document)));
  else storage.removeItem(draftKey);
}
